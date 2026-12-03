"""Shared fixtures. Integration and adversarial tests run against a real PostgreSQL with pgvector.

TEST_DATABASE_URL must point at a database whose name starts with p16_test; tables are truncated
between tests. Unit tests do not touch the database.
"""

import asyncio
import os
from contextlib import asynccontextmanager
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta

import httpx
import pytest
from sqlalchemy import text

from app.config import Settings
from app.contracts import Principal
from app.main import create_app
from app.providers import FixtureEmbedder

DB_URL = os.getenv("TEST_DATABASE_URL", "postgresql+asyncpg://postgres@127.0.0.1:55440/p16_test")

KEYS: dict[str, Principal] = {
    "key-alice-writer-0000000000000000000001": Principal(
        tenant_id="tenant-a", caller_id="alice-writer", role="writer"
    ),
    "key-alice-reader-0000000000000000000002": Principal(
        tenant_id="tenant-a", caller_id="alice-reader", role="reader"
    ),
    "key-alice-ops-000000000000000000000003": Principal(
        tenant_id="tenant-a", caller_id="alice-ops", role="operator"
    ),
    "key-bob-writer-00000000000000000000004": Principal(
        tenant_id="tenant-b", caller_id="bob-writer", role="writer"
    ),
    "key-bob-ops-0000000000000000000000005": Principal(
        tenant_id="tenant-b", caller_id="bob-ops", role="operator"
    ),
}

HEADERS = {principal.caller_id: {"X-API-Key": key} for key, principal in KEYS.items()}
WRITER = HEADERS["alice-writer"]
READER = HEADERS["alice-reader"]
OPS = HEADERS["alice-ops"]
BOB_WRITER = HEADERS["bob-writer"]
BOB_OPS = HEADERS["bob-ops"]


def make_settings(**overrides) -> Settings:
    values = {
        "database_url": DB_URL,
        "auth_keys": dict(KEYS),
        "default_deadline_ms": 2000,
        "max_retries": 2,
        "backoff_base_seconds": 0.001,
        "backoff_cap_seconds": 0.005,
        "lease_seconds": 30,
        "max_concurrent_operations": 16,
    }
    values.update(overrides)
    return Settings(**values)


def write_body(**overrides) -> dict:
    body = {
        "tenant_id": "tenant-a",
        "caller_id": "alice-writer",
        "purpose": "support-triage",
        "agent_id": "triage-agent",
        "session_id": "session-1",
        "content": "Customer asked to reset MFA. Agent suggested the self-service portal.",
        "source": "agent",
        "source_ref": "ticket-1042#step-3",
        "retention_days": 30,
        "metadata": {"channel": "email"},
    }
    body.update(overrides)
    return body


def recall_body(**overrides) -> dict:
    body = {
        "tenant_id": "tenant-a",
        "caller_id": "alice-reader",
        "purpose": "support-triage",
        "agent_id": "triage-agent",
        "query": "reset MFA self-service portal",
        "top_k": 5,
    }
    body.update(overrides)
    return body


def expire_body(**overrides) -> dict:
    body = {
        "tenant_id": "tenant-a",
        "caller_id": "alice-ops",
        "purpose": "retention-sweep",
    }
    body.update(overrides)
    return body


@dataclass
class Harness:
    client: httpx.AsyncClient
    app: object

    @property
    def store(self):
        return self.app.state.store

    async def count(self, table: str, where: str = "true") -> int:
        async with self.store.engine.connect() as conn:
            result = await conn.execute(text(f"SELECT count(*) FROM {table} WHERE {where}"))
            return int(result.scalar_one())


@asynccontextmanager
async def open_harness(settings: Settings | None = None, embedder=None):
    app = create_app(settings or make_settings(), embedder=embedder or FixtureEmbedder())
    async with app.router.lifespan_context(app):
        async with app.state.store.engine.begin() as conn:
            await conn.execute(text("TRUNCATE episodes, memory_operations, audit_events"))
        transport = httpx.ASGITransport(app=app)
        async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
            yield Harness(client=client, app=app)


@pytest.fixture
async def harness():
    async with open_harness() as h:
        yield h


@pytest.fixture
def now() -> datetime:
    return datetime.now(UTC)


def ts(offset_hours: float = 0.0) -> str:
    return (datetime.now(UTC) + timedelta(hours=offset_hours)).isoformat()


__all__ = [
    "HEADERS",
    "KEYS",
    "BOB_OPS",
    "BOB_WRITER",
    "OPS",
    "READER",
    "WRITER",
    "Harness",
    "asyncio",
    "expire_body",
    "make_settings",
    "open_harness",
    "recall_body",
    "ts",
    "write_body",
]
