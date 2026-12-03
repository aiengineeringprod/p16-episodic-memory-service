"""Structured audit events. Detail carries identifiers and counts only, never episode content."""

from datetime import datetime
from uuid import uuid4

from ..contracts import Principal
from ..store import MemoryStore


async def record(
    store: MemoryStore,
    *,
    principal: Principal,
    action: str,
    outcome: str,
    resource_id: str | None,
    correlation_id: str | None,
    policy_version: str,
    now: datetime,
    error_code: str | None = None,
    detail: dict | None = None,
) -> None:
    await store.insert_audit(
        {
            "id": uuid4(),
            "tenant_id": principal.tenant_id,
            "actor": principal.caller_id,
            "role": principal.role,
            "action": action,
            "resource_id": resource_id,
            "outcome": outcome,
            "error_code": error_code,
            "policy_version": policy_version,
            "correlation_id": correlation_id,
            "created_at": now,
            "detail": detail or {},
        }
    )
