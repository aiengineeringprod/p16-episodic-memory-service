"""Operation 1 of 3: write one episode.

Flow: sanitise -> idempotency claim -> embed under deadline -> commit episode and operation in one
transaction -> audit. A replayed key returns the stored outcome. A key whose lease expired is
reconciled by looking for the deterministic episode id, never by assuming success. A lost
acknowledgement is reported as UNKNOWN_REMOTE_OUTCOME, not as success.
"""

import hashlib
import time
from datetime import UTC, datetime, timedelta
from uuid import NAMESPACE_URL, UUID, uuid5

from ..config import Settings
from ..contracts import EpisodeWrite, Principal, WriteResult
from ..errors import DomainError
from ..providers.base import Embedder
from ..store import MemoryStore, to_episode
from ..telemetry import latency, operations, tracer
from . import audit
from .embedding import embed_with_policy, failure
from .sanitize import sanitize


def episode_id_for(tenant_id: str, key: str) -> UUID:
    """Deterministic id: a replay or a reconciliation can find the row without a second write."""
    return uuid5(NAMESPACE_URL, f"p16-episode:{tenant_id}:{key}")


async def write_episode(
    *,
    store: MemoryStore,
    embedder: Embedder,
    settings: Settings,
    principal: Principal,
    body: EpisodeWrite,
    idempotency_key: str,
    request_id: str,
) -> WriteResult:
    started = time.monotonic()
    now = datetime.now(UTC)
    deadline = started + (body.deadline_ms or settings.default_deadline_ms) / 1000
    correlation = body.correlation_id or request_id
    fingerprint = body.fingerprint()
    episode_id = episode_id_for(principal.tenant_id, idempotency_key)

    with tracer.start_as_current_span("memory.write") as span:
        span.set_attribute("memory.agent_id", body.agent_id)
        span.set_attribute("memory.session_id", body.session_id)
        operation, created = await store.begin_operation(
            tenant_id=principal.tenant_id,
            key=idempotency_key,
            action="write",
            fingerprint=fingerprint,
            now=now,
            lease_expires_at=now + timedelta(seconds=settings.lease_seconds),
        )
        if not created:
            return await _replay(
                store, settings, principal, body, operation, episode_id, correlation, started, now
            )

        clean = sanitize(body.content)
        try:
            with tracer.start_as_current_span("memory.embed"):
                vector, attempts = await embed_with_policy(
                    embedder,
                    settings,
                    clean.content,
                    scenario=body.scenario,
                    deadline=deadline,
                )
        except DomainError as exc:
            await _fail(store, principal, operation, exc.code, correlation, now, settings)
            raise

        valid_from = body.valid_from or now
        row = {
            "id": episode_id,
            "tenant_id": principal.tenant_id,
            "agent_id": body.agent_id,
            "session_id": body.session_id,
            "status": "active",
            "source": body.source,
            "source_ref": body.source_ref,
            "purpose": body.purpose,
            "recorded_by": principal.caller_id,
            "correlation_id": correlation,
            "content": clean.content,
            "content_sha256": _sha256(clean.content),
            "redactions": clean.redactions,
            "risk_flags": clean.risk_flags,
            "metadata": body.metadata,
            "valid_from": valid_from,
            "valid_until": body.valid_until,
            "expires_at": now + timedelta(days=body.retention_days),
            "created_at": now,
            "expired_at": None,
            "policy_version": settings.policy_version,
            "operation_key": idempotency_key,
        }

        if body.scenario == "crash_after_commit":
            # Fault injection: the row commits, then the acknowledgement is lost. The operation
            # stays in_progress until its lease expires; a replay reconciles it.
            with tracer.start_as_current_span("memory.persist"):
                await store.commit_episode(row, vector)
            await audit.record(
                store,
                principal=principal,
                action="write",
                outcome="unknown_outcome",
                resource_id=str(episode_id),
                correlation_id=correlation,
                policy_version=settings.policy_version,
                now=now,
                error_code="UNKNOWN_REMOTE_OUTCOME",
                detail={"embedding_attempts": attempts},
            )
            operations.labels(action="write", outcome="unknown_outcome").inc()
            raise DomainError(
                504,
                "UNKNOWN_REMOTE_OUTCOME",
                "The write may have committed but the acknowledgement was lost. Replay this "
                "Idempotency-Key after the lease expires to reconcile.",
            )

        with tracer.start_as_current_span("memory.persist"):
            await store.commit_episode(
                row,
                vector,
                operation=(
                    principal.tenant_id,
                    idempotency_key,
                    "succeeded",
                    {"episode_id": str(episode_id)},
                ),
            )

    record = to_episode(row)
    await audit.record(
        store,
        principal=principal,
        action="write",
        outcome="succeeded",
        resource_id=str(episode_id),
        correlation_id=correlation,
        policy_version=settings.policy_version,
        now=now,
        detail={
            "embedding_attempts": attempts,
            "redactions": clean.redactions,
            "risk_flags": len(clean.risk_flags),
            "agent_id": body.agent_id,
        },
    )
    operations.labels(action="write", outcome="succeeded").inc()
    elapsed = time.monotonic() - started
    latency.labels(action="write").observe(elapsed)
    return WriteResult(
        status="stored",
        episode=record,
        operation_id=str(operation["id"]),
        embedding_attempts=attempts,
        latency_ms=round(elapsed * 1000, 2),
    )


async def _replay(
    store: MemoryStore,
    settings: Settings,
    principal: Principal,
    body: EpisodeWrite,
    operation: dict,
    episode_id: UUID,
    correlation: str,
    started: float,
    now: datetime,
) -> WriteResult:
    if operation["fingerprint"] != body.fingerprint():
        raise DomainError(
            409, "IDEMPOTENCY_CONFLICT", "This Idempotency-Key was used with a different payload"
        )
    status = operation["status"]
    if status == "failed":
        raise failure(operation["error_code"] or "INTERNAL_FAILURE")
    if status == "in_progress":
        if operation["lease_expires_at"] > now:
            raise DomainError(
                409, "OPERATION_IN_PROGRESS", "An earlier attempt is still in flight; retry later"
            )
        # Lease expired: reconcile against the durable row instead of assuming an outcome.
        if not await store.episode_exists(principal.tenant_id, episode_id):
            await store.finish_operation(
                tenant_id=principal.tenant_id,
                key=operation["idempotency_key"],
                status="failed",
                now=now,
                error_code="NOT_COMMITTED",
            )
            await audit.record(
                store,
                principal=principal,
                action="write",
                outcome="failed",
                resource_id=str(episode_id),
                correlation_id=correlation,
                policy_version=settings.policy_version,
                now=now,
                error_code="NOT_COMMITTED",
            )
            raise failure("NOT_COMMITTED")
        await store.finish_operation(
            tenant_id=principal.tenant_id,
            key=operation["idempotency_key"],
            status="succeeded",
            now=now,
            episode_id=episode_id,
            result={"episode_id": str(episode_id), "reconciled": True},
        )
        operation = (
            await store.get_operation(principal.tenant_id, operation["idempotency_key"])
            or operation
        )
    episode = await store.get_episode(principal.tenant_id, episode_id)
    if episode is None:
        raise failure("NOT_COMMITTED")
    operations.labels(action="write", outcome="replayed").inc()
    elapsed = time.monotonic() - started
    return WriteResult(
        status="replayed",
        episode=episode,
        operation_id=str(operation["id"]),
        embedding_attempts=0,
        latency_ms=round(elapsed * 1000, 2),
    )


async def _fail(
    store: MemoryStore,
    principal: Principal,
    operation: dict,
    code: str,
    correlation: str,
    now: datetime,
    settings: Settings,
) -> None:
    await store.finish_operation(
        tenant_id=principal.tenant_id,
        key=operation["idempotency_key"],
        status="failed",
        now=now,
        error_code=code,
    )
    await audit.record(
        store,
        principal=principal,
        action="write",
        outcome="failed",
        resource_id=None,
        correlation_id=correlation,
        policy_version=settings.policy_version,
        now=now,
        error_code=code,
    )
    operations.labels(action="write", outcome="failed").inc()


def _sha256(text: str) -> str:
    return hashlib.sha256(text.encode()).hexdigest()
