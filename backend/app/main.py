import hmac
import logging
from contextlib import asynccontextmanager
from datetime import UTC, datetime
from pathlib import Path
from typing import Annotated
from uuid import UUID, uuid4

from fastapi import Depends, FastAPI, Header, Query, Request, Response
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from fastapi.security import APIKeyHeader
from prometheus_client import CONTENT_TYPE_LATEST, generate_latest
from sqlalchemy.exc import SQLAlchemyError

from .config import Settings
from .contracts import (
    CONTRACT_VERSION,
    ERROR_TAXONOMY,
    IDENT,
    POLICY_VERSION,
    AuditEvent,
    Envelope,
    EpisodeRecord,
    EpisodeWrite,
    ErrorResponse,
    ExpireRequest,
    ExpireResult,
    PolicyInfo,
    Principal,
    RecallRequest,
    RecallResult,
    TaxonomyEntry,
    TimelineResponse,
    WriteResult,
)
from .errors import DomainError
from .memory import audit
from .memory.expire import expire_retention
from .memory.recall import recall_episodes
from .memory.write import episode_id_for, write_episode
from .providers import EMBEDDING_DIMENSIONS, Embedder, build_embedder
from .store import MemoryStore
from .telemetry import configure_tracing, operations, tracer

logger = logging.getLogger("p16")
api_key = APIKeyHeader(name="X-API-Key", auto_error=False)

# Deny by default: each role lists the only actions it may perform.
ROLE_ACTIONS: dict[str, set[str]] = {
    "reader": {"read", "recall"},
    "writer": {"read", "recall", "write"},
    "operator": {"read", "recall", "write", "expire", "audit", "metrics"},
}

SOURCE_MODULES = {
    "contracts": "contracts.py",
    "config": "config.py",
    "errors": "errors.py",
    "sanitize": "memory/sanitize.py",
    "write": "memory/write.py",
    "recall": "memory/recall.py",
    "expire": "memory/expire.py",
    "embedding": "memory/embedding.py",
    "store": "store.py",
    "fixture": "providers/fixture.py",
    "main": "main.py",
}


async def authenticate(request: Request, key: Annotated[str | None, Depends(api_key)]) -> Principal:
    if key:
        for configured, principal in request.app.state.settings.auth_keys.items():
            if hmac.compare_digest(key, configured):
                return principal
    raise DomainError(401, "AUTHENTICATION_REQUIRED", "Provide a valid X-API-Key")


Identity = Annotated[Principal, Depends(authenticate)]
IdempotencyKey = Annotated[
    str, Header(alias="Idempotency-Key", min_length=1, max_length=128, pattern=r"^[\w.-]+$")
]


def require(principal: Principal, action: str) -> None:
    if action not in ROLE_ACTIONS[principal.role]:
        raise DomainError(403, "ROLE_REQUIRED", f"The '{principal.role}' role cannot {action}")


def require_identity(principal: Principal, body: Envelope) -> None:
    if body.tenant_id != principal.tenant_id or body.caller_id != principal.caller_id:
        raise DomainError(403, "IDENTITY_MISMATCH", "Tenant and caller must match the credential")


async def guard(request: Request, principal: Principal, action: str, body: Envelope) -> None:
    """Check role and identity. Denials are audited without content, then rejected."""
    try:
        require(principal, action)
        require_identity(principal, body)
    except DomainError as exc:
        await audit.record(
            request.app.state.store,
            principal=principal,
            action=action if action in {"write", "recall", "expire"} else "write",
            outcome="denied",
            resource_id=None,
            correlation_id=body.correlation_id or request.state.request_id,
            policy_version=request.app.state.settings.policy_version,
            now=datetime.now(UTC),
            error_code=exc.code,
        )
        raise


def create_app(settings: Settings | None = None, embedder: Embedder | None = None) -> FastAPI:
    @asynccontextmanager
    async def lifespan(app: FastAPI):
        configured = settings or Settings.from_env()
        app.state.settings = configured
        app.state.store = MemoryStore(configured.database_url)
        app.state.embedder = embedder or build_embedder(configured)
        app.state.active_operations = 0
        tracing = configure_tracing()
        try:
            await app.state.store.initialize()
            yield
        finally:
            await app.state.store.close()
            await app.state.embedder.aclose()
            if tracing:
                tracing.shutdown()

    app = FastAPI(
        title="P16 | Episodic Memory Service",
        version="1.0.0",
        description=(
            "Store task episodes with provenance, temporal validity and retention, then recall them "
            "by similarity under tenant, agent and time scope. Writes use Idempotency-Key and recover "
            "from lost acknowledgements by reconciliation. Retention expiry purges content and keeps "
            "a tombstone. Every operation writes an audit event without episode content. All "
            "operations require X-API-Key. Episode text is untrusted data."
        ),
        lifespan=lifespan,
        responses={
            code: {"model": ErrorResponse}
            for code in (400, 401, 403, 404, 409, 422, 429, 500, 503, 504)
        },
        swagger_ui_parameters={"persistAuthorization": False},
        openapi_tags=[
            {"name": "Episodes", "description": "Write, read and list episodes."},
            {"name": "Recall", "description": "Rank and return valid episodes for an agent."},
            {
                "name": "Retention",
                "description": "Operator-only expiry of closed retention windows.",
            },
            {"name": "Audit", "description": "Structured audit events without episode content."},
            {"name": "Contracts", "description": "Error taxonomy and versioned policy."},
            {"name": "Operations", "description": "Health, readiness and metrics."},
            {"name": "Knowledge", "description": "Allowlisted learning source."},
            {"name": "Session", "description": "Authenticated identity."},
        ],
    )

    @app.middleware("http")
    async def correlation(request: Request, call_next):
        request.state.request_id = str(uuid4())
        response = await call_next(request)
        response.headers["X-Request-ID"] = request.state.request_id
        response.headers["X-Content-Type-Options"] = "nosniff"
        response.headers["Cache-Control"] = "no-store"
        return response

    def error_response(request: Request, status: int, code: str, message: str):
        return JSONResponse(
            status_code=status,
            content={
                "error": {"code": code, "message": message},
                "request_id": getattr(request.state, "request_id", str(uuid4())),
            },
        )

    @app.exception_handler(DomainError)
    async def domain_error(request: Request, exc: DomainError):
        logger.warning("request_rejected code=%s request_id=%s", exc.code, request.state.request_id)
        return error_response(request, exc.status, exc.code, exc.message)

    @app.exception_handler(RequestValidationError)
    async def validation_error(request: Request, exc: RequestValidationError):
        # Never echo request input: episode content is user and agent data.
        fields = ", ".join(".".join(map(str, error["loc"])) for error in exc.errors())
        logger.warning("validation_rejected request_id=%s", request.state.request_id)
        return error_response(request, 422, "VALIDATION_FAILED", f"Invalid fields: {fields}")

    @app.exception_handler(Exception)
    async def internal_error(request: Request, exc: Exception):
        logger.error(
            "request_failed type=%s request_id=%s", type(exc).__name__, request.state.request_id
        )
        return error_response(request, 500, "INTERNAL_FAILURE", "See server logs using request_id")

    @app.get("/health/live", tags=["Operations"], summary="Process liveness")
    async def live() -> dict[str, str]:
        return {"status": "alive", "version": "1.0.0", "contract": CONTRACT_VERSION}

    @app.get("/health/ready", tags=["Operations"], summary="Database readiness")
    async def ready(request: Request) -> dict[str, str]:
        try:
            await request.app.state.store.ready()
        except (SQLAlchemyError, OSError, TimeoutError) as exc:
            logger.error("readiness_failed type=%s", type(exc).__name__)
            raise DomainError(503, "DATABASE_UNAVAILABLE", "Database is not ready") from exc
        return {"status": "ready"}

    @app.get("/api/v1/session", tags=["Session"], summary="Authenticated identity")
    async def session(principal: Identity) -> Principal:
        return principal

    @app.get(
        "/api/v1/policy",
        response_model=PolicyInfo,
        tags=["Contracts"],
        summary="Versioned policy, limits and role grants",
    )
    async def policy(request: Request, principal: Identity) -> PolicyInfo:
        state = request.app.state.settings
        return PolicyInfo(
            contract_version=CONTRACT_VERSION,
            policy_version=state.policy_version,
            roles={role: sorted(actions) for role, actions in ROLE_ACTIONS.items()},
            default_deadline_ms=state.default_deadline_ms,
            max_retries=state.max_retries,
            max_content_chars=state.max_content_chars,
            retention_days_range=[1, 365],
            embedding_provider=state.embedding_provider,
            embedding_dimensions=EMBEDDING_DIMENSIONS,
            fault_injection_enabled=request.app.state.embedder.supports_fault_injection,
        )

    @app.get(
        "/api/v1/taxonomy",
        response_model=list[TaxonomyEntry],
        tags=["Contracts"],
        summary="Normalised error taxonomy",
    )
    async def taxonomy(principal: Identity) -> list[TaxonomyEntry]:
        return ERROR_TAXONOMY

    @app.post(
        "/api/v1/episodes",
        response_model=WriteResult,
        status_code=201,
        tags=["Episodes"],
        summary="Write one episode with provenance, validity and retention",
        description=(
            "Redacts secrets and direct identifiers, embeds the text under the request deadline with "
            "bounded retries, and commits the episode and its operation record together. Returns 201 "
            "when stored and 200 with status replayed when the same Idempotency-Key and payload are "
            "replayed. 409 when the key is reused with a different payload. 504 UNKNOWN_REMOTE_OUTCOME "
            "when the acknowledgement may have been lost. Requires the writer or operator role."
        ),
        responses={201: {"description": "Episode stored"}},
    )
    async def create_episode(
        body: EpisodeWrite,
        request: Request,
        response: Response,
        principal: Identity,
        idempotency_key: IdempotencyKey,
    ) -> WriteResult:
        await guard(request, principal, "write", body)
        state = request.app.state
        _admit(state)
        try:
            result = await write_episode(
                store=state.store,
                embedder=state.embedder,
                settings=state.settings,
                principal=principal,
                body=body,
                idempotency_key=idempotency_key,
                request_id=request.state.request_id,
            )
        finally:
            state.active_operations -= 1
        if result.status == "replayed":
            response.status_code = 200
        response.headers["Location"] = f"/api/v1/episodes/{result.episode.id}"
        return result

    @app.get(
        "/api/v1/episodes/{episode_id}",
        response_model=EpisodeRecord,
        tags=["Episodes"],
        summary="One episode, or its tombstone after expiry",
        responses={404: {"model": ErrorResponse, "description": "Missing or outside the tenant"}},
    )
    async def get_episode(episode_id: UUID, request: Request, principal: Identity) -> EpisodeRecord:
        require(principal, "read")
        episode = await request.app.state.store.get_episode(principal.tenant_id, episode_id)
        if episode is None:
            raise DomainError(404, "EPISODE_NOT_FOUND", "No episode with that id in this tenant")
        return episode

    @app.get(
        "/api/v1/timeline",
        response_model=TimelineResponse,
        tags=["Episodes"],
        summary="Episodes for one agent, optionally one session, in validity order",
    )
    async def timeline(
        request: Request,
        principal: Identity,
        agent_id: Annotated[str, Query(pattern=IDENT)],
        session_id: Annotated[str | None, Query(pattern=IDENT)] = None,
    ) -> TimelineResponse:
        require(principal, "read")
        episodes = await request.app.state.store.timeline(principal.tenant_id, agent_id, session_id)
        return TimelineResponse(
            agent_id=agent_id,
            session_id=session_id,
            episodes=episodes,
            active=sum(1 for item in episodes if item.status == "active"),
            expired=sum(1 for item in episodes if item.status == "expired"),
        )

    @app.post(
        "/api/v1/recall",
        response_model=RecallResult,
        tags=["Recall"],
        summary="Recall valid episodes ranked by similarity and recency",
        description=(
            "Only active episodes inside their validity window and retention period are candidates. "
            "Each hit is returned as untrusted data with provenance and evidence references. "
            "Requires the reader, writer or operator role."
        ),
    )
    async def recall(body: RecallRequest, request: Request, principal: Identity) -> RecallResult:
        await guard(request, principal, "recall", body)
        state = request.app.state
        return await recall_episodes(
            store=state.store,
            embedder=state.embedder,
            settings=state.settings,
            principal=principal,
            body=body,
            request_id=request.state.request_id,
        )

    @app.post(
        "/api/v1/retention/expire",
        response_model=ExpireResult,
        tags=["Retention"],
        summary="Purge content of episodes past their retention window (operator)",
        description=(
            "Purges content, vectors and metadata of expired episodes and keeps a provenance "
            "tombstone. dry_run counts matches without changing anything. Requires the operator role "
            "and an Idempotency-Key."
        ),
    )
    async def expire(
        body: ExpireRequest,
        request: Request,
        principal: Identity,
        idempotency_key: IdempotencyKey,
    ) -> ExpireResult:
        await guard(request, principal, "expire", body)
        state = request.app.state
        return await expire_retention(
            store=state.store,
            settings=state.settings,
            principal=principal,
            body=body,
            idempotency_key=idempotency_key,
            request_id=request.state.request_id,
        )

    @app.get(
        "/api/v1/audit",
        response_model=list[AuditEvent],
        tags=["Audit"],
        summary="Latest audit events in the tenant (operator)",
    )
    async def list_audit(
        request: Request,
        principal: Identity,
        limit: Annotated[int, Query(ge=1, le=200)] = 50,
    ) -> list[AuditEvent]:
        require(principal, "audit")
        rows = await request.app.state.store.list_audit(principal.tenant_id, limit)
        return [AuditEvent(**row) for row in rows]

    @app.get("/metrics", tags=["Operations"], summary="Operator-only Prometheus metrics")
    async def metrics(principal: Identity) -> Response:
        require(principal, "metrics")
        return Response(generate_latest(), headers={"Content-Type": CONTENT_TYPE_LATEST})

    @app.get("/api/v1/code/{module}", tags=["Knowledge"], summary="Allowlisted learning source")
    async def code(module: str, principal: Identity) -> dict[str, str]:
        if module not in SOURCE_MODULES:
            raise DomainError(
                404, "MODULE_NOT_FOUND", f"Choose one of: {', '.join(SOURCE_MODULES)}"
            )
        path = Path(__file__).parent / SOURCE_MODULES[module]
        return {"module": f"app/{SOURCE_MODULES[module]}", "source": path.read_text()}

    return app


def _admit(state) -> None:
    """Bound concurrent operations. Rejected work is never queued."""
    if state.active_operations >= state.settings.max_concurrent_operations:
        operations.labels(action="admission", outcome="rejected").inc()
        raise DomainError(
            429, "CAPACITY_EXHAUSTED", "Concurrent operation limit reached; retry later"
        )
    state.active_operations += 1


__all__ = ["POLICY_VERSION", "create_app", "episode_id_for", "tracer"]


app = create_app()
