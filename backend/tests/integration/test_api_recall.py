"""Recall endpoint: ranking, scope, temporal validity and read-only behaviour."""

from datetime import UTC, datetime, timedelta

import pytest

from tests.conftest import BOB_WRITER, READER, WRITER, recall_body, write_body

pytestmark = pytest.mark.db


async def seed(harness, **overrides):
    contents = [
        "Customer asked to reset MFA. Agent suggested the self-service portal.",
        "Refund of 40 EUR approved for a duplicate invoice.",
        "Weather was mild during the regional sales offsite.",
    ]
    for index, content in enumerate(contents):
        response = await harness.client.post(
            "/api/v1/episodes",
            json=write_body(content=content, **overrides),
            headers={**WRITER, "Idempotency-Key": f"seed-{index}-{len(overrides)}"},
        )
        assert response.status_code == 201, response.text


async def test_most_similar_episode_ranks_first_with_evidence(harness):
    await seed(harness)
    response = await harness.client.post("/api/v1/recall", json=recall_body(), headers=READER)
    assert response.status_code == 200
    result = response.json()
    assert result["status"] == "ok"
    assert "MFA" in result["hits"][0]["episode"]["content"]
    assert [hit["rank"] for hit in result["hits"]] == list(range(1, len(result["hits"]) + 1))
    scores = [hit["score"] for hit in result["hits"]]
    assert scores == sorted(scores, reverse=True)
    assert result["evidence_refs"] == [hit["episode"]["id"] for hit in result["hits"]]
    assert result["hits"][0]["episode"]["untrusted"] is True


async def test_top_k_boundary_limits_hits(harness):
    await seed(harness)
    one = await harness.client.post("/api/v1/recall", json=recall_body(top_k=1), headers=READER)
    assert len(one.json()["hits"]) == 1
    too_many = await harness.client.post(
        "/api/v1/recall", json=recall_body(top_k=11), headers=READER
    )
    assert too_many.status_code == 422


async def test_unknown_agent_returns_empty_not_an_error(harness):
    await seed(harness)
    response = await harness.client.post(
        "/api/v1/recall", json=recall_body(agent_id="other-agent"), headers=READER
    )
    assert response.status_code == 200
    assert response.json()["status"] == "empty"
    assert response.json()["hits"] == []


async def test_session_scope_excludes_other_sessions(harness):
    await seed(harness, session_id="session-2")
    response = await harness.client.post(
        "/api/v1/recall", json=recall_body(session_id="session-1"), headers=READER
    )
    assert response.json()["hits"] == []
    response = await harness.client.post(
        "/api/v1/recall", json=recall_body(session_id="session-2"), headers=READER
    )
    assert response.json()["hits"]


async def test_min_score_boundary_filters_weak_matches(harness):
    await seed(harness)
    response = await harness.client.post(
        "/api/v1/recall", json=recall_body(min_score=1.0), headers=READER
    )
    assert response.json()["hits"] == []
    assert response.json()["considered"] >= 1


async def test_episode_not_yet_valid_is_excluded_and_counted(harness):
    future = (datetime.now(UTC) + timedelta(hours=2)).isoformat()
    await harness.client.post(
        "/api/v1/episodes",
        json=write_body(valid_from=future, content="Future MFA reset policy takes effect."),
        headers={**WRITER, "Idempotency-Key": "future-valid"},
    )
    now_result = await harness.client.post(
        "/api/v1/recall", json=recall_body(query="MFA reset policy"), headers=READER
    )
    assert now_result.json()["hits"] == []
    assert now_result.json()["excluded_not_yet_valid"] == 1

    later = (datetime.now(UTC) + timedelta(hours=3)).isoformat()
    later_result = await harness.client.post(
        "/api/v1/recall",
        json=recall_body(query="MFA reset policy", as_of=later),
        headers=READER,
    )
    assert later_result.json()["hits"]


async def test_episode_past_valid_until_is_not_recalled(harness):
    until = (datetime.now(UTC) + timedelta(hours=1)).isoformat()
    await harness.client.post(
        "/api/v1/episodes",
        json=write_body(valid_until=until, content="Promotion code SPRING is valid this week."),
        headers={**WRITER, "Idempotency-Key": "until-1"},
    )
    during = await harness.client.post(
        "/api/v1/recall", json=recall_body(query="promotion code spring"), headers=READER
    )
    assert during.json()["hits"]
    after = await harness.client.post(
        "/api/v1/recall",
        json=recall_body(
            query="promotion code spring",
            as_of=(datetime.now(UTC) + timedelta(hours=2)).isoformat(),
        ),
        headers=READER,
    )
    assert after.json()["hits"] == []


async def test_recall_is_read_only(harness):
    await seed(harness)
    before = await harness.count("episodes")
    await harness.client.post("/api/v1/recall", json=recall_body(), headers=READER)
    assert await harness.count("episodes") == before
    assert await harness.count("episodes", "status = 'active' AND content IS NOT NULL") == before


async def test_other_tenant_cannot_recall_or_fetch_episodes(harness):
    await seed(harness)
    listing = await harness.client.post(
        "/api/v1/recall",
        json=recall_body(tenant_id="tenant-b", caller_id="bob-writer"),
        headers=BOB_WRITER,
    )
    assert listing.status_code == 200
    assert listing.json()["hits"] == []
    episode_id = (
        await harness.client.post("/api/v1/recall", json=recall_body(), headers=READER)
    ).json()["hits"][0]["episode"]["id"]
    foreign = await harness.client.get(f"/api/v1/episodes/{episode_id}", headers=BOB_WRITER)
    assert foreign.status_code == 404
    assert foreign.json()["error"]["code"] == "EPISODE_NOT_FOUND"


async def test_recall_is_denied_without_a_valid_key(harness):
    response = await harness.client.post("/api/v1/recall", json=recall_body())
    assert response.status_code == 401
    assert response.json()["error"]["code"] == "AUTHENTICATION_REQUIRED"
