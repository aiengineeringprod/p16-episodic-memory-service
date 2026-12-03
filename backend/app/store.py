"""Durable state: episodes, idempotent operations and the audit trail.

SQL is explicit and tenant-scoped in every statement. Episode content is only stored while the
retention window is open; expiry keeps a tombstone (hash, provenance, timestamps) and nothing else.
"""

import json
from datetime import datetime
from typing import Any
from uuid import UUID, uuid4

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncEngine, create_async_engine

from .contracts import EpisodeRecord, Provenance

EMBEDDING_DIMENSIONS = 384

DDL = [
    "CREATE EXTENSION IF NOT EXISTS vector",
    """
    CREATE TABLE IF NOT EXISTS episodes (
      id uuid PRIMARY KEY,
      tenant_id text NOT NULL,
      agent_id text NOT NULL,
      session_id text NOT NULL,
      status text NOT NULL CHECK (status IN ('active', 'expired')),
      source text NOT NULL,
      source_ref text,
      purpose text NOT NULL,
      recorded_by text NOT NULL,
      correlation_id text,
      content text,
      content_sha256 text NOT NULL,
      redactions integer NOT NULL DEFAULT 0,
      risk_flags text[] NOT NULL DEFAULT '{}',
      metadata jsonb NOT NULL DEFAULT '{}'::jsonb,
      valid_from timestamptz NOT NULL,
      valid_until timestamptz,
      expires_at timestamptz NOT NULL,
      created_at timestamptz NOT NULL,
      expired_at timestamptz,
      policy_version text NOT NULL,
      embedding vector(384),
      operation_key text
    )
    """,
    "CREATE INDEX IF NOT EXISTS episodes_timeline ON episodes (tenant_id, agent_id, session_id, valid_from)",
    "CREATE INDEX IF NOT EXISTS episodes_retention ON episodes (tenant_id, status, expires_at)",
    "CREATE INDEX IF NOT EXISTS episodes_embedding ON episodes USING hnsw (embedding vector_cosine_ops) WHERE status = 'active'",
    """
    CREATE TABLE IF NOT EXISTS memory_operations (
      tenant_id text NOT NULL,
      idempotency_key text NOT NULL,
      id uuid NOT NULL,
      action text NOT NULL,
      fingerprint text NOT NULL,
      status text NOT NULL CHECK (status IN ('in_progress', 'succeeded', 'failed')),
      episode_id uuid,
      result jsonb,
      error_code text,
      lease_expires_at timestamptz NOT NULL,
      created_at timestamptz NOT NULL,
      completed_at timestamptz,
      PRIMARY KEY (tenant_id, idempotency_key)
    )
    """,
    """
    CREATE TABLE IF NOT EXISTS audit_events (
      id uuid PRIMARY KEY,
      tenant_id text NOT NULL,
      actor text NOT NULL,
      role text NOT NULL,
      action text NOT NULL,
      resource_id text,
      outcome text NOT NULL,
      error_code text,
      policy_version text NOT NULL,
      correlation_id text,
      created_at timestamptz NOT NULL,
      detail jsonb NOT NULL DEFAULT '{}'::jsonb
    )
    """,
    "CREATE INDEX IF NOT EXISTS audit_tenant_time ON audit_events (tenant_id, created_at DESC)",
]

EPISODE_COLUMNS = (
    "id, tenant_id, agent_id, session_id, status, source, source_ref, purpose, recorded_by, "
    "correlation_id, content, content_sha256, redactions, risk_flags, metadata, valid_from, "
    "valid_until, expires_at, created_at, expired_at, policy_version"
)


def _json(value: Any) -> Any:
    return json.loads(value) if isinstance(value, str) else (value or {})


def to_episode(row: Any) -> EpisodeRecord:
    data = dict(row._mapping) if hasattr(row, "_mapping") else dict(row)
    return EpisodeRecord(
        id=str(data["id"]),
        tenant_id=data["tenant_id"],
        agent_id=data["agent_id"],
        session_id=data["session_id"],
        status=data["status"],
        content=data["content"],
        content_sha256=data["content_sha256"],
        redactions=data["redactions"],
        risk_flags=list(data["risk_flags"] or []),
        valid_from=data["valid_from"],
        valid_until=data["valid_until"],
        expires_at=data["expires_at"],
        created_at=data["created_at"],
        expired_at=data["expired_at"],
        provenance=Provenance(
            source=data["source"],
            source_ref=data["source_ref"],
            recorded_by=data["recorded_by"],
            purpose=data["purpose"],
            correlation_id=data["correlation_id"],
        ),
        metadata=_json(data["metadata"]),
        policy_version=data["policy_version"],
    )


def vector_literal(vector: list[float]) -> str:
    return "[" + ",".join(f"{value:.6f}" for value in vector) + "]"


class MemoryStore:
    def __init__(self, database_url: str):
        self.engine: AsyncEngine = create_async_engine(
            database_url, pool_size=5, max_overflow=5, pool_pre_ping=True
        )

    async def initialize(self) -> None:
        async with self.engine.begin() as conn:
            for statement in DDL:
                await conn.execute(text(statement))

    async def ready(self) -> None:
        async with self.engine.connect() as conn:
            await conn.execute(text("SELECT 1"))

    async def close(self) -> None:
        await self.engine.dispose()

    # --- idempotent operations -------------------------------------------------------------

    async def begin_operation(
        self,
        *,
        tenant_id: str,
        key: str,
        action: str,
        fingerprint: str,
        now: datetime,
        lease_expires_at: datetime,
    ) -> tuple[dict, bool]:
        """Create the operation row, or return the existing one. Returns (row, created)."""
        async with self.engine.begin() as conn:
            result = await conn.execute(
                text(
                    """
                    INSERT INTO memory_operations
                      (tenant_id, idempotency_key, id, action, fingerprint, status,
                       lease_expires_at, created_at)
                    VALUES (:tenant_id, :key, :id, :action, :fingerprint, 'in_progress',
                            :lease, :now)
                    ON CONFLICT (tenant_id, idempotency_key) DO NOTHING
                    RETURNING *
                    """
                ),
                {
                    "tenant_id": tenant_id,
                    "key": key,
                    "id": uuid4(),
                    "action": action,
                    "fingerprint": fingerprint,
                    "lease": lease_expires_at,
                    "now": now,
                },
            )
            row = result.mappings().first()
            if row is not None:
                return dict(row), True
            existing = await conn.execute(
                text(
                    "SELECT * FROM memory_operations WHERE tenant_id = :tenant_id "
                    "AND idempotency_key = :key"
                ),
                {"tenant_id": tenant_id, "key": key},
            )
            return dict(existing.mappings().one()), False

    async def get_operation(self, tenant_id: str, key: str) -> dict | None:
        async with self.engine.connect() as conn:
            result = await conn.execute(
                text(
                    "SELECT * FROM memory_operations WHERE tenant_id = :tenant_id "
                    "AND idempotency_key = :key"
                ),
                {"tenant_id": tenant_id, "key": key},
            )
            row = result.mappings().first()
            return dict(row) if row else None

    async def finish_operation(
        self,
        *,
        tenant_id: str,
        key: str,
        status: str,
        now: datetime,
        episode_id: UUID | None = None,
        error_code: str | None = None,
        result: dict | None = None,
    ) -> None:
        async with self.engine.begin() as conn:
            await conn.execute(
                text(
                    """
                    UPDATE memory_operations
                       SET status = :status, episode_id = :episode_id, error_code = :error_code,
                           result = CAST(:result AS jsonb), completed_at = :now
                     WHERE tenant_id = :tenant_id AND idempotency_key = :key
                    """
                ),
                {
                    "status": status,
                    "episode_id": episode_id,
                    "error_code": error_code,
                    "result": json.dumps(result) if result is not None else None,
                    "now": now,
                    "tenant_id": tenant_id,
                    "key": key,
                },
            )

    # --- episodes ----------------------------------------------------------------------------

    async def commit_episode(
        self,
        episode: dict,
        vector: list[float] | None,
        *,
        operation: tuple[str, str, str, dict] | None = None,
    ) -> None:
        """Insert one episode. With `operation`, mark the operation succeeded in the same transaction."""
        async with self.engine.begin() as conn:
            await conn.execute(
                text(
                    f"""
                    INSERT INTO episodes ({EPISODE_COLUMNS}, embedding, operation_key)
                    VALUES (:id, :tenant_id, :agent_id, :session_id, :status, :source, :source_ref,
                            :purpose, :recorded_by, :correlation_id, :content, :content_sha256,
                            :redactions, :risk_flags, CAST(:metadata AS jsonb), :valid_from,
                            :valid_until, :expires_at, :created_at, NULL, :policy_version,
                            CAST(:embedding AS vector), :operation_key)
                    """
                ),
                {
                    **episode,
                    "metadata": json.dumps(episode["metadata"]),
                    "embedding": vector_literal(vector) if vector is not None else None,
                },
            )
            if operation is not None:
                tenant_id, key, status, result = operation
                await conn.execute(
                    text(
                        """
                        UPDATE memory_operations
                           SET status = :status, episode_id = :episode_id,
                               result = CAST(:result AS jsonb), completed_at = :now
                         WHERE tenant_id = :tenant_id AND idempotency_key = :key
                        """
                    ),
                    {
                        "status": status,
                        "episode_id": episode["id"],
                        "result": json.dumps(result),
                        "now": episode["created_at"],
                        "tenant_id": tenant_id,
                        "key": key,
                    },
                )

    async def get_episode(self, tenant_id: str, episode_id: UUID) -> EpisodeRecord | None:
        async with self.engine.connect() as conn:
            result = await conn.execute(
                text(f"SELECT {EPISODE_COLUMNS} FROM episodes WHERE tenant_id = :t AND id = :id"),
                {"t": tenant_id, "id": episode_id},
            )
            row = result.first()
            return to_episode(row) if row else None

    async def timeline(
        self, tenant_id: str, agent_id: str, session_id: str | None, limit: int = 200
    ) -> list[EpisodeRecord]:
        async with self.engine.connect() as conn:
            result = await conn.execute(
                text(
                    f"""
                    SELECT {EPISODE_COLUMNS} FROM episodes
                     WHERE tenant_id = :t AND agent_id = :a
                       AND (CAST(:s AS text) IS NULL OR session_id = :s)
                     ORDER BY valid_from ASC, created_at ASC
                     LIMIT :limit
                    """
                ),
                {"t": tenant_id, "a": agent_id, "s": session_id, "limit": limit},
            )
            return [to_episode(row) for row in result]

    async def recall_candidates(
        self,
        *,
        tenant_id: str,
        agent_id: str,
        session_id: str | None,
        as_of: datetime,
        query_vector: list[float],
        limit: int = 50,
    ) -> list[tuple[EpisodeRecord, float]]:
        literal = vector_literal(query_vector)
        async with self.engine.connect() as conn:
            result = await conn.execute(
                text(
                    f"""
                    SELECT {EPISODE_COLUMNS},
                           1 - (embedding <=> CAST(:q AS vector)) AS similarity
                      FROM episodes
                     WHERE tenant_id = :t AND agent_id = :a
                       AND (CAST(:s AS text) IS NULL OR session_id = :s)
                       AND status = 'active' AND embedding IS NOT NULL
                       AND valid_from <= :asof
                       AND (valid_until IS NULL OR valid_until > :asof)
                       AND expires_at > :asof
                     ORDER BY embedding <=> CAST(:q AS vector)
                     LIMIT :limit
                    """
                ),
                {
                    "q": literal,
                    "t": tenant_id,
                    "a": agent_id,
                    "s": session_id,
                    "asof": as_of,
                    "limit": limit,
                },
            )
            return [(to_episode(row), float(row._mapping["similarity"])) for row in result]

    async def exclusion_counts(
        self, tenant_id: str, agent_id: str, session_id: str | None, as_of: datetime
    ) -> tuple[int, int]:
        async with self.engine.connect() as conn:
            result = await conn.execute(
                text(
                    """
                    SELECT count(*) FILTER (WHERE valid_from > :asof) AS not_yet,
                           count(*) FILTER (WHERE status = 'expired' OR expires_at <= :asof) AS expired
                      FROM episodes
                     WHERE tenant_id = :t AND agent_id = :a
                       AND (CAST(:s AS text) IS NULL OR session_id = :s)
                    """
                ),
                {"t": tenant_id, "a": agent_id, "s": session_id, "asof": as_of},
            )
            row = result.one()
            return int(row[0] or 0), int(row[1] or 0)

    async def count_expirable(self, tenant_id: str, as_of: datetime, agent_id: str | None) -> int:
        async with self.engine.connect() as conn:
            result = await conn.execute(
                text(
                    """
                    SELECT count(*) FROM episodes
                     WHERE tenant_id = :t AND status = 'active' AND expires_at <= :asof
                       AND (CAST(:a AS text) IS NULL OR agent_id = :a)
                    """
                ),
                {"t": tenant_id, "asof": as_of, "a": agent_id},
            )
            return int(result.scalar_one())

    async def expire_batch(
        self, tenant_id: str, as_of: datetime, agent_id: str | None, limit: int, now: datetime
    ) -> list[str]:
        """Purge content and vectors of expired episodes; keep the provenance tombstone."""
        async with self.engine.begin() as conn:
            result = await conn.execute(
                text(
                    """
                    WITH target AS (
                      SELECT id FROM episodes
                       WHERE tenant_id = :t AND status = 'active' AND expires_at <= :asof
                         AND (CAST(:a AS text) IS NULL OR agent_id = :a)
                       ORDER BY expires_at ASC
                       LIMIT :limit
                       FOR UPDATE SKIP LOCKED
                    )
                    UPDATE episodes AS e
                       SET status = 'expired', content = NULL, embedding = NULL,
                           metadata = '{}'::jsonb, expired_at = :now
                      FROM target
                     WHERE e.id = target.id
                    RETURNING e.id
                    """
                ),
                {"t": tenant_id, "asof": as_of, "a": agent_id, "limit": limit, "now": now},
            )
            return sorted(str(row[0]) for row in result)

    async def episode_exists(self, tenant_id: str, episode_id: UUID) -> bool:
        async with self.engine.connect() as conn:
            result = await conn.execute(
                text("SELECT 1 FROM episodes WHERE tenant_id = :t AND id = :id"),
                {"t": tenant_id, "id": episode_id},
            )
            return result.first() is not None

    # --- audit -------------------------------------------------------------------------------

    async def insert_audit(self, event: dict) -> None:
        async with self.engine.begin() as conn:
            await conn.execute(
                text(
                    """
                    INSERT INTO audit_events (id, tenant_id, actor, role, action, resource_id,
                      outcome, error_code, policy_version, correlation_id, created_at, detail)
                    VALUES (:id, :tenant_id, :actor, :role, :action, :resource_id, :outcome,
                      :error_code, :policy_version, :correlation_id, :created_at,
                      CAST(:detail AS jsonb))
                    """
                ),
                {**event, "detail": json.dumps(event["detail"])},
            )

    async def list_audit(self, tenant_id: str, limit: int = 100) -> list[dict]:
        async with self.engine.connect() as conn:
            result = await conn.execute(
                text(
                    """
                    SELECT id, tenant_id, actor, role, action, resource_id, outcome, error_code,
                           policy_version, correlation_id, created_at, detail
                      FROM audit_events WHERE tenant_id = :t
                     ORDER BY created_at DESC LIMIT :limit
                    """
                ),
                {"t": tenant_id, "limit": limit},
            )
            rows = []
            for row in result.mappings():
                data = dict(row)
                data["id"] = str(data["id"])
                data["detail"] = _json(data["detail"])
                rows.append(data)
            return rows
