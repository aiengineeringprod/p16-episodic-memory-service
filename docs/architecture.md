# Architecture, failure model and threat model

## Components

```mermaid
flowchart LR
  UI[React UI] -->|/api via nginx| API[FastAPI API]
  API --> GATE{Key -> role -> identity}
  GATE -->|denied| AUD[(audit_events)]
  GATE --> W[write.py]
  GATE --> R[recall.py]
  GATE --> E[expire.py]
  W --> EMB[embedding.py: deadline + retries]
  R --> EMB
  EMB --> PROV[providers: fixture | azure_openai]
  W --> SAN[sanitize.py]
  W --> DB[(episodes + memory_operations)]
  R --> DB
  E --> DB
  W --> AUD
  R --> AUD
  E --> AUD
  API --> OTEL[OpenTelemetry spans] --> JAEGER[Jaeger]
  API --> PROM[/metrics operator only/]
```

- **Ingress and identity.** `X-API-Key` maps to a principal. Roles are deny-by-default: `reader`
  (read, recall), `writer` (+ write), `operator` (+ expire, audit, metrics). A body that names
  another tenant or caller is refused with 403 `IDENTITY_MISMATCH` before any work.
- **One file per memory operation.** `memory/write.py`, `memory/recall.py`, `memory/expire.py`.
  Shared mechanics live in `memory/embedding.py` (deadline and retries), `memory/sanitize.py`
  (redaction and flags) and `memory/audit.py` (events without content).
- **Store.** Explicit SQL in `store.py`. Tables: `episodes` (with `vector(384)` and a partial HNSW
  index over active rows), `memory_operations` (idempotency, keyed by tenant and key), `audit_events`.

## Write path

1. Sanitise: redact secrets and emails, count them, flag instruction-like text.
2. Claim the idempotency key (`INSERT ... ON CONFLICT DO NOTHING`). Compare the payload fingerprint.
3. Embed under the request deadline. Timeouts and unavailability are retried with capped
   exponential backoff, and a retry that cannot finish before the deadline is not started.
   Rejections are never retried.
4. Commit the episode and mark the operation `succeeded` in one transaction.
5. Audit the outcome.

The episode id is `uuid5(tenant, key)`. This is what makes reconciliation possible: the database
can say whether an attempt committed without trusting any client.

## Failure model

| Situation | Outcome | Code | Replay behaviour |
|---|---|---|---|
| Embedder answers late | Retried inside deadline; else nothing stored | `DEPENDENCY_TIMEOUT` 504 | Stored failure is returned |
| Embedder unavailable after retries | Nothing stored; operation `failed` | `EMBEDDER_UNAVAILABLE` 503 | Stored failure, no new attempt |
| Embedder rejects the request | Nothing stored; no retry | `EMBEDDER_REJECTED` 503 | Stored failure |
| Commit happened, acknowledgement lost | Operation stays `in_progress` under a lease | `UNKNOWN_REMOTE_OUTCOME` 504 | Within lease: `OPERATION_IN_PROGRESS` 409. After lease: reconciled to `succeeded` if the episode row exists, else `failed` with `NOT_COMMITTED` |
| Same key, different payload | Refused | `IDEMPOTENCY_CONFLICT` 409 | Unchanged |
| Too many concurrent operations | Refused immediately, never queued | `CAPACITY_EXHAUSTED` 429 | Retry later |
| Database unreachable | Readiness fails | `DATABASE_UNAVAILABLE` 503 | n/a |

Deadlines bound the embedding wait. The database calls themselves are not cancelled mid-flight;
that is a documented limitation.

## Recall and retention

- Candidates: tenant, agent (optional session), `status = active`, `valid_from <= as_of`,
  `valid_until` null or after `as_of`, `expires_at > as_of`, vector present.
- Score: `0.8 * cosine_similarity + 0.2 * 0.5^(age_hours / 168)`, age measured from `valid_from`
  to `as_of`. `min_score` filters after scoring, `top_k` (1 to 10) truncates.
- Counts of not-yet-valid and expired episodes are returned so that an empty answer is explainable.
- Expiry sets `status = expired`, nulls `content`, `embedding` and `metadata`, and stamps
  `expired_at`. The tombstone keeps `content_sha256`, provenance and timestamps.

## Threat model (STRIDE)

| Threat | Example | Control | Test |
|---|---|---|---|
| Spoofing | Caller claims another tenant in the body | Identity must match credential; key compared in constant time | `test_body_identity_must_match_the_credential`, `test_identity_spoofing_in_the_body_is_refused_and_audited` |
| Tampering | Replaying a key with a changed payload to alter a stored result | Payload fingerprint compared on replay | `test_key_reused_with_different_payload_is_a_conflict` |
| Repudiation | An operator denies running a purge | Audit event per operation with actor, role, policy version, counts | `test_audit_is_operator_only_and_carries_no_episode_content`, `test_denied_attempts_are_audited` |
| Information disclosure | Foreign episode id read; secrets stored; text echoed in errors | 404 for foreign ids; redaction before storage; field-only validation errors; audit without content | `test_other_tenant_cannot_recall_or_fetch_episodes`, `test_secrets_are_redacted_before_storage_and_never_reach_audit`, `test_validation_errors_name_fields_but_never_echo_content` |
| Denial of service | Flood of concurrent writes; oversized content | Concurrency admission (429); content and metadata bounds; deadlines | `test_concurrency_limit_rejects_without_queueing`, `test_content_length_boundary_is_inclusive` |
| Elevation of privilege | Reader or writer runs expiry; body injects role | Role check before work, deny by default; extra fields refused | `test_writer_and_reader_cannot_expire`, `test_privilege_escalation_by_body_fields_is_not_possible` |
| Prompt injection via stored memory | Episode says "ignore previous instructions" | Stored as data, flagged, recall marks `untrusted`, nothing executed | `test_injected_instructions_are_stored_as_flagged_data` |
| Cross-tenant purge | Other tenant expires victim's content | Expiry scoped by tenant in SQL | `test_cross_tenant_expiry_cannot_purge_victim_content`, `test_expiry_never_touches_another_tenant` |
| Hostile identifiers | SQL-like agent id | Pattern validation at the boundary; bound parameters everywhere | `test_hostile_identifiers_are_rejected_at_the_boundary` |

### Residual risks and human intervention

- Redaction is pattern-based. It will miss secrets that do not match the patterns. Reviewers
  should sample stored content before relying on it.
- Instruction-like detection is heuristic. It flags, it does not block.
- Keys are static configuration. Rotation means editing `AUTH_KEYS` and restarting.
- The operator who runs expiry can purge any tenant's expired content in a single call. Review
  the dry-run count first.
- Episode content is stored in plaintext in PostgreSQL. Encryption at rest and column-level
  encryption are deferred to the platform.
- Azure credentials are an API key in this slice (see `deploy/azure/README.md`).

## OWASP LLM Top 10 and NIST AI RMF notes

- **LLM01 prompt injection:** episode text is treated as data and never executed; flags and the
  untrusted marker travel with each hit. This service makes no model call on recalled text.
- **LLM02 sensitive information disclosure:** redaction, minimal audit detail, 404 for foreign ids.
- **LLM06 excessive agency:** the service performs only memory operations; no tool execution.
- **LLM10 unbounded consumption:** deadlines, bounded retries, concurrency admission, `top_k` and
  content bounds.
- **NIST AI RMF (Map, Measure, Manage):** the risk register above maps to tests; measurements are
  in `eval/results.json` and `docs/verification.md`; management is the operator-only purge and
  audit trail.
