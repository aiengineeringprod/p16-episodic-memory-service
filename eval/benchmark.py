"""Latency and throughput benchmark against a running API. Writes eval/results.json.

Declared workload (defaults): 300 writes and 300 recalls, 8 concurrent clients, fixture embedder,
one operator key, one tenant. Each request uses a fresh Idempotency-Key, so every write is a real
commit. Percentiles are nearest-rank over client-observed wall time, including HTTP overhead.

Usage: P16_API_URL=http://127.0.0.1:8216 P16_API_KEY=... python eval/benchmark.py
"""

import asyncio
import json
import math
import os
import statistics
import time
import uuid
from datetime import UTC, datetime
from pathlib import Path

import httpx

BASE = os.getenv("P16_API_URL", "http://127.0.0.1:8216")
KEY = os.environ["P16_API_KEY"]
WRITES = int(os.getenv("BENCH_WRITES", "300"))
RECALLS = int(os.getenv("BENCH_RECALLS", "300"))
CONCURRENCY = int(os.getenv("BENCH_CONCURRENCY", "8"))
AGENT = "bench-agent"
SESSION = f"bench-{uuid.uuid4().hex[:8]}"
HEADERS = {"X-API-Key": KEY}
IDENTITY = {"tenant_id": "learning-lab", "caller_id": "local-engineer", "purpose": "benchmark"}
TOPICS = [
    "customer asked to reset MFA via the portal",
    "refund approved for a duplicate invoice",
    "shipment delayed by customs inspection",
    "password rotation reminder sent to the team",
    "escalated the outage to the on-call engineer",
]


def nearest_rank(values: list[float], pct: float) -> float:
    ordered = sorted(values)
    index = max(0, math.ceil(pct / 100 * len(ordered)) - 1)
    return ordered[index]


def summary(samples: list[float], failures: int) -> dict:
    return {
        "count": len(samples),
        "failures": failures,
        "p50_ms": round(nearest_rank(samples, 50), 2),
        "p95_ms": round(nearest_rank(samples, 95), 2),
        "p99_ms": round(nearest_rank(samples, 99), 2),
        "mean_ms": round(statistics.fmean(samples), 2),
    }


async def run_load(client, total, make_request):
    queue: asyncio.Queue = asyncio.Queue()
    for index in range(total):
        queue.put_nowait(index)
    samples: list[float] = []
    failures = 0

    async def worker():
        nonlocal failures
        while not queue.empty():
            index = queue.get_nowait()
            started = time.perf_counter()
            try:
                response = await make_request(client, index)
                ok = response.status_code in (200, 201)
            except httpx.HTTPError:
                ok = False
            elapsed = (time.perf_counter() - started) * 1000
            if ok:
                samples.append(elapsed)
            else:
                failures += 1

    started = time.perf_counter()
    await asyncio.gather(*(worker() for _ in range(CONCURRENCY)))
    wall = time.perf_counter() - started
    return samples, failures, wall


async def main() -> None:
    async with httpx.AsyncClient(base_url=BASE, headers=HEADERS, timeout=30) as client:
        async def write(client, index):
            body = {
                **IDENTITY, "agent_id": AGENT, "session_id": SESSION, "retention_days": 30,
                "content": f"{TOPICS[index % len(TOPICS)]} (case {index})",
                "source": "agent", "metadata": {"run": index % 7},
            }
            return await client.post("/api/v1/episodes", json=body,
                                     headers={"Idempotency-Key": f"bench-{SESSION}-w-{index}"})

        async def recall(client, index):
            body = {**IDENTITY, "agent_id": AGENT, "session_id": SESSION,
                    "query": TOPICS[index % len(TOPICS)], "top_k": 5}
            return await client.post("/api/v1/recall", json=body)

        write_samples, write_failures, write_wall = await run_load(client, WRITES, write)
        recall_samples, recall_failures, recall_wall = await run_load(client, RECALLS, recall)

    result = {
        "run_at": datetime.now(UTC).isoformat(timespec="seconds"),
        "workload": {
            "writes": WRITES, "recalls": RECALLS, "concurrency": CONCURRENCY,
            "embedder": "fixture (offline, deterministic)", "api": BASE,
            "database": "PostgreSQL 18 + pgvector 0.8.7, native, single node",
            "machine": "local macOS workstation, shared with other workloads",
        },
        "write": {**summary(write_samples, write_failures),
                  "throughput_per_s": round(len(write_samples) / write_wall, 1)},
        "recall": {**summary(recall_samples, recall_failures),
                   "throughput_per_s": round(len(recall_samples) / recall_wall, 1)},
        "note": "Client-observed latency with a shared workstation. Not a production capacity claim.",
    }
    out = Path(__file__).with_name("results.json")
    out.write_text(json.dumps(result, indent=2) + "\n")
    print(json.dumps(result, indent=2))


if __name__ == "__main__":
    asyncio.run(main())
