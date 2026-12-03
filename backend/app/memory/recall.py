"""Operation 2 of 3: recall episodes for an agent (and optionally one session).

Only episodes that are active, valid at `as_of` (valid_from <= as_of < valid_until) and inside their
retention window are candidates. Ranking blends cosine similarity (0.8) with a one-week half-life
recency term (0.2). Recall is read-only: it never changes an episode, and each hit carries its
provenance and an untrusted flag so the consumer treats it as data.
"""

import time
from datetime import UTC, datetime

from ..config import Settings
from ..contracts import Principal, RecallHit, RecallRequest, RecallResult
from ..providers.base import Embedder
from ..store import MemoryStore
from ..telemetry import latency, operations, recall_hits, tracer
from . import audit
from .embedding import embed_with_policy

SIMILARITY_WEIGHT = 0.8
RECENCY_WEIGHT = 0.2
RECENCY_HALF_LIFE_HOURS = 168.0


async def recall_episodes(
    *,
    store: MemoryStore,
    embedder: Embedder,
    settings: Settings,
    principal: Principal,
    body: RecallRequest,
    request_id: str,
) -> RecallResult:
    started = time.monotonic()
    now = datetime.now(UTC)
    as_of = body.as_of or now
    deadline = started + (body.deadline_ms or settings.default_deadline_ms) / 1000
    correlation = body.correlation_id or request_id

    with tracer.start_as_current_span("memory.recall") as span:
        span.set_attribute("memory.agent_id", body.agent_id)
        with tracer.start_as_current_span("memory.embed"):
            vector, _attempts = await embed_with_policy(
                embedder, settings, body.query, scenario=body.scenario, deadline=deadline
            )
        with tracer.start_as_current_span("memory.persist"):
            candidates = await store.recall_candidates(
                tenant_id=principal.tenant_id,
                agent_id=body.agent_id,
                session_id=body.session_id,
                as_of=as_of,
                query_vector=vector,
            )
            not_yet, expired = await store.exclusion_counts(
                principal.tenant_id, body.agent_id, body.session_id, as_of
            )

    scored: list[tuple[float, float, float, object]] = []
    for episode, similarity in candidates:
        age_hours = max((as_of - episode.valid_from).total_seconds() / 3600, 0.0)
        recency = 0.5 ** (age_hours / RECENCY_HALF_LIFE_HOURS)
        score = SIMILARITY_WEIGHT * max(similarity, 0.0) + RECENCY_WEIGHT * recency
        if score >= body.min_score:
            scored.append(
                (round(score, 4), round(max(similarity, 0.0), 4), round(recency, 4), episode)
            )
    scored.sort(key=lambda item: item[0], reverse=True)
    hits = [
        RecallHit(rank=index, score=score, similarity=sim, recency=rec, episode=episode)
        for index, (score, sim, rec, episode) in enumerate(scored[: body.top_k], start=1)
    ]

    elapsed = time.monotonic() - started
    await audit.record(
        store,
        principal=principal,
        action="recall",
        outcome="succeeded",
        resource_id=body.agent_id,
        correlation_id=correlation,
        policy_version=settings.policy_version,
        now=now,
        detail={"hits": len(hits), "considered": len(candidates), "top_k": body.top_k},
    )
    operations.labels(action="recall", outcome="succeeded").inc()
    recall_hits.observe(len(hits))
    latency.labels(action="recall").observe(elapsed)
    return RecallResult(
        status="ok" if hits else "empty",
        as_of=as_of,
        hits=hits,
        evidence_refs=[hit.episode.id for hit in hits],
        considered=len(candidates),
        excluded_not_yet_valid=not_yet,
        excluded_expired=expired,
        policy_version=settings.policy_version,
        latency_ms=round(elapsed * 1000, 2),
    )
