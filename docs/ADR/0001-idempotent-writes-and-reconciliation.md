# ADR 0001: Idempotent writes with deterministic episode ids and lease-based reconciliation

Status: accepted for this learning slice.

## Context

Clients retry. A write can time out after the database commit but before the response reaches the
caller. The service must neither duplicate the episode nor claim a success it cannot prove.

## Decision

- Every write requires `Idempotency-Key`. The operation row is keyed by `(tenant_id, key)`.
- The episode id is `uuid5(tenant_id, key)`. It is deterministic and needs no client input.
- The episode row and the operation's `succeeded` status are written in one transaction.
- An in-flight operation holds a lease (`OPERATION_LEASE_SECONDS`, default 30). Replays within the
  lease are refused with 409 `OPERATION_IN_PROGRESS`.
- After the lease expires, the service checks whether the episode row exists. If it does, the
  operation is marked `succeeded` and the stored episode is returned with status `replayed`. If
  it does not, the operation is marked `failed` with `NOT_COMMITTED`, and the client must use a
  new key.

## Consequences

- Duplicate episodes cannot be created by retries with the same key.
- The database, not the client, decides the outcome after a lost acknowledgement.
- A lost acknowledgement is visible to the caller as 504 `UNKNOWN_REMOTE_OUTCOME`, not as 201.
- The lease is a wall-clock window. A very slow commit that outlasts the lease can be reconciled
  as `NOT_COMMITTED` only if the row is absent at that moment. A stronger fence would need a
  database-side lock, which is deferred.
- Expiry is re-runnable without a lease: it only touches rows that are still active.

## Tests

`test_lost_acknowledgement_is_reported_as_unknown_not_success`,
`test_replay_inside_the_lease_is_refused_while_in_flight`,
`test_replay_after_lease_reconciles_to_the_committed_episode_without_duplicates`,
`test_expired_lease_without_a_committed_row_is_marked_not_committed`.
