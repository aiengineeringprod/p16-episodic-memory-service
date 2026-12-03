import { CircleDot, Clock, ShieldAlert, Sparkles } from "lucide-react";
import { buildTimeline, excerpt, formatTimestamp, scorePercent, staggerMs, statusLabel } from "./format";
import type { Episode, RecallHit } from "./types";

/** Vertical timeline of one agent's episodes. Recall hits are highlighted with rank and score. */
export default function Timeline({ episodes, hits, emptyHint }: {
  episodes: Episode[]; hits: RecallHit[]; emptyHint: string;
}) {
  if (episodes.length === 0) {
    return <div className="empty timeline-empty" role="status"><Clock size={22} /><p>{emptyHint}</p></div>;
  }
  const entries = buildTimeline(episodes, hits);
  return <ol className="timeline" aria-label="Episode timeline, oldest first">{entries.map(({ episode, hit, index }) =>
    <li key={episode.id} className={`tl-item tl-${episode.status} ${hit ? "tl-hit" : ""}`}
      style={{ animationDelay: `${staggerMs(index)}ms` }} data-testid="timeline-item">
      <span className="tl-dot" aria-hidden="true">{hit ? <Sparkles size={12} /> : <CircleDot size={12} />}</span>
      <article className="card tl-card">
        <div className="tl-head">
          <div><small>{formatTimestamp(episode.valid_from)}</small>
            <strong>{episode.agent_id} / {episode.session_id}</strong></div>
          <div className="tl-badges">
            {hit && <span className="rank-badge" aria-label={`Recall rank ${hit.rank}`}>#{hit.rank}</span>}
            <span className={`status status-${episode.status}`}><span />{statusLabel(episode.status)}</span>
          </div>
        </div>
        <p className="tl-content">{excerpt(episode.content)}</p>
        <div className="tl-meta">
          <span>source: {episode.provenance.source}</span>
          {episode.provenance.source_ref && <span>ref: {episode.provenance.source_ref}</span>}
          <span>recorded by {episode.provenance.recorded_by}</span>
          {episode.redactions > 0 && <span className="chip"><ShieldAlert size={12} /> {episode.redactions} redacted</span>}
          {episode.risk_flags.length > 0 && <span className="chip warn"><ShieldAlert size={12} /> untrusted instruction text</span>}
        </div>
        {hit && <div className="score-row" aria-label={`Score ${scorePercent(hit.score)} percent`}>
          <div className="score-bar"><span style={{ width: `${scorePercent(hit.score)}%` }} /></div>
          <small>score {scorePercent(hit.score)}% | similarity {scorePercent(hit.similarity)}% | recency {scorePercent(hit.recency)}%</small>
        </div>}
      </article>
    </li>)}</ol>;
}
