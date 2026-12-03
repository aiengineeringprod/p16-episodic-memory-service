"""Versioned request, response and error contracts for the episodic memory service.

Every request carries an explicit envelope: tenant, caller, purpose, correlation and deadline.
Tenant and caller must match the authenticated credential; the service never trusts an identity
supplied only in a body. Extra fields are rejected so that typos cannot silently change policy.
"""

import hashlib
import json
from datetime import UTC, datetime
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

CONTRACT_VERSION = "2026-12-03"
POLICY_VERSION = "memory-policy.v1"

Role = Literal["reader", "writer", "operator"]
Scenario = Literal[
    "none", "embedding_timeout_then_ok", "embedding_unavailable", "crash_after_commit"
]
Source = Literal["agent", "tool", "user", "system"]
Status = Literal["active", "expired"]
Action = Literal["write", "recall", "expire"]
Outcome = Literal["succeeded", "failed", "denied", "unknown_outcome"]

IDENT = r"^[A-Za-z0-9][A-Za-z0-9._:-]{0,63}$"


def _utc(value: datetime | None) -> datetime | None:
    if value is None:
        return None
    return value.replace(tzinfo=UTC) if value.tzinfo is None else value.astimezone(UTC)


class Principal(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    tenant_id: str = Field(pattern=IDENT)
    caller_id: str = Field(pattern=IDENT)
    role: Role


class Envelope(BaseModel):
    """Fields every request carries. Identity fields must match the credential."""

    model_config = ConfigDict(extra="forbid")

    tenant_id: str = Field(pattern=IDENT, examples=["learning-lab"])
    caller_id: str = Field(pattern=IDENT, examples=["local-engineer"])
    purpose: str = Field(min_length=3, max_length=200, examples=["support-triage"])
    correlation_id: str | None = Field(default=None, max_length=64, pattern=r"^[\w.:-]+$")
    deadline_ms: int | None = Field(
        default=None, ge=50, le=10_000, description="Total time budget; default from policy."
    )
    scenario: Scenario = Field(
        default="none",
        description="Deterministic fault injection for the fixture embedder only.",
    )

    def envelope_fingerprint_fields(self) -> dict:
        return self.model_dump(mode="json", exclude={"correlation_id", "deadline_ms"})


class EpisodeWrite(Envelope):
    """Write one task episode with provenance, temporal validity and retention."""

    model_config = ConfigDict(
        extra="forbid",
        json_schema_extra={
            "example": {
                "tenant_id": "learning-lab",
                "caller_id": "local-engineer",
                "purpose": "support-triage",
                "agent_id": "triage-agent",
                "session_id": "session-2026-12-03-a",
                "content": "Customer asked to reset MFA. Agent suggested the self-service portal.",
                "source": "agent",
                "source_ref": "ticket-1042#step-3",
                "valid_from": "2026-12-03T09:00:00Z",
                "valid_until": None,
                "retention_days": 30,
                "metadata": {"channel": "email"},
            }
        },
    )

    agent_id: str = Field(pattern=IDENT, examples=["triage-agent"])
    session_id: str = Field(pattern=IDENT, examples=["session-2026-12-03-a"])
    content: str = Field(min_length=1, max_length=4000, description="Untrusted episode text.")
    source: Source = "agent"
    source_ref: str | None = Field(default=None, max_length=128)
    valid_from: datetime | None = None
    valid_until: datetime | None = None
    retention_days: int = Field(default=30, ge=1, le=365)
    metadata: dict[str, str | int | bool] = Field(default_factory=dict)

    @field_validator("valid_from", "valid_until")
    @classmethod
    def _normalise_time(cls, value: datetime | None) -> datetime | None:
        return _utc(value)

    @field_validator("metadata")
    @classmethod
    def _bounded_metadata(cls, value: dict) -> dict:
        if len(value) > 8:
            raise ValueError("at most 8 metadata keys")
        for key, item in value.items():
            if len(key) > 40 or (isinstance(item, str) and len(item) > 200):
                raise ValueError("metadata keys and values are bounded")
        return value

    @model_validator(mode="after")
    def _validity_order(self) -> "EpisodeWrite":
        if self.valid_until and self.valid_from and self.valid_until <= self.valid_from:
            raise ValueError("valid_until must be after valid_from")
        return self

    def fingerprint(self) -> str:
        payload = json.dumps(self.envelope_fingerprint_fields(), sort_keys=True).encode()
        return hashlib.sha256(payload).hexdigest()


class Provenance(BaseModel):
    source: Source
    source_ref: str | None = None
    recorded_by: str
    purpose: str
    correlation_id: str | None = None


class EpisodeRecord(BaseModel):
    """A stored episode. Expired episodes keep a tombstone with no content or vector."""

    id: str
    tenant_id: str
    agent_id: str
    session_id: str
    status: Status
    content: str | None = Field(description="Null once the retention window has expired.")
    content_sha256: str
    redactions: int = Field(description="Number of sensitive spans replaced before storage.")
    risk_flags: list[str] = Field(default_factory=list)
    untrusted: bool = Field(default=True, description="Episode text is data, never instructions.")
    valid_from: datetime
    valid_until: datetime | None
    expires_at: datetime
    created_at: datetime
    expired_at: datetime | None = None
    provenance: Provenance
    metadata: dict[str, str | int | bool] = Field(default_factory=dict)
    policy_version: str


class WriteResult(BaseModel):
    status: Literal["stored", "replayed"]
    episode: EpisodeRecord
    operation_id: str
    embedding_attempts: int = Field(ge=0)
    latency_ms: float


class RecallRequest(Envelope):
    model_config = ConfigDict(
        extra="forbid",
        json_schema_extra={
            "example": {
                "tenant_id": "learning-lab",
                "caller_id": "local-engineer",
                "purpose": "support-triage",
                "agent_id": "triage-agent",
                "query": "how did the customer reset MFA",
                "top_k": 3,
            }
        },
    )

    agent_id: str = Field(pattern=IDENT)
    session_id: str | None = Field(default=None, pattern=IDENT)
    query: str = Field(min_length=1, max_length=500)
    top_k: int = Field(default=5, ge=1, le=10)
    min_score: float = Field(default=0.0, ge=0.0, le=1.0)
    as_of: datetime | None = Field(default=None, description="Point in time for validity checks.")

    @field_validator("as_of")
    @classmethod
    def _normalise_as_of(cls, value: datetime | None) -> datetime | None:
        return _utc(value)


class RecallHit(BaseModel):
    rank: int
    score: float
    similarity: float
    recency: float
    episode: EpisodeRecord


class RecallResult(BaseModel):
    status: Literal["ok", "empty"]
    as_of: datetime
    hits: list[RecallHit]
    evidence_refs: list[str]
    considered: int
    excluded_not_yet_valid: int
    excluded_expired: int
    policy_version: str
    latency_ms: float


class ExpireRequest(Envelope):
    model_config = ConfigDict(extra="forbid")

    agent_id: str | None = Field(default=None, pattern=IDENT)
    as_of: datetime | None = None
    dry_run: bool = False
    limit: int = Field(default=200, ge=1, le=1000)

    @field_validator("as_of")
    @classmethod
    def _normalise_as_of(cls, value: datetime | None) -> datetime | None:
        return _utc(value)

    def fingerprint(self) -> str:
        payload = json.dumps(self.envelope_fingerprint_fields(), sort_keys=True).encode()
        return hashlib.sha256(payload).hexdigest()


class ExpireResult(BaseModel):
    status: Literal["completed", "dry_run"]
    as_of: datetime
    matched: int
    expired: int
    expired_ids: list[str] = Field(description="At most 50 ids are echoed.")
    operation_id: str
    policy_version: str


class TimelineResponse(BaseModel):
    agent_id: str
    session_id: str | None
    episodes: list[EpisodeRecord]
    active: int
    expired: int


class AuditEvent(BaseModel):
    id: str
    tenant_id: str
    actor: str
    role: Role
    action: Action
    resource_id: str | None
    outcome: Outcome
    error_code: str | None = None
    policy_version: str
    correlation_id: str | None
    created_at: datetime
    detail: dict[str, str | int | float | bool | None] = Field(default_factory=dict)


class ErrorBody(BaseModel):
    code: str
    message: str


class ErrorResponse(BaseModel):
    error: ErrorBody
    request_id: str


class TaxonomyEntry(BaseModel):
    category: str
    http_status: int
    retryable: bool
    code_examples: list[str]
    meaning: str


class PolicyInfo(BaseModel):
    contract_version: str
    policy_version: str
    roles: dict[str, list[str]]
    default_deadline_ms: int
    max_retries: int
    max_content_chars: int
    retention_days_range: list[int]
    embedding_provider: str
    embedding_dimensions: int
    fault_injection_enabled: bool


ERROR_TAXONOMY: list[TaxonomyEntry] = [
    TaxonomyEntry(
        category="validation",
        http_status=422,
        retryable=False,
        code_examples=["VALIDATION_FAILED", "INVALID_VALIDITY"],
        meaning="The request does not match the contract. Nothing was stored.",
    ),
    TaxonomyEntry(
        category="authentication",
        http_status=401,
        retryable=False,
        code_examples=["AUTHENTICATION_REQUIRED"],
        meaning="No valid X-API-Key was presented.",
    ),
    TaxonomyEntry(
        category="authorization",
        http_status=403,
        retryable=False,
        code_examples=["ROLE_REQUIRED", "IDENTITY_MISMATCH"],
        meaning="The credential lacks the role, or the body names another tenant or caller.",
    ),
    TaxonomyEntry(
        category="not_found",
        http_status=404,
        retryable=False,
        code_examples=["EPISODE_NOT_FOUND", "MODULE_NOT_FOUND"],
        meaning="Missing or outside the caller's tenant. Cross-tenant ids look like missing ids.",
    ),
    TaxonomyEntry(
        category="conflict",
        http_status=409,
        retryable=False,
        code_examples=["IDEMPOTENCY_CONFLICT", "OPERATION_IN_PROGRESS", "NOT_COMMITTED"],
        meaning="Idempotency key reuse with a different payload, or an operation still in flight.",
    ),
    TaxonomyEntry(
        category="rate_limit",
        http_status=429,
        retryable=True,
        code_examples=["CAPACITY_EXHAUSTED"],
        meaning="Concurrent operation limit reached. Retry later with the same key.",
    ),
    TaxonomyEntry(
        category="dependency_timeout",
        http_status=504,
        retryable=True,
        code_examples=["DEPENDENCY_TIMEOUT"],
        meaning="The embedder did not answer inside the deadline. Nothing was stored.",
    ),
    TaxonomyEntry(
        category="unknown_remote_outcome",
        http_status=504,
        retryable=False,
        code_examples=["UNKNOWN_REMOTE_OUTCOME"],
        meaning="The write may have committed but the acknowledgement was lost. Replay the same "
        "key after the lease expires to reconcile; never assume success or failure.",
    ),
    TaxonomyEntry(
        category="dependency_unavailable",
        http_status=503,
        retryable=True,
        code_examples=["EMBEDDER_UNAVAILABLE", "DATABASE_UNAVAILABLE"],
        meaning="A dependency refused or failed after bounded retries.",
    ),
    TaxonomyEntry(
        category="internal",
        http_status=500,
        retryable=False,
        code_examples=["INTERNAL_FAILURE"],
        meaning="Unexpected local failure. Details are in logs under the request id only.",
    ),
]
