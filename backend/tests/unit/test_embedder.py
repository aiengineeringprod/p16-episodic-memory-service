import asyncio
import math

import pytest

from app.errors import ProviderTimeout, ProviderUnavailable
from app.providers.fixture import FixtureEmbedder, hashed_vector


def test_vector_is_deterministic_and_unit_length():
    first = hashed_vector("reset the MFA device for the customer")
    second = hashed_vector("reset the MFA device for the customer")
    assert first == second
    assert len(first) == 384
    assert math.isclose(math.sqrt(sum(v * v for v in first)), 1.0, rel_tol=1e-4)


def test_shared_words_rank_closer_than_unrelated_text():
    query = hashed_vector("reset MFA device")
    related = hashed_vector("customer asked to reset MFA device")
    unrelated = hashed_vector("quarterly revenue forecast for europe")

    def cosine(a, b):
        return sum(x * y for x, y in zip(a, b, strict=True))

    assert cosine(query, related) > cosine(query, unrelated)


def test_empty_text_still_yields_a_valid_vector():
    vector = hashed_vector("!!!")
    assert vector[0] == 1.0 and len(vector) == 384


@pytest.mark.asyncio
async def test_unavailable_scenario_always_raises():
    with pytest.raises(ProviderUnavailable):
        await FixtureEmbedder().embed("x", attempt=1, scenario="embedding_unavailable")


@pytest.mark.asyncio
async def test_timeout_then_ok_only_fails_the_first_attempt():
    embedder = FixtureEmbedder()
    with pytest.raises(ProviderTimeout):
        await embedder.embed("x", attempt=1, scenario="embedding_timeout_then_ok")
    assert len(await embedder.embed("x", attempt=2, scenario="embedding_timeout_then_ok")) == 384


@pytest.mark.asyncio
async def test_fixture_embedder_declares_fault_injection():
    assert FixtureEmbedder.supports_fault_injection is True
    await asyncio.sleep(0)
