"""Embedding under a deadline with bounded retries. Shared by write and recall.

Embedding is a pure function of its input, so a timed-out or unavailable call is retry-safe. Retries
stop at the attempt limit, and never start a backoff that would end after the deadline.
"""

import asyncio
import time

from ..config import Settings
from ..errors import DomainError, ProviderRejected, ProviderTimeout, ProviderUnavailable
from ..providers.base import Embedder
from ..telemetry import embedding_attempts, retries

# Stored failure codes map back to the same HTTP status when an idempotent replay returns them.
FAILURE_RESPONSES: dict[str, tuple[int, str]] = {
    "DEPENDENCY_TIMEOUT": (
        504,
        "The embedder did not answer inside the deadline. Nothing was stored.",
    ),
    "EMBEDDER_UNAVAILABLE": (503, "The embedder failed after bounded retries. Nothing was stored."),
    "EMBEDDER_REJECTED": (503, "The embedder rejected the request. Nothing was stored."),
    "NOT_COMMITTED": (
        409,
        "An earlier attempt with this key did not commit. Retry with a new Idempotency-Key.",
    ),
}


def failure(code: str) -> DomainError:
    status, message = FAILURE_RESPONSES.get(code, (500, "Unexpected local failure"))
    return DomainError(status, code, message)


async def embed_with_policy(
    embedder: Embedder,
    settings: Settings,
    text: str,
    *,
    scenario: str,
    deadline: float,
) -> tuple[list[float], int]:
    """Return (vector, attempts) or raise a DomainError carrying the taxonomy code."""
    attempt = 0
    while True:
        attempt += 1
        remaining = deadline - time.monotonic()
        if remaining <= 0:
            embedding_attempts.labels(outcome="timeout").inc()
            raise failure("DEPENDENCY_TIMEOUT")
        try:
            vector = await asyncio.wait_for(
                embedder.embed(text, attempt=attempt, scenario=scenario), timeout=remaining
            )
            embedding_attempts.labels(outcome="ok").inc()
            return vector, attempt
        except ProviderRejected as exc:
            embedding_attempts.labels(outcome="rejected").inc()
            raise failure("EMBEDDER_REJECTED") from exc
        except (TimeoutError, ProviderTimeout) as exc:
            category, code = "timeout", "DEPENDENCY_TIMEOUT"
            error: Exception = exc
        except ProviderUnavailable as exc:
            category, code = "unavailable", "EMBEDDER_UNAVAILABLE"
            error = exc
        embedding_attempts.labels(outcome=category).inc()
        backoff = min(
            settings.backoff_base_seconds * (2 ** (attempt - 1)), settings.backoff_cap_seconds
        )
        if attempt > settings.max_retries or time.monotonic() + backoff >= deadline:
            raise failure(code) from error
        retries.labels(category=category).inc()
        await asyncio.sleep(backoff)
