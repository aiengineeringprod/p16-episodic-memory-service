export type Role = "reader" | "writer" | "operator";

export interface Session {
  tenant_id: string;
  caller_id: string;
  role: Role;
}

export interface Provenance {
  source: "agent" | "tool" | "user" | "system";
  source_ref: string | null;
  recorded_by: string;
  purpose: string;
  correlation_id: string | null;
}

export interface Episode {
  id: string;
  tenant_id: string;
  agent_id: string;
  session_id: string;
  status: "active" | "expired";
  content: string | null;
  content_sha256: string;
  redactions: number;
  risk_flags: string[];
  untrusted: boolean;
  valid_from: string;
  valid_until: string | null;
  expires_at: string;
  created_at: string;
  expired_at: string | null;
  provenance: Provenance;
  metadata: Record<string, string | number | boolean>;
  policy_version: string;
}

export interface WriteResult {
  status: "stored" | "replayed";
  episode: Episode;
  operation_id: string;
  embedding_attempts: number;
  latency_ms: number;
}

export interface RecallHit {
  rank: number;
  score: number;
  similarity: number;
  recency: number;
  episode: Episode;
}

export interface RecallResult {
  status: "ok" | "empty";
  as_of: string;
  hits: RecallHit[];
  evidence_refs: string[];
  considered: number;
  excluded_not_yet_valid: number;
  excluded_expired: number;
  policy_version: string;
  latency_ms: number;
}

export interface ExpireResult {
  status: "completed" | "dry_run";
  as_of: string;
  matched: number;
  expired: number;
  expired_ids: string[];
  operation_id: string;
  policy_version: string;
}

export interface TimelineResponse {
  agent_id: string;
  session_id: string | null;
  episodes: Episode[];
  active: number;
  expired: number;
}

export interface AuditEvent {
  id: string;
  tenant_id: string;
  actor: string;
  role: Role;
  action: "write" | "recall" | "expire";
  resource_id: string | null;
  outcome: "succeeded" | "failed" | "denied" | "unknown_outcome";
  error_code: string | null;
  policy_version: string;
  correlation_id: string | null;
  created_at: string;
  detail: Record<string, string | number | boolean | null>;
}

export interface PolicyInfo {
  contract_version: string;
  policy_version: string;
  roles: Record<Role, string[]>;
  default_deadline_ms: number;
  max_retries: number;
  max_content_chars: number;
  retention_days_range: [number, number];
  embedding_provider: string;
  embedding_dimensions: number;
  fault_injection_enabled: boolean;
}

export interface ApiError {
  error: { code: string; message: string };
  request_id: string;
}

export interface ApiOperation {
  method: string;
  path: string;
  summary: string;
  tags: string[];
}

export type Scenario =
  | "none"
  | "embedding_timeout_then_ok"
  | "embedding_unavailable"
  | "crash_after_commit";
