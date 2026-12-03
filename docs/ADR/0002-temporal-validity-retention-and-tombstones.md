# ADR 0002: Temporal validity, retention windows and provenance tombstones

Status: accepted for this learning slice.

## Context

Agents need memories that are only usable for a period, and organisations need content to be
deleted on schedule. Deleting the row entirely would also remove the evidence that an episode
existed and where it came from.

## Decision

- Two separate clocks. `valid_from` and `valid_until` bound **when a memory may be used**. `expires_at`
  bounds **how long its content may be kept**.
- Recall checks validity at `as_of` and never returns content past retention.
- Expiry is an operator action. It purges `content`, `embedding` and `metadata`, sets
  `status = expired` and stamps `expired_at`. The row remains as a tombstone with the content hash,
  provenance and timestamps.
- Expiry is idempotent and batched (`limit`), with a dry-run mode that changes nothing.

## Consequences

- Expired text cannot be recalled, even through a time-travel `as_of`, because retention is checked
  independently of validity.
- Evidence references survive expiry, so an audit can show that an episode existed without
  showing its text.
- Recall does not extend retention. A lookup cannot keep content alive.
- Purging is not a scheduled job in this slice. An operator must run it, which keeps the action
  visible in the audit trail.

## Tests

`test_expiry_purges_content_and_keeps_a_provenance_tombstone`,
`test_expired_episodes_are_no_longer_recalled`, `test_episode_past_valid_until_is_not_recalled`,
`test_dry_run_counts_matches_and_changes_nothing`, `test_limit_boundary_expires_in_batches`.
