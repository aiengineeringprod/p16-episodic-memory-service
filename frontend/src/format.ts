import type { Episode, RecallHit, RecallResult, WriteResult, ExpireResult } from "./types";

export const statusLabels: Record<string, string> = {
  active: "Active",
  expired: "Expired",
  stored: "Stored",
  replayed: "Replayed",
  ok: "Matches",
  empty: "No match",
  succeeded: "Succeeded",
  failed: "Failed",
  denied: "Denied",
  unknown_outcome: "Unknown outcome",
  completed: "Completed",
  dry_run: "Dry run",
};

export function statusLabel(status: string): string {
  return statusLabels[status] ?? status.replace(/_/g, " ");
}

/** Score as a percentage, clamped to 0..100 so bars never overflow. */
export function scorePercent(score: number): number {
  if (!Number.isFinite(score)) return 0;
  return Math.round(Math.min(Math.max(score, 0), 1) * 100);
}

export function formatTimestamp(value: string | null): string {
  if (!value) return "none";
  const date = new Date(value);
  if (Number.isNaN(date.getTime())) return "invalid time";
  return date.toISOString().replace("T", " ").slice(0, 16) + " UTC";
}

export function retentionDays(createdAt: string, expiresAt: string): number {
  const span = new Date(expiresAt).getTime() - new Date(createdAt).getTime();
  return Math.max(0, Math.round(span / 86_400_000));
}

/** Plain-language summary of a write, used in the receipt. */
export function writeSentence(result: WriteResult): string {
  const attempts = result.embedding_attempts === 1 ? "1 embedding attempt" : `${result.embedding_attempts} embedding attempts`;
  if (result.status === "replayed") {
    return `Same key and payload: the stored episode was returned. No second write happened.`;
  }
  return `Stored one episode after ${attempts}. ${result.episode.redactions} sensitive span(s) redacted.`;
}

export function recallSentence(result: RecallResult): string {
  if (result.status === "empty") {
    return `No valid episode matched. ${result.excluded_not_yet_valid} not yet valid, ${result.excluded_expired} past retention.`;
  }
  return `${result.hits.length} of ${result.considered} candidate episode(s) returned, ranked by similarity and recency.`;
}

export function expireSentence(result: ExpireResult): string {
  if (result.status === "dry_run") return `Dry run: ${result.matched} episode(s) would lose content. Nothing changed.`;
  return `${result.expired} of ${result.matched} eligible episode(s) purged. Tombstones keep provenance and hashes.`;
}

export interface TimelineEntry {
  episode: Episode;
  hit: RecallHit | null;
  index: number;
}

/** Joins the chronological episode list with recall hits, so the timeline can highlight matches. */
export function buildTimeline(episodes: Episode[], hits: RecallHit[]): TimelineEntry[] {
  const hitById = new Map(hits.map((hit) => [hit.episode.id, hit]));
  return episodes.map((episode, index) => ({ episode, hit: hitById.get(episode.id) ?? null, index }));
}

/** Stagger delay for the entrance animation, capped so long timelines still settle quickly. */
export function staggerMs(index: number): number {
  return Math.min(index, 12) * 70;
}

export function excerpt(content: string | null, limit = 140): string {
  if (content === null) return "Content purged after retention. Provenance kept.";
  return content.length > limit ? `${content.slice(0, limit - 1)}…` : content;
}
