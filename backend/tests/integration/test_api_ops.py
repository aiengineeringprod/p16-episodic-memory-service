"""Authentication, policy, audit, metrics, timeline, traces, source allowlist and OpenAPI."""

import pytest
from opentelemetry import trace
from opentelemetry.sdk.trace.export import SimpleSpanProcessor
from opentelemetry.sdk.trace.export.in_memory_span_exporter import InMemorySpanExporter

from tests.conftest import OPS, READER, WRITER, open_harness, recall_body, write_body

pytestmark = pytest.mark.db


async def test_health_and_readiness_report_the_database(harness):
    assert (await harness.client.get("/health/live")).json()["status"] == "alive"
    ready = await harness.client.get("/health/ready")
    assert ready.status_code == 200 and ready.json()["status"] == "ready"


async def test_every_protected_route_requires_a_valid_key(harness):
    for method, path in [
        ("get", "/api/v1/session"),
        ("get", "/api/v1/policy"),
        ("get", "/api/v1/timeline?agent_id=triage-agent"),
        ("get", "/api/v1/audit"),
        ("get", "/metrics"),
    ]:
        response = await getattr(harness.client, method)(path)
        assert response.status_code == 401, path
        assert response.json()["error"]["code"] == "AUTHENTICATION_REQUIRED"
        assert set(response.json()) == {"error", "request_id"}


async def test_wrong_key_is_rejected_the_same_way(harness):
    response = await harness.client.get(
        "/api/v1/session", headers={"X-API-Key": "key-not-configured-000000000000000"}
    )
    assert response.status_code == 401


async def test_session_returns_the_authenticated_principal(harness):
    response = await harness.client.get("/api/v1/session", headers=READER)
    assert response.json() == {
        "tenant_id": "tenant-a",
        "caller_id": "alice-reader",
        "role": "reader",
    }


async def test_policy_lists_role_grants_and_versions(harness):
    policy = (await harness.client.get("/api/v1/policy", headers=READER)).json()
    assert policy["policy_version"] == "memory-policy.v1"
    assert policy["roles"]["reader"] == ["read", "recall"]
    assert "expire" in policy["roles"]["operator"]
    assert "expire" not in policy["roles"]["writer"]
    assert policy["embedding_dimensions"] == 384
    assert policy["fault_injection_enabled"] is True


async def test_timeline_orders_episodes_and_counts_states(harness):
    for index, when in enumerate(["2026-12-03T10:00:00Z", "2026-12-03T08:00:00Z"]):
        await harness.client.post(
            "/api/v1/episodes",
            json=write_body(valid_from=when, content=f"Step {index} of the session."),
            headers={**WRITER, "Idempotency-Key": f"tl-{index}"},
        )
    response = await harness.client.get(
        "/api/v1/timeline?agent_id=triage-agent&session_id=session-1", headers=READER
    )
    body = response.json()
    assert response.status_code == 200
    stamps = [episode["valid_from"] for episode in body["episodes"]]
    assert stamps == sorted(stamps)
    assert body["active"] == 2 and body["expired"] == 0


async def test_timeline_rejects_unsafe_agent_identifiers(harness):
    response = await harness.client.get(
        "/api/v1/timeline?agent_id=x%27%20OR%201%3D1", headers=READER
    )
    assert response.status_code == 422


async def test_episode_lookup_rejects_non_uuid_ids_and_misses_cleanly(harness):
    assert (
        await harness.client.get("/api/v1/episodes/not-a-uuid", headers=READER)
    ).status_code == 422
    missing = await harness.client.get(
        "/api/v1/episodes/00000000-0000-4000-8000-000000000000", headers=READER
    )
    assert missing.status_code == 404


async def test_audit_is_operator_only_and_carries_no_episode_content(harness):
    await harness.client.post(
        "/api/v1/episodes",
        json=write_body(content="Customer phone 555-0199 said the MFA token is stale."),
        headers={**WRITER, "Idempotency-Key": "audit-1"},
    )
    await harness.client.post("/api/v1/recall", json=recall_body(), headers=READER)
    assert (await harness.client.get("/api/v1/audit", headers=WRITER)).status_code == 403
    events = (await harness.client.get("/api/v1/audit", headers=OPS)).json()
    actions = {event["action"] for event in events}
    assert {"write", "recall"} <= actions
    serialised = str(events)
    assert "MFA token" not in serialised and "555-0199" not in serialised
    write_event = next(event for event in events if event["action"] == "write")
    assert write_event["actor"] == "alice-writer"
    assert write_event["policy_version"] == "memory-policy.v1"
    assert write_event["outcome"] == "succeeded"


async def test_denied_attempts_are_audited(harness):
    await harness.client.post(
        "/api/v1/episodes",
        json=write_body(),
        headers={**READER, "Idempotency-Key": "denied-audit"},
    )
    events = (await harness.client.get("/api/v1/audit", headers=OPS)).json()
    denied = [event for event in events if event["outcome"] == "denied"]
    assert denied and denied[0]["error_code"] == "ROLE_REQUIRED"


async def test_metrics_are_operator_only_and_queryable(harness):
    await harness.client.post(
        "/api/v1/episodes", json=write_body(), headers={**WRITER, "Idempotency-Key": "metric-1"}
    )
    assert (await harness.client.get("/metrics", headers=READER)).status_code == 403
    text = (await harness.client.get("/metrics", headers=OPS)).text
    assert 'p16_operations_total{action="write",outcome="succeeded"}' in text
    assert "p16_operation_duration_seconds" in text


async def test_write_and_recall_emit_correlated_spans():
    exporter = InMemorySpanExporter()
    async with open_harness() as h:
        provider = trace.get_tracer_provider()
        if hasattr(provider, "add_span_processor"):
            provider.add_span_processor(SimpleSpanProcessor(exporter))
        await h.client.post(
            "/api/v1/episodes", json=write_body(), headers={**WRITER, "Idempotency-Key": "span-1"}
        )
        await h.client.post("/api/v1/recall", json=recall_body(), headers=READER)
    names = {span.name for span in exporter.get_finished_spans()}
    assert {"memory.write", "memory.embed", "memory.persist", "memory.recall"} <= names


async def test_source_endpoint_serves_only_allowlisted_modules(harness):
    ok = await harness.client.get("/api/v1/code/write", headers=READER)
    assert ok.status_code == 200
    assert "async def write_episode" in ok.json()["source"]
    refused = await harness.client.get("/api/v1/code/..%2F..%2Fetc%2Fpasswd", headers=READER)
    assert refused.status_code == 404
    unknown = await harness.client.get("/api/v1/code/secrets", headers=READER)
    assert unknown.json()["error"]["code"] == "MODULE_NOT_FOUND"


async def test_openapi_documents_every_operation_with_summaries_and_tags(harness):
    spec = (await harness.client.get("/openapi.json")).json()
    operations = [
        (path, method, op)
        for path, methods in spec["paths"].items()
        for method, op in methods.items()
        if method in {"get", "post"}
    ]
    assert len(operations) >= 12
    for path, method, op in operations:
        assert op.get("summary"), f"{method} {path} has no summary"
        assert op.get("tags"), f"{method} {path} has no tags"
    assert "/api/v1/episodes" in spec["paths"]
    assert spec["info"]["title"].startswith("P16")


async def test_responses_carry_a_request_id_and_no_store_cache_header(harness):
    response = await harness.client.get("/api/v1/session", headers=READER)
    assert response.headers["X-Request-ID"]
    assert response.headers["Cache-Control"] == "no-store"
    assert response.headers["X-Content-Type-Options"] == "nosniff"
