import { useState } from "react";
import type { FormEvent } from "react";
import { Clock, Play, Search, Trash2 } from "lucide-react";
import { apiCall, newIdempotencyKey } from "./api";
import { expireSentence, recallSentence, writeSentence } from "./format";
import type { ExpireResult, PolicyInfo, RecallResult, Scenario, Session, WriteResult } from "./types";

export interface Receipt {
  label: string;
  status: number | null;
  code: string | null;
  message: string;
  json: unknown;
}

export const scenarioLabels: Record<Scenario, string> = {
  none: "None (normal path)",
  embedding_timeout_then_ok: "Embedder times out once, then succeeds",
  embedding_unavailable: "Embedder unavailable after retries",
  crash_after_commit: "Acknowledgement lost after commit",
};

/** The write, recall and expire forms. Each submission shows a receipt with the status and code. */
export default function MemoryLab({ apiKey, session, policy, agentId, sessionId, onRecall, onWritten, onAudit }: {
  apiKey: string; session: Session; policy: PolicyInfo | null; agentId: string; sessionId: string;
  onRecall: (result: RecallResult) => void; onWritten: (result: WriteResult) => void; onAudit: () => void;
}) {
  const [receipt, setReceipt] = useState<Receipt | null>(null);
  const [busy, setBusy] = useState(false);
  const [content, setContent] = useState("Customer asked to reset MFA. Agent suggested the self-service portal. Call +44 20 7946 0000 if the portal fails.");
  const [sourceRef, setSourceRef] = useState("ticket-1042#step-3");
  const [retention, setRetention] = useState(30);
  const [validFrom, setValidFrom] = useState("");
  const [scenario, setScenario] = useState<Scenario>("none");
  const [query, setQuery] = useState("reset MFA self-service portal");
  const [topK, setTopK] = useState(5);
  const [asOf, setAsOf] = useState("");
  const [dryRun, setDryRun] = useState(true);
  const [lastResult, setLastResult] = useState<ExpireResult | null>(null);

  const identity = { tenant_id: session.tenant_id, caller_id: session.caller_id, purpose: "memory-lab" };
  const writable = session.role !== "reader";
  const operator = session.role === "operator";

  const run = async (label: string, path: string, body: unknown, key?: string) => {
    setBusy(true);
    try {
      const { status, data } = await apiCall<unknown>(apiKey, path, { method: "POST", body, idempotencyKey: key });
      return { status, data };
    } catch (failure) {
      const error = failure as { status?: number; code?: string; message?: string };
      setReceipt({ label, status: error.status ?? null, code: error.code ?? null, message: error.message ?? "Request failed", json: null });
      return null;
    } finally {
      setBusy(false);
    }
  };

  const submitWrite = async (event: FormEvent) => {
    event.preventDefault();
    const body = {
      ...identity, agent_id: agentId, session_id: sessionId, content, source: "agent", source_ref: sourceRef || null,
      retention_days: retention, valid_from: validFrom ? new Date(validFrom).toISOString() : null, metadata: { channel: "lab" },
      scenario,
    };
    const result = await run("Write episode", "/api/v1/episodes", body, newIdempotencyKey());
    if (!result) return;
    const written = result.data as WriteResult;
    onWritten(written);
    setReceipt({ label: "Write episode", status: result.status, code: null, message: writeSentence(written), json: written });
    onAudit();
  };

  const submitRecall = async (event: FormEvent) => {
    event.preventDefault();
    const result = await run("Recall", "/api/v1/recall", { ...identity, agent_id: agentId, session_id: sessionId, query, top_k: topK });
    if (!result) return;
    const recalled = result.data as RecallResult;
    onRecall(recalled);
    setReceipt({ label: "Recall", status: result.status, code: null, message: recallSentence(recalled), json: recalled });
    onAudit();
  };

  const submitExpire = async (event: FormEvent) => {
    event.preventDefault();
    const body = { ...identity, agent_id: agentId, dry_run: dryRun, as_of: asOf ? new Date(asOf).toISOString() : null, limit: 200 };
    const result = await run("Expire retention", "/api/v1/retention/expire", body, newIdempotencyKey());
    if (!result) return;
    const expired = result.data as ExpireResult;
    setLastResult(expired);
    setReceipt({ label: "Expire retention", status: result.status, code: null, message: expireSentence(expired), json: expired });
    onAudit();
  };

  return <section className="fade-in">
    <div className="section-heading"><span className="eyebrow">WORKSPACE / ONE FILE PER OPERATION</span>
      <h1>Memory Lab</h1><p>Write an episode, recall what is valid, then expire what has closed. Each action returns a receipt.</p></div>
    <div className="lab-grid">
      <div className="lab-column">
        <form className="card configuration" onSubmit={submitWrite} aria-labelledby="write-heading">
          <div className="card-heading"><h2 id="write-heading"><Play size={16} className="teal" /> Write an episode</h2>
            <span className="tag">writer</span></div>
          <p className="muted">Writes need the writer or operator role. A fresh Idempotency-Key is created for each submit.</p>
          <label className="purpose-label">Episode text (untrusted, 4000 characters max)
            <textarea className="textarea" value={content} onChange={(event) => setContent(event.target.value)} maxLength={4000} rows={4} required />
          </label>
          <div className="form-grid">
            <label>Source reference<input value={sourceRef} onChange={(event) => setSourceRef(event.target.value)} maxLength={128} /></label>
            <label>Retention (days)<input type="number" min={1} max={365} value={retention} onChange={(event) => setRetention(Number(event.target.value))} /></label>
            <label>Valid from (optional)<input type="datetime-local" value={validFrom} onChange={(event) => setValidFrom(event.target.value)} /></label>
            <label>Fault injection (fixture only)
              <select value={scenario} onChange={(event) => setScenario(event.target.value as Scenario)} disabled={policy !== null && !policy.fault_injection_enabled}>
                {(Object.keys(scenarioLabels) as Scenario[]).map((value) => <option key={value} value={value}>{scenarioLabels[value]}</option>)}
              </select></label>
          </div>
          <button className="primary send-button" disabled={busy || !writable} type="submit">Store episode</button>
        </form>

        <form className="card configuration" onSubmit={submitRecall} aria-labelledby="recall-heading">
          <div className="card-heading"><h2 id="recall-heading"><Search size={16} className="teal" /> Recall</h2><span className="tag">reader</span></div>
          <div className="form-grid">
            <label>Query<input value={query} onChange={(event) => setQuery(event.target.value)} maxLength={500} required /></label>
            <label>Top k (1 to 10)<input type="number" min={1} max={10} value={topK} onChange={(event) => setTopK(Number(event.target.value))} /></label>
          </div>
          <button className="secondary" disabled={busy} type="submit">Recall for this agent</button>
        </form>
      </div>

      <div className="lab-column">
        <form className="card configuration" onSubmit={submitExpire} aria-labelledby="expire-heading">
          <div className="card-heading"><h2 id="expire-heading"><Trash2 size={16} className="teal" /> Retention expiry</h2><span className="tag">operator</span></div>
          <p className="muted">Purges content and keeps a tombstone. Dry run is on by default.</p>
          <div className="form-grid">
            <label>Evaluate at (optional)<input type="datetime-local" value={asOf} onChange={(event) => setAsOf(event.target.value)} /></label>
            <label className="check-label"><input type="checkbox" checked={dryRun} onChange={(event) => setDryRun(event.target.checked)} /> Dry run only</label>
          </div>
          {lastResult && <p className="muted">Last run: matched {lastResult.matched}, expired {lastResult.expired}.</p>}
          <button className="danger" disabled={busy || !operator} type="submit">{dryRun ? "Count eligible episodes" : "Purge expired content"}</button>
          {!operator && <p className="muted">Your role cannot run expiry. The attempt is audited.</p>}
        </form>

        <article className="card receipt" aria-live="polite" aria-label="Last action receipt">
          <div className="card-heading"><h2><Clock size={16} className="teal" /> Receipt</h2></div>
          {receipt ? <>
            <p><strong>{receipt.label}</strong> {receipt.status !== null && <span className="tag">HTTP {receipt.status}</span>}</p>
            <p className="outcome-sentence">{receipt.message}</p>
            {receipt.code && <p className="error-line">Error code: {receipt.code}</p>}
            {receipt.json !== null && <pre className="output-block json"><code>{JSON.stringify(receipt.json, null, 2).slice(0, 2400)}</code></pre>}
          </> : <p className="muted">Submit an action to see its receipt.</p>}
        </article>
      </div>
    </div>
  </section>;
}
