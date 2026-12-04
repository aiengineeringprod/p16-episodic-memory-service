import { useCallback, useEffect, useState } from "react";
import type { FormEvent } from "react";
import {
  Activity, ArrowDown, BookOpen, Braces, CircleHelp, Code2, ExternalLink, History, Layers, LogOut, Network, ShieldCheck, Sparkles, X,
} from "lucide-react";
import type { LucideIcon } from "lucide-react";
import { apiCall, ApiFailure } from "./api";
import Knowledge, { sourceModules } from "./Knowledge";
import MemoryLab from "./MemoryLab";
import Quiz from "./Quiz";
import BookLink from "./BookLink";
import Timeline from "./Timeline";
import { formatTimestamp, statusLabel } from "./format";
import type {
  ApiOperation, AuditEvent, Episode, PolicyInfo, RecallHit, RecallResult, Session, TimelineResponse, WriteResult,
} from "./types";

const knowledgePages = ["About this Project", "From the Book", "Code Explained", "Tools & Frameworks", "Term Glossary", "API Explorer"];
const workspacePages = ["Episode Timeline", "Memory Lab", "Audit Trail"];
const quizPage = "Check My Understanding";

const pageIcons: Record<string, LucideIcon> = {
  "About this Project": BookOpen, "Code Explained": Code2, "Tools & Frameworks": Layers, "Term Glossary": Braces,
  "API Explorer": Network, "Episode Timeline": Activity, "Memory Lab": Sparkles, "Audit Trail": History,
  [quizPage]: CircleHelp,
};

export default function App() {
  const [apiKey, setApiKey] = useState("");
  const [keyDraft, setKeyDraft] = useState("");
  const [session, setSession] = useState<Session | null>(null);
  const [policy, setPolicy] = useState<PolicyInfo | null>(null);
  const [page, setPage] = useState("About this Project");
  const [module, setModule] = useState<string>(sourceModules[0]);
  const [source, setSource] = useState("");
  const [sourceError, setSourceError] = useState("");
  const [operations, setOperations] = useState<ApiOperation[]>([]);
  const [swagger, setSwagger] = useState(false);
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);
  const [agentId, setAgentId] = useState("triage-agent");
  const [sessionId, setSessionId] = useState("session-1");
  const [episodes, setEpisodes] = useState<Episode[]>([]);
  const [hits, setHits] = useState<RecallHit[]>([]);
  const [timelineNote, setTimelineNote] = useState("");
  const [audit, setAudit] = useState<AuditEvent[]>([]);
  const [auditNote, setAuditNote] = useState("");

  const connect = async (event: FormEvent) => {
    event.preventDefault();
    setBusy(true);
    setError("");
    try {
      const { data } = await apiCall<Session>(keyDraft, "/api/v1/session");
      const policyResult = await apiCall<PolicyInfo>(keyDraft, "/api/v1/policy");
      setApiKey(keyDraft);
      setKeyDraft("");
      setSession(data);
      setPolicy(policyResult.data);
    } catch (failure) {
      setError(failure instanceof Error ? failure.message : "Connection failed");
    } finally {
      setBusy(false);
    }
  };

  const signOut = () => {
    setApiKey("");
    setSession(null);
    setPolicy(null);
    setEpisodes([]);
    setHits([]);
    setAudit([]);
  };

  const loadTimeline = useCallback(async () => {
    if (!apiKey) return;
    try {
      const { data } = await apiCall<TimelineResponse>(apiKey,
        `/api/v1/timeline?agent_id=${encodeURIComponent(agentId)}&session_id=${encodeURIComponent(sessionId)}`);
      setEpisodes(data.episodes);
      setTimelineNote(`${data.active} active, ${data.expired} expired (tombstones kept).`);
    } catch (failure) {
      setTimelineNote(failure instanceof ApiFailure ? failure.message : "Could not load the timeline.");
    }
  }, [apiKey, agentId, sessionId]);

  const loadAudit = useCallback(async () => {
    if (!apiKey) return;
    try {
      const { data } = await apiCall<AuditEvent[]>(apiKey, "/api/v1/audit?limit=50");
      setAudit(data);
      setAuditNote("");
    } catch (failure) {
      setAudit([]);
      setAuditNote(failure instanceof ApiFailure ? failure.message : "Audit is not available.");
    }
  }, [apiKey]);

  useEffect(() => {
    if (!apiKey) return;
    if (page === "Episode Timeline") void loadTimeline();
    if (page === "Audit Trail") void loadAudit();
  }, [apiKey, page, loadTimeline, loadAudit]);

  useEffect(() => {
    if (!apiKey || page !== "Code Explained") return;
    let disposed = false;
    setSourceError("");
    apiCall<{ source: string }>(apiKey, `/api/v1/code/${module}`)
      .then(({ data }) => { if (!disposed) setSource(data.source); })
      .catch((failure) => {
        if (!disposed) setSourceError(failure instanceof Error ? failure.message : "Source could not be loaded.");
      });
    return () => { disposed = true; };
  }, [apiKey, page, module]);

  useEffect(() => {
    if (!apiKey || page !== "API Explorer") return;
    let disposed = false;
    fetch("/openapi.json")
      .then((response) => response.json())
      .then((spec: { paths: Record<string, Record<string, { summary?: string; tags?: string[] }>> }) => {
        if (disposed) return;
        const rows: ApiOperation[] = [];
        for (const [path, methods] of Object.entries(spec.paths)) {
          for (const [method, operation] of Object.entries(methods)) {
            if (["get", "post", "put", "delete", "patch"].includes(method)) {
              rows.push({ method: method.toUpperCase(), path, summary: operation.summary ?? "", tags: operation.tags ?? [] });
            }
          }
        }
        setOperations(rows);
      })
      .catch(() => { if (!disposed) setOperations([]); });
    return () => { disposed = true; };
  }, [apiKey, page]);

  if (!session) {
    return <main className="login-shell">
      <section className="login-card card fade-in">
        <div className="brand login-brand"><span className="brand-icon"><Activity size={20} /></span>
          <div>P16<span>EPISODIC MEMORY</span></div></div>
        <h1>Connect to the memory service</h1>
        <p>Enter the API key from your local <code>.env</code>. The key is kept in memory for this page only and is never stored in the browser.</p>
        <form onSubmit={connect} className="login-form">
          <label htmlFor="api-key">API key</label>
          <input id="api-key" type="password" autoComplete="off" placeholder="Enter your API key" value={keyDraft}
            onChange={(event) => setKeyDraft(event.target.value)} required />
          <button className="primary" disabled={busy || keyDraft.length < 8} type="submit">
            <ShieldCheck size={15} /> {busy ? "Connecting" : "Connect"}</button>
        </form>
        {error && <div className="error-banner" role="alert">{error}</div>}
        <div className="notice">Send X-API-Key on every route. Writes and expiry also send Idempotency-Key. Tenant and caller must match the credential.</div>
      </section>
    </main>;
  }

  const navItem = (label: string, extraClass = "") => {
    const Icon = pageIcons[label] ?? BookOpen;
    return <button key={label} className={`nav-item ${extraClass} ${page === label ? "active" : ""}`} onClick={() => setPage(label)}>
      <Icon size={16} />{label}{page === label && <span className="nav-indicator" />}</button>;
  };

  return <div className="app-shell">
    <aside className="sidebar">
      <div className="brand"><span className="brand-icon"><Activity size={20} /></span>
        <div>P16<span>EPISODIC MEMORY</span></div></div>
      <div className="project-switch"><span className="project-icon">P16</span>
        <div>Episodic memory service<small>Chapter 13 / Memory</small></div></div>
      <span className="nav-label">KNOWLEDGE BASE</span>
      {knowledgePages.map((label) => navItem(label, label === "API Explorer" ? "" : "sub"))}
      <span className="nav-label knowledge-label">WORKSPACE</span>
      {workspacePages.map((label) => navItem(label))}
      <div className="sidebar-bottom">
        {navItem(quizPage)}
        <div className="environment">
          <span className="connection-dot online" />
          <div>{session.tenant_id} / {session.role}<small>{session.caller_id}</small></div>
          <button className="icon-button" aria-label="Sign out" onClick={signOut}><LogOut size={15} /></button>
        </div>
      </div>
    </aside>
    <div className="main-shell">
      <header className="topbar"><div><span className="top-label">Policy {policy?.policy_version ?? "loading"}</span></div>
        <div><span className="top-label">Embeddings: {policy?.embedding_provider ?? "fixture"} ({policy?.embedding_dimensions ?? 384} d)</span></div></header>
      <main>
        {page === "Episode Timeline" && <section className="fade-in">
          <div className="section-heading"><span className="eyebrow">WORKSPACE / TIMELINE</span>
            <h1>Episode Timeline</h1><p>Episodes for one agent and session, oldest first. Recall hits are highlighted with their rank and score.</p></div>
          <div className="card configuration timeline-controls">
            <div className="form-grid">
              <label>Agent id<input value={agentId} onChange={(event) => setAgentId(event.target.value)} /></label>
              <label>Session id<input value={sessionId} onChange={(event) => setSessionId(event.target.value)} /></label>
            </div>
            <div className="chip-row">
              <button className="secondary" onClick={() => void loadTimeline()}><ArrowDown size={14} /> Reload timeline</button>
              <button className="secondary" onClick={() => setHits([])} disabled={hits.length === 0}><X size={14} /> Clear recall highlights</button>
            </div>
            {timelineNote && <p className="muted">{timelineNote}</p>}
          </div>
          <Timeline episodes={episodes} hits={hits} emptyHint="No episodes yet. Store one in the Memory Lab, then reload." />
        </section>}
        {page === "Memory Lab" && <MemoryLab
          apiKey={apiKey} session={session} policy={policy} agentId={agentId} sessionId={sessionId}
          onRecall={(result: RecallResult) => { setHits(result.hits); setPage("Episode Timeline"); void loadTimeline(); }}
          onWritten={(_result: WriteResult) => { void loadTimeline(); }}
          onAudit={() => undefined}
        />}
        {page === "Audit Trail" && <section className="fade-in">
          <div className="section-heading"><span className="eyebrow">WORKSPACE / AUDIT</span>
            <h1>Audit Trail</h1><p>Structured events for writes, recalls, expiry and denials. Detail carries counts and identifiers, never episode text.</p></div>
          {auditNote && <div className="notice">{auditNote}</div>}
          <div className="card history-table">
            <table><thead><tr><th>Time</th><th>Action</th><th>Actor</th><th>Outcome</th><th>Error</th><th>Policy</th></tr></thead>
              <tbody>{audit.map((event) => <tr key={event.id}>
                <td>{formatTimestamp(event.created_at)}</td><td>{event.action}</td><td>{event.actor} <small>{event.role}</small></td>
                <td><span className={`status status-${event.outcome}`}><span />{statusLabel(event.outcome)}</span></td>
                <td>{event.error_code ?? "none"}</td><td>{event.policy_version}</td></tr>)}</tbody>
            </table>
            {audit.length === 0 && !auditNote && <div className="empty"><p>No audit events yet.</p></div>}
          </div>
        </section>}
        {page === "From the Book" && <BookLink />}
        {page === quizPage && <Quiz />}
        {page === "API Explorer" && <section className="fade-in">
          <div className="page-title"><div><span className="eyebrow">VERSIONED CONTRACTS / OPENAPI 3.1</span><h1>API Explorer</h1>
            <p>Every endpoint below is loaded from the running backend's OpenAPI schema.</p></div>
            <a className="secondary" href="/docs" target="_blank" rel="noreferrer">Open Swagger <ExternalLink size={14} /></a></div>
          <div className="api-list">{operations.map((operation) => <article className="card api-row" key={`${operation.method}${operation.path}`}>
            <span className="tag">{operation.method}</span><div><strong>{operation.path}</strong><p>{operation.summary}</p></div>
            <small>{operation.tags.join(", ")}</small></article>)}</div>
          <button className="primary" onClick={() => setSwagger(!swagger)}>{swagger ? "Hide" : "Show"} interactive Swagger <ArrowDown size={15} /></button>
          {swagger && <iframe className="swagger-frame" title="Interactive Swagger API documentation" src="/docs" />}
        </section>}
        {knowledgePages.filter((label) => label !== "API Explorer" && label !== "From the Book").includes(page) && <Knowledge
          page={page} module={module} setModule={setModule} source={source} sourceError={sourceError} />}
        {!knowledgePages.includes(page) && !workspacePages.includes(page) && page !== quizPage && <div className="empty"><Braces size={20} /><p>Choose a page from the menu.</p></div>}
      </main>
    </div>
  </div>;
}
