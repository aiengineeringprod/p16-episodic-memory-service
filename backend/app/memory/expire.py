"""Operation 3 of 3: expire episodes whose retention window has closed (operator only).

Expiry purges the content, the vector and the metadata, and keeps a tombstone: id, provenance,
content hash and timestamps. Only active rows are touched, so re-running the operation is safe and
an interrupted run is simply resumed by a replay. A dry run counts eligible rows and writes nothing.
"""

import json
import time
from datetime import UTC, datetime

from ..config import Settings
from ..contracts import ExpireRequest, ExpireResult, Principal
from ..errors import DomainError
from ..store import MemoryStore
from ..telemetry import expired_episodes, latency, operations, tracer
from . import audit
from .embedding import failure

ID_ECHO_LIMIT = 50


async def expire_retention(
    *,
    store: MemoryStore,
    settings: Settings,
    principal: Principal,
    body: ExpireRequest,
    idempotency_key: str,
    request_id: str,
) -> ExpireResult:
    started = time.monotonic()
    now = datetime.now(UTC)
    as_of = body.as_of or now
    correlation = body.correlation_id or request_id
    tenant = principal.tenant_id

    with tracer.start_as_current_span("memory.expire") as span:
        span.set_attribute("memory.dry_run", body.dry_run)
        if body.dry_run:
            matched = await store.count_expirable(tenant, as_of, body.agent_id)
            return ExpireResult(
                status="dry_run",
                as_of=as_of,
                matched=matched,
                expired=0,
                expired_ids=[],
                operation_id="dry-run",
                policy_version=settings.policy_version,
            )

        operation, created = await store.begin_operation(
            tenant_id=tenant,
            key=idempotency_key,
            action="expire",
            fingerprint=body.fingerprint(),
            now=now,
            lease_expires_at=now,
        )
        if not created:
            if operation["fingerprint"] != body.fingerprint():
                raise DomainError(
                    409,
                    "IDEMPOTENCY_CONFLICT",
                    "This Idempotency-Key was used with a different payload",
                )
            if operation["status"] == "succeeded":
                stored = operation["result"] or {}
                if isinstance(stored, str):
                    stored = json.loads(stored)
                operations.labels(action="expire", outcome="replayed").inc()
                return ExpireResult(
                    status="completed",
                    as_of=as_of,
                    matched=int(stored.get("matched", 0)),
                    expired=int(stored.get("expired", 0)),
                    expired_ids=list(stored.get("expired_ids", [])),
                    operation_id=str(operation["id"]),
                    policy_version=settings.policy_version,
                )
            if operation["status"] == "failed":
                raise failure(operation["error_code"] or "INTERNAL_FAILURE")
            # Re-running an expiry is safe: only still-active expired rows are touched.

        matched = await store.count_expirable(tenant, as_of, body.agent_id)
        ids = await store.expire_batch(tenant, as_of, body.agent_id, body.limit, now)

        result = {
            "matched": matched,
            "expired": len(ids),
            "expired_ids": ids[:ID_ECHO_LIMIT],
            "as_of": as_of.isoformat(),
        }
        await store.finish_operation(
            tenant_id=tenant,
            key=idempotency_key,
            status="succeeded",
            now=now,
            result=result,
        )

    expired_episodes.inc(len(ids))
    await audit.record(
        store,
        principal=principal,
        action="expire",
        outcome="succeeded",
        resource_id=body.agent_id,
        correlation_id=correlation,
        policy_version=settings.policy_version,
        now=now,
        detail={"matched": matched, "expired": len(ids), "agent_scoped": body.agent_id is not None},
    )
    operations.labels(action="expire", outcome="succeeded").inc()
    latency.labels(action="expire").observe(time.monotonic() - started)
    return ExpireResult(
        status="completed",
        as_of=as_of,
        matched=matched,
        expired=len(ids),
        expired_ids=ids[:ID_ECHO_LIMIT],
        operation_id=str(operation["id"]),
        policy_version=settings.policy_version,
    )
