# P16 | Episodic Memory Service

Store task episodes with provenance, temporal validity and retention. Recall only what is still
valid for an agent and session, and expire content when its retention window closes. Every write,
recall and expiry leaves an audit event that never contains the episode text.

## Run with Docker Compose (primary path)

```sh
cp .env.example .env
# Replace each placeholder in .env with a random value, for example: openssl rand -hex 32
# AUTH_KEYS must map the same key as P16_API_KEY to one principal (see .env.example).
docker compose up --build -d
curl -s http://127.0.0.1:5216/health/ready
```

- UI: <http://127.0.0.1:5216> (paste the key from `.env` on the connection screen)
- API documentation: <http://127.0.0.1:5216/docs> (Swagger) and <http://127.0.0.1:5216/openapi.json>
- Traces (Jaeger): <http://127.0.0.1:16716>
- Tests in containers: `docker compose --profile test run --rm tests` and `docker compose --profile test run --rm ui-tests`

> **Status of this checkout:** Docker Compose was **not run** in the verification environment,
> because the Docker engine did not respond. The Compose file was parsed as YAML only. The native
> run below is what was verified. See [docs/verification.md](docs/verification.md).

## Screenshots

| Knowledge Base | Code Explained | API Explorer |
|---|---|---|
| ![About this project](docs/screenshots/knowledge-base.png) | ![Code explained](docs/screenshots/code-explained.png) | ![API explorer](docs/screenshots/api-explorer.png) |

| Episode timeline with recall | Memory Lab and receipt | Failure receipt (embedder unavailable) |
|---|---|---|
| ![Timeline](docs/screenshots/timeline-recall.png) | ![Memory lab](docs/screenshots/memory-lab.png) | ![Failure](docs/screenshots/memory-lab-failure-receipt.png) |

| Audit trail | Check My Understanding | Phone width timeline |
|---|---|---|
| ![Audit](docs/screenshots/audit-trail.png) | ![Quiz](docs/screenshots/understanding.png) | ![Mobile](docs/screenshots/mobile-timeline.png) |

More: [Term glossary](docs/screenshots/glossary.png), [tools and frameworks](docs/screenshots/tools-frameworks.png), [sign-in](docs/screenshots/login.png).

## What it does

| Operation | Endpoint | Role | Behaviour |
|---|---|---|---|
| Write | `POST /api/v1/episodes` | writer, operator | Redacts secrets and emails, embeds under a deadline with bounded retries, commits the episode and its operation in one transaction. `Idempotency-Key` required. 201 stored, 200 replayed. |
| Recall | `POST /api/v1/recall` | reader and above | Candidates are active, valid at `as_of` and inside retention. Ranked by 0.8 similarity plus 0.2 recency. Returns untrusted hits with provenance and evidence references. |
| Expire | `POST /api/v1/retention/expire` | operator | Purges content, vector and metadata of expired episodes; keeps a provenance tombstone. Dry run available. `Idempotency-Key` required. |
| Timeline | `GET /api/v1/timeline` | reader and above | Episodes for one agent (optionally one session), oldest first, with active and expired counts. |
| Audit | `GET /api/v1/audit` | operator | Structured events for writes, recalls, expiry and denials. |

Every endpoint needs `X-API-Key`. The key maps to a tenant, caller and role through `AUTH_KEYS`.
Bodies must name the same tenant and caller as the credential, or the request is refused with 403.

## Architecture

```text
UI (nginx :8080 -> host 127.0.0.1:5216)  ->  API (FastAPI, :8000 inside Compose)
                                             |- gate: key -> role -> identity (deny by default)
                                             |- memory/write.py   one file per operation
                                             |- memory/recall.py
                                             |- memory/expire.py
                                             |- memory/embedding.py  deadline + bounded retries
                                             |- memory/sanitize.py   redaction + risk flags
                                             |- providers/           fixture | azure_openai
                                             '- store.py -> PostgreSQL 16 + pgvector (episodes,
                                                             memory_operations, audit_events)
```

Details, the threat model (STRIDE) and the failure model are in [docs/architecture.md](docs/architecture.md).
Decisions are in [docs/ADR](docs/ADR).

## Local run without Docker (what was verified)

Requirements: Python 3.11+, Node 22, PostgreSQL with the pgvector extension.

```sh
# Database (any PostgreSQL with pgvector; the test database name must start with p16_test)
psql -c "CREATE DATABASE p16_test" -c "CREATE DATABASE p16"

# API
cd backend
python3 -m venv .venv && . .venv/bin/activate
pip install -e '.[test]'
set -a; . ../.env; set +a
export DATABASE_URL=postgresql+asyncpg://USER:PASSWORD@127.0.0.1:5432/p16
uvicorn app.main:app --host 127.0.0.1 --port 8216

# UI (second terminal)
cd frontend && npm ci
P16_API_URL=http://127.0.0.1:8216 node node_modules/vite/bin/vite.js --host 127.0.0.1 --port 5216
```

## Tests

```sh
# Backend: unit, integration (real PostgreSQL) and adversarial
cd backend
TEST_DATABASE_URL=postgresql+asyncpg://USER:PASSWORD@127.0.0.1:5432/p16_test python -m pytest -q

# Frontend
cd frontend
node node_modules/typescript/bin/tsc --noEmit
node node_modules/vitest/vitest.mjs run
node node_modules/vite/bin/vite.js build

# Browser checks against a running stack (uses the operator key from .env, never stored)
P16_BASE_URL=http://127.0.0.1:5216 P16_E2E_KEY=... node node_modules/@playwright/test/cli.js test
P16_BASE_URL=http://127.0.0.1:5216 P16_E2E_KEY=... node scripts/screenshots.mjs

# Latency benchmark (declared workload, writes eval/results.json)
P16_API_URL=http://127.0.0.1:8216 P16_API_KEY=... python eval/benchmark.py
```

Counts and results are in [docs/verification.md](docs/verification.md). The OpenAPI document in
[api/openapi.json](api/openapi.json) was exported from the running API.

## Security

- **Authentication and authorisation:** `X-API-Key` compared in constant time; roles are
  `reader`, `writer` and `operator`. Denials return 403 `ROLE_REQUIRED` or `IDENTITY_MISMATCH`
  and are audited without content.
- **Tenant isolation:** every SQL statement filters by the tenant from the credential. A foreign
  episode id returns 404, the same as a missing one. Idempotency keys are scoped per tenant.
- **Untrusted content:** episode text is data. Instruction-like text is flagged (`risk_flags`),
  recall marks every hit `untrusted`, and no text is executed.
- **Data minimisation:** bearer tokens, key-shaped strings, password assignments and email
  addresses are replaced before storage and counted. Expiry removes content and metadata.
- **Logs and errors:** validation errors name fields only. Audit detail holds identifiers and
  counts. Provider exception text is never copied.
- **Secrets:** `.env` is local and git-ignored. Only `.env.example` with placeholders is committed.

## Troubleshooting

- **`AUTH_KEYS must be a non-empty object`** or a key-length error at startup: each key in
  `AUTH_KEYS` must be random and at least 32 characters, and must not start with `replace-`.
- **`JSONDecodeError` when sourcing `.env` in a shell:** quote the `AUTH_KEYS` value with single
  quotes, as in `.env.example`.
- **`IDEMPOTENCY_CONFLICT` (409):** the same key was used with a different payload. Use a new key.
- **`OPERATION_IN_PROGRESS` (409):** an earlier attempt with that key is still in flight. Wait for
  the lease (`OPERATION_LEASE_SECONDS`, default 30) and replay the identical payload.
- **`UNKNOWN_REMOTE_OUTCOME` (504):** the write may have committed. Replay the same key with the
  same payload after the lease; the service reconciles from the database.
- **`NOT_COMMITTED` (409) on replay:** the earlier attempt did not commit. Retry with a new key.
- **`EMBEDDER_UNAVAILABLE` / `DEPENDENCY_TIMEOUT`:** nothing was stored. Retry with a new key
  after the cause clears.
- **Vitest or Vite errors when the path contains a colon:** run the frontend tooling from a copy
  of the folder whose path has no colon.
- **Empty timeline after a recall:** recall highlights live in the browser session only. Reload
  the timeline to see stored episodes; check `valid_from` and `as_of` if an episode is missing.

## Known limitations and deferred controls

- No LLM is used. The default embedder is a deterministic feature hash for offline tests; it is
  not a language model and ranks by shared words.
- Azure embeddings are wired behind the same interface but were **not verified live**. Managed
  identity token acquisition is not implemented; the Azure path uses an API key.
- Docker Compose was **not run** in the verification environment (Docker engine unresponsive).
- Single-node PostgreSQL, one API replica, in-process concurrency limit. No queue or outbox.
- The HNSW index filters by tenant after approximate search. With many tenants, a recall can
  return fewer than `top_k` hits. Per-tenant partitioning is deferred.
- Retention is enforced by an operator-invoked sweep, not by a scheduler.
- Episode text is not encrypted at rest beyond the database's own controls.
- MCP and A2A interfaces are not part of this slice.
- No production certification is claimed. The benchmark is a local, single-workstation measurement.

<!-- COMPOSE_CI:START -->
## Portable Compose CI

The [Compose CI workflow](.github/workflows/compose-ci.yml) runs on pull requests,
pushes to `main`/`master`, and manual dispatch. It builds images, executes backend
and frontend tests, starts a fresh fixture stack, and checks readiness, OpenAPI
and Swagger through the UI proxy.
Browser scenarios are not part of this project's baseline CI gate.

Run the same checks from this project directory:

```bash
python3 .github/scripts/compose_ci.py --project-id p16
```

CI generates temporary credentials from `.env.example`; it does not read or
overwrite your `.env`. It removes only its own temporary Compose stack and volumes.
Safe summaries, redacted logs and available browser screenshots are written to
`ci-artifacts/` (git-ignored). No Azure credentials or paid model calls are required.

Workflow presence/configuration validation is not a hosted CI success claim,
live Azure verification or production certification.
<!-- COMPOSE_CI:END -->
