import math

import pytest
from pydantic import ValidationError

from app.contracts import (
    ERROR_TAXONOMY,
    EpisodeWrite,
    ExpireRequest,
    Principal,
    RecallRequest,
)
from tests.conftest import recall_body, write_body


def test_valid_write_normalises_naive_times_to_utc():
    body = EpisodeWrite(**write_body(valid_from="2026-12-03T09:00:00"))
    assert body.valid_from is not None and body.valid_from.tzinfo is not None
    assert body.valid_from.utcoffset().total_seconds() == 0


def test_valid_until_must_follow_valid_from():
    with pytest.raises(ValidationError, match="valid_until must be after valid_from"):
        EpisodeWrite(
            **write_body(valid_from="2026-12-03T09:00:00Z", valid_until="2026-12-03T08:00:00Z")
        )


def test_equal_validity_bounds_are_rejected():
    with pytest.raises(ValidationError):
        EpisodeWrite(
            **write_body(valid_from="2026-12-03T09:00:00Z", valid_until="2026-12-03T09:00:00Z")
        )


@pytest.mark.parametrize("days", [0, 366])
def test_retention_bounds_are_enforced(days):
    with pytest.raises(ValidationError):
        EpisodeWrite(**write_body(retention_days=days))


def test_retention_boundaries_are_accepted():
    assert EpisodeWrite(**write_body(retention_days=1)).retention_days == 1
    assert EpisodeWrite(**write_body(retention_days=365)).retention_days == 365


def test_content_length_boundary():
    assert EpisodeWrite(**write_body(content="x" * 4000)).content
    with pytest.raises(ValidationError):
        EpisodeWrite(**write_body(content="x" * 4001))
    with pytest.raises(ValidationError):
        EpisodeWrite(**write_body(content=""))


def test_metadata_is_bounded():
    eight = {f"k{i}": i for i in range(8)}
    assert EpisodeWrite(**write_body(metadata=eight)).metadata
    with pytest.raises(ValidationError):
        EpisodeWrite(**write_body(metadata={f"k{i}": i for i in range(9)}))
    with pytest.raises(ValidationError):
        EpisodeWrite(**write_body(metadata={"k": "v" * 201}))


def test_unknown_fields_are_rejected():
    with pytest.raises(ValidationError):
        EpisodeWrite(**write_body(tenant_override="tenant-b"))


@pytest.mark.parametrize("bad", ["", "bad id with spaces", "../escape", "x" * 65, "-leading"])
def test_identifiers_are_pattern_checked(bad):
    with pytest.raises(ValidationError):
        EpisodeWrite(**write_body(agent_id=bad))


def test_fingerprint_ignores_correlation_and_deadline_but_not_content():
    base = EpisodeWrite(**write_body())
    same = EpisodeWrite(**write_body(correlation_id="other-trace", deadline_ms=500))
    different = EpisodeWrite(**write_body(content="a different episode"))
    assert base.fingerprint() == same.fingerprint()
    assert base.fingerprint() != different.fingerprint()


def test_recall_top_k_and_min_score_bounds():
    assert RecallRequest(**recall_body(top_k=10)).top_k == 10
    with pytest.raises(ValidationError):
        RecallRequest(**recall_body(top_k=11))
    with pytest.raises(ValidationError):
        RecallRequest(**recall_body(min_score=1.5))


def test_expire_request_fingerprint_is_stable():
    body = {"tenant_id": "tenant-a", "caller_id": "alice-ops", "purpose": "sweep-test"}
    assert ExpireRequest(**body).fingerprint() == ExpireRequest(**body).fingerprint()


def test_principal_roles_are_closed():
    with pytest.raises(ValidationError):
        Principal(tenant_id="t", caller_id="c", role="admin")


def test_taxonomy_entries_are_unique_and_have_status_codes():
    categories = [entry.category for entry in ERROR_TAXONOMY]
    assert len(categories) == len(set(categories))
    assert all(400 <= entry.http_status < 600 for entry in ERROR_TAXONOMY)
    assert not any(math.isnan(entry.http_status) for entry in ERROR_TAXONOMY)
