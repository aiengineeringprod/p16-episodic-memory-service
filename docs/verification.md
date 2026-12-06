# Verification report

## Current fixture container release (2026-12-06)

[Source-matched report](../../../quality/ci-checks/p16-browser-release/results.json):
**113 backend / 12 frontend / 3 browser tests passed, zero skipped**.
Compose configuration, runtime/test image builds, readiness, OpenAPI/Swagger,
browser scenarios and cleanup passed. Twelve fresh README-linked screenshots
are persisted in `docs/screenshots/`.

Browser checks exercise writing/recalling an episode, the complete ordered
navigation and seven-answer quiz grading. The existing screenshot harness runs
as a required suite hook, validates seed API responses, demonstrates an embedding
failure and recovery, and requires mobile horizontal overflow to be at most 1px.
Its errors fail the browser gate; it is not counted as an additional test.
`P16_API_KEY` is the canonical process credential; `P16_E2E_KEY` remains an alias.

Repeat from this project:

```bash
python3 .github/scripts/compose_ci.py --project-id p16 --browser
```

This was an isolated working-tree fixture run, not hosted Actions, a clean-checkout
release, live Azure verification or independent acceptance. Existing databases
were untouched; the temporary stack and volumes were removed.

## Historical native verification

Verification date: 2026-12-03, local macOS workstation. Runs were native, not containerised.

## Environment and deviations

- **Docker Compose was not run.** `docker info` reported that the daemon was unreachable
  (`Cannot connect to the Docker daemon`). Docker was not restarted. The Compose file was checked
  for YAML validity only.
- **Database:** native PostgreSQL 18 with pgvector 0.8.7, TCP 127.0.0.1:55440, dedicated clusters
  for tests (`p16_test`) and the live run (`p16`). Compose uses `pgvector/pgvector:pg16`.
  This is a version difference from the Compose image.
- **Python:** 3.14 in a scratch virtual environment. `requires-python` is 3.11+ and the Dockerfile
  uses 3.11. The 3.11 image was not exercised.
- **Node:** v26 locally. The Dockerfiles use Node 22. `npm ci` used the committed lockfile.
- **Vitest and Vite:** the workspace path contains a colon, so frontend tests and the production
  build ran from a colon-free mirror copy under the session scratchpad (same sources, `node_modules`
  linked). The workspace itself was type-checked with `tsc --noEmit`.
- **Shared scratchpad:** other agents shared the scratchpad. The first Postgres cluster there was
  taken over by another process, so P16 used its own cluster directory. No other project's
  processes were stopped by this work.
- **Live Azure was not verified.** No key or endpoint was available, and fixture embeddings were used.

## Results

| Check | Command (abridged) | Result |
|---|---|---|
| Backend unit | `pytest tests/unit` | 40 passed |
| Backend integration (real PostgreSQL + pgvector) | `pytest tests/integration` | 60 passed |
| Backend adversarial | `pytest tests/adversarial` | 13 passed |
| Backend total | `pytest tests` | **113 passed, 0 failed** |
| Backend lint | `ruff check app tests`, `ruff format --check` | clean |
| Frontend type check | `tsc --noEmit` | pass, 0 errors |
| Frontend unit (Vitest) | `vitest run` (mirror) | **12 passed in 2 files** (9 format and logic, 3 quiz) |
| Frontend build | `tsc && vite build` (mirror) | pass |
| Browser end to end (Playwright) | 3 tests against the live stack on 127.0.0.1:5216 | **3 passed, 0 failed** |
| Screenshots | `node scripts/screenshots.mjs` | **12 captured** in `docs/screenshots/` |
| Horizontal overflow at 390 px | measured in the screenshot run | 0 px |
| Latency benchmark | `eval/benchmark.py` | see below |
| OpenAPI export | `GET /openapi.json` from the running API | `api/openapi.json` |

The live API ran on 127.0.0.1:8216 with `EMBEDDING_PROVIDER=fixture` and the UI on 127.0.0.1:5216
(Vite preview, `/api` proxied to 8216).

### Declared workload and latency (eval/results.json)

300 writes and 300 recalls, 8 concurrent clients, fixture embedder, one tenant, one operator key,
native PostgreSQL on the same workstation. Client-observed wall time, nearest-rank percentiles.

| Operation | p50 ms | p95 ms | p99 ms | Throughput per s | Failures |
|---|---|---|---|---|---|
| Write | 20.79 | 48.56 | 73.42 | 309.4 | 0 |
| Recall | 26.32 | 46.82 | 54.14 | 273.5 | 0 |

These numbers are a local reference, not a capacity claim. No Azure latency is included.

## Acceptance criteria (PRD section 12)

| # | Criterion | Evidence (test or artefact) | Status |
|---|---|---|---|
| 1 | Setup and execution from a clean checkout using documented commands | README native path followed for API, UI and tests. Compose not run. | **Partial**: native only |
| 2 | API contracts and configuration are versioned | `CONTRACT_VERSION`, `POLICY_VERSION = memory-policy.v1`, `GET /api/v1/policy`; `test_policy_lists_role_grants_and_versions`; `test_openapi_documents_every_operation_with_summaries_and_tags`; `api/openapi.json` | Pass |
| 3 | At least 10 positive, negative and boundary tests | 113 backend tests. Boundaries: `test_content_length_boundary_is_inclusive`, `test_retention_upper_boundary`, `test_top_k_boundary_limits_hits`, `test_min_score_boundary_filters_weak_matches`, `test_limit_boundary_expires_in_batches`, `test_valid_until_must_follow_valid_from`, `test_metadata_is_bounded`; negatives such as `test_missing_idempotency_key_is_rejected_before_any_write` | Pass |
| 4 | Authorisation and tenant isolation tests pass | `test_reader_role_cannot_write_and_the_denial_is_audited`, `test_writer_and_reader_cannot_expire`, `test_body_identity_must_match_the_credential`, `test_other_tenant_cannot_recall_or_fetch_episodes`, `test_expiry_never_touches_another_tenant`, `test_same_key_in_another_tenant_is_a_separate_episode`, `test_cross_tenant_reads_writes_recalls_and_timelines_are_isolated`, `test_cross_tenant_expiry_cannot_purge_victim_content`, `test_idempotency_key_cannot_replay_another_tenants_result` | Pass |
| 5 | Timeout, retry and unknown-outcome behaviour demonstrated | `test_timeout_then_success_is_retried_and_counted`, `test_persistent_unavailability_fails_closed_and_stores_nothing`, `test_slow_embedder_hits_the_deadline_and_stores_nothing`, `test_lost_acknowledgement_is_reported_as_unknown_not_success`, `test_replay_after_lease_reconciles_to_the_committed_episode_without_duplicates`, `test_expired_lease_without_a_committed_row_is_marked_not_committed`; policy unit tests in `tests/unit/test_embedding_policy.py` | Pass |
| 6 | Traces and operational metrics are queryable | `test_metrics_are_operator_only_and_queryable` (`/metrics` counters and histogram); `test_write_and_recall_emit_correlated_spans` (in-process spans `memory.write`, `memory.embed`, `memory.persist`, `memory.recall`). Jaeger in Compose not run. | **Partial**: Jaeger not verified |
| 7 | README includes architecture, local run, test, security and troubleshooting | README sections: Run, Architecture, Local run, Tests, Security, Troubleshooting | Pass |
| 8 | Known limitations and deferred production controls are documented | README "Known limitations", `docs/architecture.md` residual risks | Pass |

## PRD functional requirements (section 5)

| FR | Requirement | Evidence |
|---|---|---|
| 1 | Validated request with tenant, caller, purpose, correlation | `Envelope` in `contracts.py`; `test_unknown_fields_are_rejected`, `test_identifiers_are_pattern_checked` |
| 2 | Explicit, versioned contracts | Pydantic models, `/api/v1` paths, OpenAPI export |
| 3 | Validate model or external proposals | `sanitize.py` and contract validators; `test_injected_instructions_are_stored_as_flagged_data`, `test_secrets_are_redacted_before_storage_and_never_reach_audit` |
| 4 | Deadlines, budgets, retry limits, cancellation | `embedding.py`; `tests/unit/test_embedding_policy.py` (6 tests); `test_slow_embedder_hits_the_deadline_and_stores_nothing`; `test_concurrency_limit_rejects_without_queueing` |
| 5 | Persist state for idempotency, recovery and audit | `memory_operations`, `audit_events`; `test_replayed_key_returns_the_same_episode_with_200`, `test_expiry_replay_returns_the_stored_result` |
| 6 | Structured results with status, evidence references and error codes | `WriteResult`, `RecallResult.evidence_refs`, `ERROR_TAXONOMY`; `GET /api/v1/taxonomy` |
| 7 | Health, readiness and metrics | `test_health_and_readiness_report_the_database`; `test_metrics_are_operator_only_and_queryable` |
| 8 | Deterministic fixtures and replayable scenarios | Fault injection `embedding_timeout_then_ok`, `embedding_unavailable`, `crash_after_commit`; `tests/unit/test_embedder.py` |

## Not verified

- **Docker Compose:** not built, not started, `docker compose config` not run (daemon unreachable).
- **Container images:** backend and frontend Dockerfiles were not built. The nginx proxy to `api:8000` was not exercised.
- **Live Azure OpenAI:** not called. Embeddings were fixture only. The Azure adapter path is unexercised.
- **Azure deployment:** `deploy/azure/main.bicep` was not compiled (`az` and Bicep unavailable) and not deployed.
- **Managed identity:** not implemented. The Bicep role assignment is unused.
- **Jaeger and OTLP export:** no OTLP endpoint was configured in the native run, so spans were checked in-process only.
- **Python 3.11 and Node 22:** the project runs on 3.14 and Node 26 locally. The Dockerfile versions were not tested.
- **Swagger UI at `/docs`:** served by FastAPI, not opened in a browser by this verification.
- **Load beyond the declared workload:** 300 writes and 300 recalls at concurrency 8 only. No soak test, no failure injection under load, no cloud latency.
- **Adversarial coverage:** pattern-based redaction and heuristic instruction flags were tested on the listed cases only. No red-team evaluation.
- **Retention scheduling:** expiry is operator-invoked. No scheduler was tested.
