import { describe, expect, test } from "vitest";
import {
  buildTimeline, excerpt, expireSentence, formatTimestamp, recallSentence, retentionDays, scorePercent, staggerMs, statusLabel,
} from "./format";
import type { Episode, RecallHit, RecallResult } from "./types";

const base: Episode = {
  id: "e1", tenant_id: "learning-lab", agent_id: "triage-agent", session_id: "s1", status: "active",
  content: "Customer asked to reset MFA.", content_sha256: "a".repeat(64), redactions: 0, risk_flags: [], untrusted: true,
  valid_from: "2026-12-03T09:00:00Z", valid_until: null, expires_at: "2027-01-02T09:00:00Z", created_at: "2026-12-03T09:00:00Z",
  expired_at: null,
  provenance: { source: "agent", source_ref: null, recorded_by: "local-engineer", purpose: "triage", correlation_id: null },
  metadata: {}, policy_version: "memory-policy.v1",
};

describe("scoring and labels", () => {
  test("score percentages are clamped and finite", () => {
    expect(scorePercent(0.5)).toBe(50);
    expect(scorePercent(1.7)).toBe(100);
    expect(scorePercent(-0.2)).toBe(0);
    expect(scorePercent(Number.NaN)).toBe(0);
  });

  test("known statuses have readable labels and unknown ones are humanised", () => {
    expect(statusLabel("unknown_outcome")).toBe("Unknown outcome");
    expect(statusLabel("dry_run")).toBe("Dry run");
    expect(statusLabel("some_new_state")).toBe("some new state");
  });
});

describe("timestamps and retention", () => {
  test("formats UTC timestamps and rejects garbage", () => {
    expect(formatTimestamp("2026-12-03T09:05:00Z")).toBe("2026-12-03 09:05 UTC");
    expect(formatTimestamp(null)).toBe("none");
    expect(formatTimestamp("not-a-date")).toBe("invalid time");
  });

  test("retention is reported in whole days", () => {
    expect(retentionDays("2026-12-03T09:00:00Z", "2027-01-02T09:00:00Z")).toBe(30);
    expect(retentionDays("2026-12-03T09:00:00Z", "2026-12-01T09:00:00Z")).toBe(0);
  });
});

describe("timeline assembly", () => {
  test("recall hits are joined to their episodes by id, preserving chronology", () => {
    const second: Episode = { ...base, id: "e2", content: "Refund issued." };
    const hit: RecallHit = { rank: 1, score: 0.9, similarity: 0.88, recency: 0.5, episode: second };
    const entries = buildTimeline([base, second], [hit]);
    expect(entries.map((entry) => entry.episode.id)).toEqual(["e1", "e2"]);
    expect(entries[0].hit).toBeNull();
    expect(entries[1].hit?.rank).toBe(1);
  });

  test("stagger is capped so long timelines still settle", () => {
    expect(staggerMs(0)).toBe(0);
    expect(staggerMs(3)).toBe(210);
    expect(staggerMs(500)).toBe(staggerMs(12));
  });
});

describe("plain-language summaries", () => {
  test("empty recall explains exclusions", () => {
    const result: RecallResult = {
      status: "empty", as_of: "2026-12-03T10:00:00Z", hits: [], evidence_refs: [], considered: 0,
      excluded_not_yet_valid: 2, excluded_expired: 1, policy_version: "memory-policy.v1", latency_ms: 3,
    };
    expect(recallSentence(result)).toContain("2 not yet valid, 1 past retention");
  });

  test("dry run never claims content was purged", () => {
    expect(expireSentence({ status: "dry_run", as_of: "x", matched: 3, expired: 0, expired_ids: [], operation_id: "dry-run", policy_version: "v" }))
      .toContain("Nothing changed");
  });

  test("purged content is shown as a tombstone message, never as text", () => {
    expect(excerpt(null)).toContain("Provenance kept");
    expect(excerpt("x".repeat(300), 20).length).toBe(20);
  });
});
