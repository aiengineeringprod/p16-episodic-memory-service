"""The one interface every embedding adapter implements.

An adapter translates one text into one vector, or raises one of the errors in app.errors.
Retries, deadlines and backoff live in memory/write.py and memory/recall.py, so they behave
identically for every adapter.
"""

from abc import ABC, abstractmethod
from typing import ClassVar

EMBEDDING_DIMENSIONS = 384


class Embedder(ABC):
    name: ClassVar[str]
    model: ClassVar[str]
    deterministic: ClassVar[bool]
    supports_fault_injection: ClassVar[bool] = False

    @property
    def configured(self) -> bool:
        return True

    @abstractmethod
    async def embed(
        self, text: str, *, attempt: int = 1, scenario: str = "none"
    ) -> list[float]: ...

    async def aclose(self) -> None:
        return None
