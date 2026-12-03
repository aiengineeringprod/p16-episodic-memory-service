import { ArrowRight, BookOpen, CheckCircle2, Code2, Layers, ShieldCheck } from "lucide-react";
import { glossary, tools } from "./knowledge-data";

export const sourceModules = [
  "contracts", "config", "errors", "sanitize", "write", "recall", "expire", "embedding", "store", "fixture", "main",
] as const;

const moduleCaptions: Record<string, string> = {
  contracts: "Versioned Pydantic contracts: the envelope, bounded fields, the payload fingerprint and the error taxonomy.",
  config: "Settings from the environment. Keys must be random and at least 32 characters; placeholders are refused.",
  errors: "Domain errors and the embedder failure taxonomy. Messages are fixed strings, never provider text.",
  sanitize: "Redacts secrets and emails before storage and flags instruction-like text as untrusted data.",
  write: "Operation one of three: idempotent claim, deadline-bounded embedding, one transactional commit, reconciliation.",
  recall: "Operation two of three: scoped, temporally valid candidates ranked by similarity and recency.",
  expire: "Operation three of three: operator-only purge of closed retention windows, leaving tombstones.",
  embedding: "The shared retry policy: retries timeouts and unavailability within the deadline, never rejections.",
  store: "Tenant-scoped SQL for episodes, operations and audit events, plus the pgvector schema.",
  fixture: "Deterministic offline embedder with injectable timeout and unavailability for failure tests.",
  main: "Routes, role gates, identity checks, admission control, error envelope and the allowlisted source endpoint.",
};

export function Architecture() {
  return <div className="architecture" aria-label="Authenticated request flows through gates, one bounded operation and an audit event">
    {[["01", "Authenticate", "Key maps to tenant and role"], ["02", "Gate", "Role and identity checks"],
      ["03", "Operate", "One bounded operation"], ["04", "Audit", "Structured event, no content"]].map(
      ([number, title, caption], index) => <div className="arch-pair" key={number}>
        <div className={`arch-node node-${index}`}><span>{number}</span><strong>{title}</strong><small>{caption}</small></div>
        {index < 3 && <ArrowRight className="flow-arrow" size={18} />}
      </div>,
    )}
  </div>;
}

export function WriteFlow() {
  const steps = ["Sanitise", "Claim key", "Embed", "Commit", "Audit"];
  return <figure className="retry-flow card" aria-label="Write flow with idempotent claim and transactional commit">
    <svg viewBox="0 0 760 170" role="img" aria-labelledby="write-title">
      <title id="write-title">Sanitise the text, claim the idempotency key, embed under the deadline, commit the episode and operation together, then audit</title>
      <path className="flow-track" d="M70 85 H690" />
      <path className="flow-pulse" d="M70 85 H690" />
      {steps.map((label, index) => {
        const x = 70 + index * 155;
        return <g key={label}>
          <rect x={x - 52} y={62} width={104} height={46} rx={10} className={index === 3 ? "node-back" : "node-step"} />
          <text x={x} y={90} textAnchor="middle" className="svg-label">{label}</text>
        </g>;
      })}
      <path className="flow-return" d="M690 118 C690 160 70 160 70 118" />
      <text x={380} y={156} textAnchor="middle" className="svg-caption">a lost acknowledgement is reconciled by replay, never assumed to succeed</text>
    </svg>
    <figcaption>Commit writes the episode and the operation record in one transaction, so they cannot disagree.</figcaption>
  </figure>;
}

export function RecallFlow() {
  const steps = ["Embed query", "Scope", "Validity", "Rank", "Evidence"];
  return <figure className="retry-flow card" aria-label="Recall flow from scope to evidence references">
    <svg viewBox="0 0 760 170" role="img" aria-labelledby="recall-title">
      <title id="recall-title">Embed the query, filter by tenant, agent and session, check validity and retention, rank by similarity and recency, return evidence references</title>
      <path className="flow-track" d="M70 85 H690" />
      <path className="flow-pulse" d="M70 85 H690" />
      {steps.map((label, index) => {
        const x = 70 + index * 155;
        return <g key={label}>
          <rect x={x - 52} y={62} width={104} height={46} rx={10} className={index === 2 ? "node-back" : "node-step"} />
          <text x={x} y={90} textAnchor="middle" className="svg-label">{label}</text>
        </g>;
      })}
      <path className="flow-return" d="M690 118 C690 160 70 160 70 118" />
      <text x={380} y={156} textAnchor="middle" className="svg-caption">0.8 x similarity + 0.2 x recency, with a one-week half-life</text>
    </svg>
    <figcaption>Scope and validity happen in SQL before ranking, so other tenants and expired text never reach the scorer.</figcaption>
  </figure>;
}

export function RetentionFigure() {
  return <figure className="card retention-figure" aria-label="Validity window and retention window for one episode">
    <svg viewBox="0 0 760 150" role="img" aria-labelledby="retention-title">
      <title id="retention-title">A validity window closes before the retention window; after retention the content is purged and only a tombstone remains</title>
      <text x={20} y={30} className="svg-label-left">created_at</text>
      <line x1={120} y1={36} x2={720} y2={36} className="axis" />
      <rect x={160} y={52} width={300} height={22} rx={11} className="validity-bar" />
      <text x={310} y={68} textAnchor="middle" className="svg-label">valid_from to valid_until</text>
      <rect x={160} y={86} width={520} height={22} rx={11} className="retention-bar" />
      <text x={420} y={102} textAnchor="middle" className="svg-label">retention window: content kept until expires_at</text>
      <rect x={640} y={116} width={100} height={22} rx={11} className="tombstone-bar" />
      <text x={690} y={131} textAnchor="middle" className="svg-caption-small">tombstone</text>
    </svg>
    <figcaption>Recall stops at valid_until. Expiry stops storage of content at expires_at, but the provenance tombstone remains.</figcaption>
  </figure>;
}

export default function Knowledge({ page, module, setModule, source, sourceError }: {
  page: string; module: string; setModule: (module: string) => void; source: string; sourceError: string;
}) {
  return <section className="fade-in">
    <div className="section-heading"><span className="eyebrow">KNOWLEDGE BASE / P16</span>
      <h1>{page}</h1><p>Remember what happened, prove where it came from, and forget it on schedule.</p></div>
    {page === "About this Project" && <>
      <article className="hero knowledge-hero"><div><span className="pill">CHAPTER 13 / MEMORY</span>
        <h2>Episodes with provenance.<br />Validity and retention.<br />Forgetting on schedule.</h2>
        <p>Store task episodes, recall only what is still valid for this agent and session, and expire content when its retention window closes. Every write, recall and expiry leaves an audit event without the text.</p></div>
        <ShieldCheck size={100} strokeWidth={1} /></article>
      <Architecture />
      <WriteFlow />
      <RecallFlow />
      <RetentionFigure />
      <div className="knowledge-grid">
        <article className="card"><BookOpen className="teal" /><h2>Validity is checked, not assumed</h2>
          <p>An episode is recalled only between valid_from and valid_until, measured at the as_of time. Excluded episodes are counted so the caller can see why.</p></article>
        <article className="card"><ShieldCheck className="teal" /><h2>Retention removes content, not history</h2>
          <p>Expiry purges text, vectors and metadata and keeps a tombstone: id, provenance, hash and times. Expired text can never be recalled again.</p></article>
        <article className="card"><Layers className="teal" /><h2>Writes are safe to repeat</h2>
          <p>The same Idempotency-Key with the same payload returns the stored episode. A lost acknowledgement is reported as unknown and reconciled from durable state after the lease.</p></article>
        <article className="card"><CheckCircle2 className="teal" /><h2>Honest about the embedder</h2>
          <p>The default embedder is an offline feature hash for deterministic tests. Azure embeddings are wired behind the same interface but were not verified live here.</p></article>
      </div></>}
    {page === "Term Glossary" && <div className="glossary-grid">{glossary.map(([term, definition], index) =>
      <article className="card" key={term}><span className="term-number">{String(index + 1).padStart(2, "0")}</span>
        <h2>{term}</h2><p>{definition}</p></article>)}</div>}
    {page === "Tools & Frameworks" && <div className="tools-grid">{tools.map(([name, description, tag]) =>
      <article className="card tool-card" key={name}><span className="tag">{tag}</span><Layers size={24} className="teal" />
        <h2>{name}</h2><p>{description}</p></article>)}</div>}
    {page === "Code Explained" && <>
      <div className="card code-intro"><Code2 className="teal" /><div><h2>Read the code that is actually running</h2>
        <p>These are allowlisted backend modules, read from the API container. Configuration values, keys and environment files are never exposed.</p></div></div>
      <div className="tabs">{sourceModules.map((name) =>
        <button key={name} className={module === name ? "selected" : ""} onClick={() => setModule(name)}>{name}.py</button>)}</div>
      <div className="code-caption">{moduleCaptions[module]}</div>
      {sourceError && <div className="error-banner" role="alert">{sourceError}</div>}
      <pre className="source-code"><code>{source || "Connect to the API to load source."}</code></pre>
    </>}
  </section>;
}
