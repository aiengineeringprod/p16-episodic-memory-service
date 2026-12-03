"""Timeout, retry and deadline semantics of the shared embedding policy."""

import time

import pytest

from app.config import Settings
from app.errors import DomainError, ProviderRejected, ProviderTimeout, ProviderUnavailable
from app.memory.embedding import embed_with_policy
from tests.conftest import make_settings


class ScriptedEmbedder:
    """Replays a fixed list of outcomes: exceptions are raised, anything else is a vector."""

    name = "scripted"
    supports_fault_injection = False

    def __init__(self, outcomes, delay: float = 0.0):
        self.outcomes = list(outcomes)
        self.calls = 0
        self.delay = delay

    async def embed(self, text, *, attempt=1, scenario="none"):
        import asyncio

        self.calls += 1
        if self.delay:
            await asyncio.sleep(self.delay)
        outcome = self.outcomes.pop(0) if self.outcomes else [1.0]
        if isinstance(outcome, Exception):
            raise outcome
        return outcome


def settings(**overrides) -> Settings:
    return make_settings(**overrides)


async def run(embedder, cfg, deadline_in=2.0):
    return await embed_with_policy(
        embedder, cfg, "text", scenario="none", deadline=time.monotonic() + deadline_in
    )


@pytest.mark.asyncio
async def test_transient_failures_are_retried_within_the_limit():
    embedder = ScriptedEmbedder([ProviderUnavailable(), ProviderTimeout(), [0.5]])
    vector, attempts = await run(embedder, settings(max_retries=2))
    assert vector == [0.5]
    assert attempts == 3
    assert embedder.calls == 3


@pytest.mark.asyncio
async def test_retry_limit_is_a_hard_boundary():
    embedder = ScriptedEmbedder([ProviderUnavailable()] * 5)
    with pytest.raises(DomainError) as caught:
        await run(embedder, settings(max_retries=2))
    assert caught.value.code == "EMBEDDER_UNAVAILABLE"
    assert caught.value.status == 503
    assert embedder.calls == 3  # one attempt plus two retries, no more


@pytest.mark.asyncio
async def test_rejected_requests_are_never_retried():
    embedder = ScriptedEmbedder([ProviderRejected(), [1.0]])
    with pytest.raises(DomainError) as caught:
        await run(embedder, settings(max_retries=5))
    assert caught.value.code == "EMBEDDER_REJECTED"
    assert embedder.calls == 1


@pytest.mark.asyncio
async def test_slow_embedder_is_cut_off_at_the_deadline():
    embedder = ScriptedEmbedder([[1.0]], delay=1.0)
    started = time.monotonic()
    with pytest.raises(DomainError) as caught:
        await run(embedder, settings(), deadline_in=0.05)
    assert caught.value.code == "DEPENDENCY_TIMEOUT"
    assert caught.value.status == 504
    assert time.monotonic() - started < 0.5


@pytest.mark.asyncio
async def test_no_retry_starts_when_its_backoff_would_pass_the_deadline():
    embedder = ScriptedEmbedder([ProviderUnavailable(), [1.0]])
    cfg = settings(backoff_base_seconds=5.0, backoff_cap_seconds=5.0, max_retries=3)
    with pytest.raises(DomainError) as caught:
        await run(embedder, cfg, deadline_in=0.5)
    assert caught.value.code == "EMBEDDER_UNAVAILABLE"
    assert embedder.calls == 1


@pytest.mark.asyncio
async def test_exhausted_deadline_fails_before_calling_the_embedder():
    embedder = ScriptedEmbedder([[1.0]])
    with pytest.raises(DomainError) as caught:
        await embed_with_policy(
            embedder, settings(), "text", scenario="none", deadline=time.monotonic() - 1
        )
    assert caught.value.code == "DEPENDENCY_TIMEOUT"
    assert embedder.calls == 0
