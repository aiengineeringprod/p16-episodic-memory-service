"""Write endpoint: contract, idempotency, identity and role checks."""

from datetime import UTC, datetime, timedelta

import pytest

from tests.conftest import BOB_WRITER, READER, WRITER, open_harness, write_body

pytestmark = pytest.mark.db


async def test_write_returns_201_with_provenance_validity_and_retention(harness):
    response = await harness.client.post(
        "/api/v1/episodes",
        json=write_body(valid_from="2026-12-03T09:00:00Z", retention_days=30),
        headers={**WRITER, "Idempotency-Key": "write-001"},
    )
    assert response.status_code == 201
    body = response.json()
    assert body["status"] == "stored"
    assert body["embedding_attempts"] == 1
    episode = body["episode"]
    assert episode["status"] == "active"
    assert episode["untrusted"] is True
    assert episode["provenance"]["recorded_by"] == "alice-writer"
    assert episode["provenance"]["source_ref"] == "ticket-1042#step-3"
    assert episode["valid_from"].startswith("2026-12-03T09:00:00")
    assert episode["valid_until"] is None
    assert episode["content_sha256"] and len(episode["content_sha256"]) == 64
    assert response.headers["Location"] == f"/api/v1/episodes/{episode['id']}"
    assert response.headers["X-Request-ID"]


async def test_retention_is_counted_from_creation(harness):
    body = (
        await harness.client.post(
            "/api/v1/episodes",
            json=write_body(retention_days=7),
            headers={**WRITER, "Idempotency-Key": "write-retention"},
        )
    ).json()
    created = datetime.fromisoformat(body["episode"]["created_at"])
    expires = datetime.fromisoformat(body["episode"]["expires_at"])
    assert timedelta(days=6, hours=23) < expires - created <= timedelta(days=7, seconds=5)


async def test_replayed_key_returns_the_same_episode_with_200(harness):
    headers = {**WRITER, "Idempotency-Key": "write-replay"}
    first = await harness.client.post("/api/v1/episodes", json=write_body(), headers=headers)
    second = await harness.client.post("/api/v1/episodes", json=write_body(), headers=headers)
    assert first.status_code == 201
    assert second.status_code == 200
    assert second.json()["status"] == "replayed"
    assert second.json()["episode"]["id"] == first.json()["episode"]["id"]
    assert await harness.count("episodes") == 1


async def test_key_reused_with_different_payload_is_a_conflict(harness):
    headers = {**WRITER, "Idempotency-Key": "write-conflict"}
    await harness.client.post("/api/v1/episodes", json=write_body(), headers=headers)
    response = await harness.client.post(
        "/api/v1/episodes", json=write_body(content="A different episode."), headers=headers
    )
    assert response.status_code == 409
    assert response.json()["error"]["code"] == "IDEMPOTENCY_CONFLICT"
    assert await harness.count("episodes") == 1


async def test_missing_idempotency_key_is_rejected_before_any_write(harness):
    response = await harness.client.post("/api/v1/episodes", json=write_body(), headers=WRITER)
    assert response.status_code == 422
    assert response.json()["error"]["code"] == "VALIDATION_FAILED"
    assert await harness.count("episodes") == 0


async def test_reader_role_cannot_write_and_the_denial_is_audited(harness):
    response = await harness.client.post(
        "/api/v1/episodes",
        json=write_body(caller_id="alice-reader"),
        headers={**READER, "Idempotency-Key": "write-denied"},
    )
    assert response.status_code == 403
    assert response.json()["error"]["code"] == "ROLE_REQUIRED"
    assert await harness.count("episodes") == 0
    audit = await harness.client.get("/api/v1/audit", headers=WRITER)
    assert audit.status_code == 403


async def test_body_identity_must_match_the_credential(harness):
    response = await harness.client.post(
        "/api/v1/episodes",
        json=write_body(tenant_id="tenant-b"),
        headers={**WRITER, "Idempotency-Key": "write-spoof"},
    )
    assert response.status_code == 403
    assert response.json()["error"]["code"] == "IDENTITY_MISMATCH"
    assert await harness.count("episodes") == 0


async def test_same_key_in_another_tenant_is_a_separate_episode(harness):
    key = {"Idempotency-Key": "shared-key-name"}
    alice = await harness.client.post(
        "/api/v1/episodes", json=write_body(), headers={**WRITER, **key}
    )
    bob = await harness.client.post(
        "/api/v1/episodes",
        json=write_body(tenant_id="tenant-b", caller_id="bob-writer"),
        headers={**BOB_WRITER, **key},
    )
    assert alice.status_code == 201 and bob.status_code == 201
    assert alice.json()["episode"]["id"] != bob.json()["episode"]["id"]
    assert bob.json()["episode"]["tenant_id"] == "tenant-b"


async def test_content_length_boundary_is_inclusive(harness):
    ok = await harness.client.post(
        "/api/v1/episodes",
        json=write_body(content="x" * 4000),
        headers={**WRITER, "Idempotency-Key": "boundary-ok"},
    )
    too_long = await harness.client.post(
        "/api/v1/episodes",
        json=write_body(content="x" * 4001),
        headers={**WRITER, "Idempotency-Key": "boundary-too-long"},
    )
    assert ok.status_code == 201
    assert too_long.status_code == 422


async def test_validation_errors_name_fields_but_never_echo_content(harness):
    secret_text = "SECRET-PHRASE-DO-NOT-ECHO " + "x" * 4100
    response = await harness.client.post(
        "/api/v1/episodes",
        json=write_body(content=secret_text),
        headers={**WRITER, "Idempotency-Key": "echo-check"},
    )
    assert response.status_code == 422
    assert "SECRET-PHRASE" not in response.text
    assert "content" in response.json()["error"]["message"]


async def test_invalid_validity_window_is_rejected(harness):
    response = await harness.client.post(
        "/api/v1/episodes",
        json=write_body(valid_from="2026-12-03T09:00:00Z", valid_until="2026-12-03T08:00:00Z"),
        headers={**WRITER, "Idempotency-Key": "bad-window"},
    )
    assert response.status_code == 422


@pytest.mark.parametrize("days,status", [(365, 201), (366, 422)])
async def test_retention_upper_boundary(harness, days, status):
    response = await harness.client.post(
        "/api/v1/episodes",
        json=write_body(retention_days=days),
        headers={**WRITER, "Idempotency-Key": f"retention-{days}"},
    )
    assert response.status_code == status


async def test_stored_timestamps_are_utc_aware(harness):
    response = await harness.client.post(
        "/api/v1/episodes", json=write_body(), headers={**WRITER, "Idempotency-Key": "tz-check"}
    )
    created = datetime.fromisoformat(response.json()["episode"]["created_at"])
    assert created.tzinfo is not None and created.utcoffset() == UTC.utcoffset(None)


async def test_open_harness_is_reusable_for_isolated_runs():
    async with open_harness() as first:
        await first.client.post(
            "/api/v1/episodes", json=write_body(), headers={**WRITER, "Idempotency-Key": "iso-1"}
        )
    async with open_harness() as second:
        assert await second.count("episodes") == 0
