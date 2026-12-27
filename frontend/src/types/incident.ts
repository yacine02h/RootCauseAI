/**
 * Contracts shared with the FastAPI backend (`backend/app/graph/state.py`,
 * `backend/app/core/events.py`, `backend/app/api/schemas.py`).
 */

export type Severity = "critical" | "high" | "medium" | "low";

export type IncidentStatus =
  | "queued"
  | "running"
  | "investigating"
  | "awaiting_approval"
  | "resuming"
  | "revising"
  | "approved"
  | "completed"
  | "failed"
  | "idle";

export type TraceEventType =
  | "incident_created"
  | "node_started"
  | "node_finished"
  | "tool_call"
  | "tool_result"
  | "finding"
  | "approval_required"
  | "approval_received"
  | "incident_completed"
  | "incident_failed"
  | "heartbeat";

export interface TraceEvent {
  seq: number;
  incident_id?: string | null;
  ts?: string | null;
  type: TraceEventType | string;
  node?: string | null;
  title?: string | null;
  detail?: string | null;
  payload?: Record<string, unknown> | null;
  duration_ms?: number | null;
}

export interface ParsedIncident {
  language: string;
  exception_type: string;
  message: string;
  file: string;
  line: number | null;
  function: string;
  severity: Severity;
  category: string;
  log_level: string;
  fingerprint: string;
  service: string;
  error_lines: string[];
  first_timestamp: string | null;
  last_timestamp: string | null;
  line_count: number;
  truncated: boolean;
}

export interface GitHubCommit {
  sha: string;
  message: string;
  author: string;
  date: string;
  html_url?: string | null;
}

export interface CommitFile {
  filename: string | null;
  status: string | null;
  additions: number;
  deletions: number;
  changes: number;
  patch: string;
}

export interface SuspectCommit extends GitHubCommit {
  full_message?: string;
  files?: CommitFile[];
  additions?: number;
  deletions?: number;
  days_before_incident?: number | null;
  touches_failing_line?: boolean;
}

export interface CodeExcerpt {
  path: string;
  sha?: string | null;
  excerpt: string;
  start_line: number;
  end_line: number;
  target_line: number | null;
  text: string | null;
}

export interface GitHubInspection {
  ok: boolean;
  repo: string;
  path: string | null;
  runtime_path?: string | null;
  commits: GitHubCommit[];
  suspect: SuspectCommit | null;
  code: CodeExcerpt | null;
  error: string | null;
}

export interface MemoryHit {
  id?: string;
  summary?: string;
  score?: number;
  root_cause?: string;
  resolution?: string;
  resolved_in?: string | null;
  service?: string;
  exception_type?: string;
  occurred_at?: string;
  fingerprint_match?: boolean;
}

export interface RcaEvidence {
  source: string;
  label: string;
  detail?: string;
  url?: string | null;
}

export interface PreviousIncident {
  id: string;
  summary: string;
  resolution?: string;
  resolved_in?: string | null;
  score?: number;
  fingerprint_match?: boolean;
}

export interface RcaReport {
  summary: string;
  root_cause: string;
  category: string;
  severity: Severity;
  confidence: number;
  evidence: RcaEvidence[];
  contributing_factors: string[];
  is_recurring: boolean;
  previous_incident: PreviousIncident | null;
  suspect_commit: SuspectCommit | null;
  generated_by: string;
}

export interface PlanStep {
  order: number;
  title: string;
  detail: string;
  owner: string;
  effort: string;
}

export interface PatchDraft {
  file: string;
  summary: string;
  diff?: string | null;
  note?: string;
  applies_to_line?: number | null;
}

export interface RemediationPlan {
  summary: string;
  steps: PlanStep[];
  patch: PatchDraft | null;
  verification: string[];
  rollback: string;
  risk: "low" | "medium" | "high" | string;
  issue?: { title?: string; labels?: string[] };
  generated_by: string;
  revision: number;
  adjustments: string[];
  confidence_note?: string;
}

export interface ApprovalRecord {
  decision: Decision;
  revision: number;
  feedback: string | null;
  actor: string;
  decided_at: string;
  history?: { decision: Decision; revision: number; feedback?: string | null; decided_at?: string }[];
}

export interface ActionRecord {
  dry_run: boolean;
  issue: { title?: string; labels?: string[]; html_url?: string | null; number?: number | null };
  report_path: string;
  memory_id: string | null;
  error: string | null;
}

export interface IncidentState {
  incident_id: string | null;
  repo: string | null;
  service: string | null;
  status: string | null;
  revision: number;
  parsed: ParsedIncident | null;
  git: GitHubInspection | null;
  memory: MemoryHit[];
  rca: RcaReport | null;
  plan: RemediationPlan | null;
  approval: ApprovalRecord | null;
  action: ActionRecord | null;
  errors: string[];
  log_preview: string;
}

export interface IncidentSnapshot {
  incident_id: string;
  status: IncidentStatus | string;
  created_at: string;
  updated_at: string;
  revision: number;
  pending_approval: ApprovalPayload[] | null;
  state: IncidentState;
  trace: TraceEvent[];
}

export type Decision = "approve" | "reject" | "edit";

export interface ApprovalPayload {
  request_id: string;
  question: string;
  revision: number;
  allowed_decisions: Decision[];
  rca: RcaReport;
  plan: RemediationPlan;
}

export interface TriageAccepted {
  incident_id: string;
  status: string;
  stream_url: string;
  status_url: string;
}

export interface ApprovalAccepted {
  incident_id: string;
  decision: Decision;
  status: string;
  message: string;
}

export interface HealthInfo {
  status: string;
  app: string;
  llm_enabled: boolean;
  llm_model: string;
  github_write_enabled: boolean;
  memory_backend: string;
  memory_incidents: number;
  reports_dir: string;
}

export interface TriageInput {
  log_text: string;
  repo?: string | null;
  service?: string | null;
}
