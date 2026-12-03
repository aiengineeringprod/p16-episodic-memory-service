"""Timeouts, retries, bounded failure, lost acknowledgements and reconciliation."""

import asyncio
import time
from datetime import UTC, datetime, timedelta

import pytest

from app.contracts import EpisodeWrite
from app.memory.write import episode_id_for
from app.providers import FixtureEmbedder
from tests.conftest import WRITER, make_settings, open_harness, write_body

pytestmark = pytest.mark.db


class SlowEmbedder(FixtureEmbedder):
    async def embed(self, text, *, attempt=1, scenario="none"):
        await asyncio.sleep(1.0)
        return await super().embed(text, attempt=attempt, scenario=scenario)


async def test_timeout_then_success_is_retried_and_counted(harness):
    response = await harness.client.post(
        "/api/v1/episodes",
        json=write_body(scenario="embedding_timeout_then_ok"),
        headers={**WRITER, "Idempotency-Key": "retry-ok"},
    )
    assert response.status_code == 201
    assert response.json()["embedding_attempts"] == 2
    assert await harness.count("episodes") == 1


async def test_persistent_unavailability_fails_closed_and_stores_nothing(harness):
    headers = {**WRITER, "Idempotency-Key": "unavailable-1"}
    response = await harness.client.post(
        "/api/v1/episodes", json=write_body(scenario="embedding_unavailable"), headers=headers
    )
    assert response.status_code == 503
    assert response.json()["error"]["code"] == "EMBEDDER_UNAVAILABLE"
    assert await harness.count("episodes") == 0


async def test_failed_key_replays_the_stored_failure_without_new_attempts(harness):
    headers = {**WRITER, "Idempotency-Key": "unavailable-replay"}
    await harness.client.post(
        "/api/v1/episodes", json=write_body(scenario="embedding_unavailable"), headers=headers
    )
    again = await harness.client.post(
        "/api/v1/episodes", json=write_body(scenario="embedding_unavailable"), headers=headers
    )
    assert again.status_code == 503
    assert again.json()["error"]["code"] == "EMBEDDER_UNAVAILABLE"


async def test_slow_embedder_hits_the_deadline_and_stores_nothing():
    async with open_harness(embedder=SlowEmbedder()) as h:
        started = time.monotonic()
        response = await h.client.post(
            "/api/v1/episodes",
            json=write_body(deadline_ms=100),
            headers={**WRITER, "Idempotency-Key": "deadline-1"},
        )
        assert response.status_code == 504
        assert response.json()["error"]["code"] == "DEPENDENCY_TIMEOUT"
        assert time.monotonic() - started < 0.8
        assert await h.count("episodes") == 0


async def test_lost_acknowledgement_is_reported_as_unknown_not_success(harness):
    response = await harness.client.post(
        "/api/v1/episodes",
        json=write_body(scenario="crash_after_commit"),
        headers={**WRITER, "Idempotency-Key": "lost-ack"},
    )
    assert response.status_code == 504
    assert response.json()["error"]["code"] == "UNKNOWN_REMOTE_OUTCOME"
    assert await harness.count("episodes") == 1  # the row did commit


async def test_replay_inside_the_lease_is_refused_while_in_flight(harness):
    headers = {**WRITER, "Idempotency-Key": "lost-ack-lease"}
    await harness.client.post(
        "/api/v1/episodes", json=write_body(scenario="crash_after_commit"), headers=headers
    )
    # A replay must repeat the identical payload, including the scenario, to match the key.
    response = await harness.client.post(
        "/api/v1/episodes", json=write_body(scenario="crash_after_commit"), headers=headers
    )
    assert response.status_code == 409
    assert response.json()["error"]["code"] == "OPERATION_IN_PROGRESS"


async def test_replay_after_lease_reconciles_to_the_committed_episode_without_duplicates():
    async with open_harness(make_settings(lease_seconds=0)) as h:
        headers = {**WRITER, "Idempotency-Key": "lost-ack-reconcile"}
        lost = await h.client.post(
            "/api/v1/episodes", json=write_body(scenario="crash_after_commit"), headers=headers
        )
        assert lost.status_code == 504
        reconciled = await h.client.post(
            "/api/v1/episodes", json=write_body(scenario="crash_after_commit"), headers=headers
        )
        assert reconciled.status_code == 200
        assert reconciled.json()["status"] == "replayed"
        assert reconciled.json()["episode"]["id"] == str(
            episode_id_for("tenant-a", "lost-ack-reconcile")
        )
        assert await h.count("episodes") == 1


async def test_expired_lease_without_a_committed_row_is_marked_not_committed():
    async with open_harness(make_settings(lease_seconds=0)) as h:
        body = EpisodeWrite(**write_body())
        now = datetime.now(UTC)
        await h.store.begin_operation(
            tenant_id="tenant-a",
            key="never-committed",
            action="write",
            fingerprint=body.fingerprint(),
            now=now,
            lease_expires_at=now + timedelta(seconds=0),
        )
        assert not await h.store.episode_exists(
            "tenant-a", episode_id_for("tenant-a", "never-committed")
        )
        headers = {**WRITER, "Idempotency-Key": "never-committed"}
        first = await h.client.post("/api/v1/episodes", json=write_body(), headers=headers)
        assert first.status_code == 409
        assert first.json()["error"]["code"] == "NOT_COMMITTED"
        second = await h.client.post("/api/v1/episodes", json=write_body(), headers=headers)
        assert second.json()["error"]["code"] == "NOT_COMMITTED"
        assert await h.count("episodes") == 0


async def test_concurrency_limit_rejects_without_queueing():
    async with open_harness(make_settings(max_concurrent_operations=0)) as h:
        response = await h.client.post(
            "/api/v1/episodes", json=write_body(), headers={**WRITER, "Idempotency-Key": "cap-1"}
        )
        assert response.status_code == 429
        assert response.json()["error"]["code"] == "CAPACITY_EXHAUSTED"
        assert await h.count("episodes") == 0
