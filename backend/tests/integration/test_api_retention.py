"""Retention: dry run, purge with tombstone, idempotent expiry and role gating."""

from datetime import UTC, datetime, timedelta

import pytest

from tests.conftest import OPS, READER, WRITER, expire_body, recall_body, write_body

pytestmark = pytest.mark.db

FUTURE = (datetime.now(UTC) + timedelta(days=2)).isoformat()


async def write_short_lived(harness, key: str, **overrides):
    response = await harness.client.post(
        "/api/v1/episodes",
        json=write_body(retention_days=1, **overrides),
        headers={**WRITER, "Idempotency-Key": key},
    )
    assert response.status_code == 201, response.text
    return response.json()["episode"]["id"]


async def test_dry_run_counts_matches_and_changes_nothing(harness):
    episode_id = await write_short_lived(harness, "dry-1")
    response = await harness.client.post(
        "/api/v1/retention/expire",
        json=expire_body(as_of=FUTURE, dry_run=True),
        headers={**OPS, "Idempotency-Key": "dry-run-1"},
    )
    assert response.status_code == 200
    assert response.json()["status"] == "dry_run"
    assert response.json()["matched"] == 1
    assert response.json()["expired"] == 0
    episode = (await harness.client.get(f"/api/v1/episodes/{episode_id}", headers=OPS)).json()
    assert episode["status"] == "active" and episode["content"]


async def test_expiry_purges_content_and_keeps_a_provenance_tombstone(harness):
    episode_id = await write_short_lived(harness, "purge-1", source_ref="ticket-9")
    before = (await harness.client.get(f"/api/v1/episodes/{episode_id}", headers=OPS)).json()
    response = await harness.client.post(
        "/api/v1/retention/expire",
        json=expire_body(as_of=FUTURE),
        headers={**OPS, "Idempotency-Key": "purge-run-1"},
    )
    assert response.status_code == 200
    assert response.json()["expired"] == 1
    assert episode_id in response.json()["expired_ids"]

    tombstone = (await harness.client.get(f"/api/v1/episodes/{episode_id}", headers=OPS)).json()
    assert tombstone["status"] == "expired"
    assert tombstone["content"] is None
    assert tombstone["expired_at"] is not None
    assert tombstone["content_sha256"] == before["content_sha256"]
    assert tombstone["provenance"]["source_ref"] == "ticket-9"
    assert tombstone["metadata"] == {}


async def test_expired_episodes_are_no_longer_recalled(harness):
    await write_short_lived(harness, "recall-before")
    await harness.client.post(
        "/api/v1/retention/expire",
        json=expire_body(as_of=FUTURE),
        headers={**OPS, "Idempotency-Key": "recall-sweep"},
    )
    response = await harness.client.post(
        "/api/v1/recall",
        json=recall_body(as_of=FUTURE),
        headers=READER,
    )
    assert response.json()["hits"] == []
    assert response.json()["excluded_expired"] == 1


async def test_retention_window_is_respected_before_expiry(harness):
    await write_short_lived(harness, "still-open")
    response = await harness.client.post(
        "/api/v1/retention/expire",
        json=expire_body(),
        headers={**OPS, "Idempotency-Key": "too-early"},
    )
    assert response.json()["matched"] == 0
    assert response.json()["expired"] == 0


async def test_expiry_replay_returns_the_stored_result(harness):
    await write_short_lived(harness, "replay-src")
    headers = {**OPS, "Idempotency-Key": "expire-replay"}
    first = await harness.client.post(
        "/api/v1/retention/expire", json=expire_body(as_of=FUTURE), headers=headers
    )
    second = await harness.client.post(
        "/api/v1/retention/expire", json=expire_body(as_of=FUTURE), headers=headers
    )
    assert first.status_code == 200 and second.status_code == 200
    assert second.json()["expired"] == first.json()["expired"] == 1
    assert second.json()["operation_id"] == first.json()["operation_id"]


async def test_expiry_key_reused_with_different_body_conflicts(harness):
    headers = {**OPS, "Idempotency-Key": "expire-conflict"}
    await harness.client.post("/api/v1/retention/expire", json=expire_body(), headers=headers)
    response = await harness.client.post(
        "/api/v1/retention/expire", json=expire_body(dry_run=False, limit=5), headers=headers
    )
    assert response.status_code == 409
    assert response.json()["error"]["code"] == "IDEMPOTENCY_CONFLICT"


async def test_limit_boundary_expires_in_batches(harness):
    for index in range(3):
        await write_short_lived(harness, f"batch-{index}")
    first = await harness.client.post(
        "/api/v1/retention/expire",
        json=expire_body(as_of=FUTURE, limit=2),
        headers={**OPS, "Idempotency-Key": "batch-a"},
    )
    assert first.json()["matched"] == 3
    assert first.json()["expired"] == 2
    second = await harness.client.post(
        "/api/v1/retention/expire",
        json=expire_body(as_of=FUTURE, limit=2),
        headers={**OPS, "Idempotency-Key": "batch-b"},
    )
    assert second.json()["expired"] == 1
    assert await harness.count("episodes", "status = 'expired' AND content IS NULL") == 3


@pytest.mark.parametrize(
    "headers,caller",
    [(WRITER, "alice-writer"), (READER, "alice-reader")],
    ids=["writer", "reader"],
)
async def test_writer_and_reader_cannot_expire(harness, headers, caller):
    await write_short_lived(harness, f"rbac-{caller}")
    response = await harness.client.post(
        "/api/v1/retention/expire",
        json=expire_body(as_of=FUTURE, caller_id=caller),
        headers={**headers, "Idempotency-Key": f"rbac-{caller}"},
    )
    assert response.status_code == 403
    assert response.json()["error"]["code"] == "ROLE_REQUIRED"
    assert await harness.count("episodes", "status = 'active'") == 1


async def test_expiry_is_scoped_to_one_agent_when_requested(harness):
    await write_short_lived(harness, "agent-a", agent_id="agent-a")
    await write_short_lived(harness, "agent-b", agent_id="agent-b")
    response = await harness.client.post(
        "/api/v1/retention/expire",
        json=expire_body(as_of=FUTURE, agent_id="agent-a"),
        headers={**OPS, "Idempotency-Key": "scoped-expire"},
    )
    assert response.json()["expired"] == 1
    assert await harness.count("episodes", "agent_id = 'agent-b' AND status = 'active'") == 1


async def test_expiry_never_touches_another_tenant(harness):
    await write_short_lived(harness, "tenant-a-episode")
    response = await harness.client.post(
        "/api/v1/retention/expire",
        json=expire_body(tenant_id="tenant-b", caller_id="bob-ops", as_of=FUTURE),
        headers={
            "X-API-Key": "key-bob-ops-0000000000000000000000005",
            "Idempotency-Key": "tenant-b-sweep",
        },
    )
    assert response.status_code == 200
    assert response.json()["expired"] == 0
    assert await harness.count("episodes", "tenant_id = 'tenant-a' AND status = 'active'") == 1
