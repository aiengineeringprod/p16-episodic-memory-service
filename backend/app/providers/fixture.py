"""Deterministic offline embedder with fault injection. It is not a language model.

Feature hashing over lowercase word tokens: each token adds +/-1 to one of 384 buckets chosen
by SHA-256, then the vector is L2-normalised. Texts that share words land close together, which
is enough to exercise recall ranking, tenant scope and validity without any network call.
"""

import asyncio
import hashlib
import math
import re

from ..errors import ProviderTimeout, ProviderUnavailable
from .base import EMBEDDING_DIMENSIONS, Embedder

_TOKEN = re.compile(r"[a-z0-9]+")


class FixtureEmbedder(Embedder):
    name = "fixture"
    model = "fixture-hash-384"
    deterministic = True
    supports_fault_injection = True

    async def embed(self, text: str, *, attempt: int = 1, scenario: str = "none") -> list[float]:
        await asyncio.sleep(0)
        if scenario == "embedding_unavailable":
            raise ProviderUnavailable()
        if scenario == "embedding_timeout_then_ok" and attempt == 1:
            raise ProviderTimeout()
        return hashed_vector(text)


def hashed_vector(text: str) -> list[float]:
    vector = [0.0] * EMBEDDING_DIMENSIONS
    for token in _TOKEN.findall(text.lower()):
        digest = hashlib.sha256(token.encode()).digest()
        index = int.from_bytes(digest[:4], "big") % EMBEDDING_DIMENSIONS
        sign = 1.0 if digest[4] & 1 else -1.0
        vector[index] += sign
    norm = math.sqrt(sum(value * value for value in vector))
    if norm == 0:
        vector[0] = 1.0
        return vector
    return [round(value / norm, 6) for value in vector]
