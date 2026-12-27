import { useCallback, useEffect, useRef, useState } from "react";

import IncidentInput from "./components/IncidentInput";
import LiveTrace from "./components/LiveTrace";
import RcaReportCard from "./components/RcaReportCard";
import { Badge } from "./components/ui";
import type { Tone } from "./components/ui";
import {
  fetchHealth,
  fetchSnapshot,
  startTriage,
  subscribeToTrace,
  submitDecision,
} from "./lib/api";
import type { TraceStatus } from "./lib/api";
import type {
  ApprovalPayload,
  Decision,
  HealthInfo,
  IncidentState,
  TraceEvent,
  TriageInput,
} from "./types/incident";

const STATUS_META: Record<string, { label: string; tone: Tone; live: boolean }> = {
  idle: { label: "idle", tone: "slate", live: false },
  queued: { label: "queued", tone: "slate", live: true },
  running: { label: "investigating", tone: "sky", live: true },
  resuming: { label: "resuming", tone: "sky", live: true },
  revising: { label: "re-planning", tone: "sky", live: true },
  awaiting_approval: { label: "awaiting approval", tone: "amber", live: false },
  completed: { label: "completed", tone: "emerald", live: false },
  failed: { label: "failed", tone: "rose", live: false },
};

function StatusPill({ status }: { status: string }) {
  const meta = STATUS_META[status] ?? { label: status, tone: "slate" as Tone, live: false };
  return (
    <span className="inline-flex items-center gap-2 rounded-full border border-slate-800 bg-slate-950/80 px-3 py-1">
      <span
        className={`relative flex h-2 w-2 rounded-full ${
          meta.tone === "emerald"
            ? "bg-emerald-400"
            : meta.tone === "amber"
              ? "bg-amber-400"
              : meta.tone === "rose"
                ? "bg-rose-400"
                : meta.tone === "sky"
                  ? "bg-sky-400"
                  : "bg-slate-500"
        } ${meta.live ? "ping-soft text-sky-400" : ""}`}
      />
      <span className="text-[11px] font-medium uppercase tracking-wide text-slate-300">
        {meta.label}
      </span>
    </span>
  );
}

export default function App() {
  const [events, setEvents] = useState<TraceEvent[]>([]);
  const [incidentId, setIncidentId] = useState<string | null>(null);
  const [status, setStatus] = useState("idle");
  const [incidentState, setIncidentState] = useState<IncidentState | null>(null);
  const [pending, setPending] = useState<ApprovalPayload | null>(null);
  const [submitting, setSubmitting] = useState(false);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [streamStatus, setStreamStatus] = useState<TraceStatus>("closed");
  const [health, setHealth] = useState<HealthInfo | null>(null);

  const seenRef = useRef<Set<number>>(new Set());
  const incidentRef = useRef<string | null>(null);
  const closeRef = useRef<(() => void) | null>(null);

  useEffect(() => {
    fetchHealth()
      .then(setHealth)
      .catch(() => setHealth(null));
    return () => closeRef.current?.();
  }, []);

  const refreshSnapshot = useCallback(async (id: string) => {
    try {
      const snapshot = await fetchSnapshot(id);
      setIncidentState(snapshot.state);
    } catch {
      /* the SSE payload already carries rca + plan */
    }
  }, []);

  const handleEvent = useCallback(
    (event: TraceEvent) => {
      if (event.type === "heartbeat") return;
      if (typeof event.seq === "number") {
        if (seenRef.current.has(event.seq)) return; // SSE replay is de-duplicated on seq
        seenRef.current.add(event.seq);
      }
      setEvents((previous) => [...previous, event]);
      const payload = (event.payload ?? {}) as Record<string, unknown>;

      switch (event.type) {
        case "approval_required": {
          const approval = payload as unknown as ApprovalPayload;
          if (!approval?.request_id) break;
          setPending(approval);
          setSubmitting(false);
          setStatus("awaiting_approval");
          setIncidentState((previous) => ({
            ...(previous ?? {
              incident_id: incidentRef.current,
              repo: null,
              service: null,
              status: "awaiting_approval",
              revision: approval.revision,
              parsed: null,
              git: null,
              memory: [],
              approval: null,
              action: null,
              errors: [],
              log_preview: "",
            }),
            rca: approval.rca,
            plan: approval.plan,
            revision: approval.revision,
            status: "awaiting_approval",
          }));
          if (incidentRef.current) void refreshSnapshot(incidentRef.current);
          break;
        }
        case "approval_received":
          setPending(null);
          setSubmitting(false);
          setStatus("running");
          break;
        case "incident_completed": {
          setIncidentState(payload as unknown as IncidentState);
          setPending(null);
          setSubmitting(false);
          setStatus("completed");
          break;
        }
        case "incident_failed":
          setError(String(payload.error ?? event.detail ?? "Investigation failed"));
          setSubmitting(false);
          setStatus("failed");
          break;
        default:
          if (event.type === "node_started" || event.type === "tool_call") setStatus("running");
      }
    },
    [refreshSnapshot],
  );
  const start = useCallback(
    async (input: TriageInput) => {
      setError(null);
      setBusy(true);
      setEvents([]);
      setPending(null);
      setIncidentState(null);
      setStatus("running");
      seenRef.current = new Set();
      closeRef.current?.();
      closeRef.current = null;
      try {
        const accepted = await startTriage(input);
        setIncidentId(accepted.incident_id);
        incidentRef.current = accepted.incident_id;
        closeRef.current = subscribeToTrace(accepted.stream_url, {
          onEvent: handleEvent,
          onStatus: setStreamStatus,
        });
      } catch (cause) {
        setError(cause instanceof Error ? cause.message : String(cause));
        setStatus("idle");
      } finally {
        setBusy(false);
      }
    },
    [handleEvent],
  );

  const decide = useCallback(
    async (decision: Decision, feedback?: string) => {
      const id = incidentRef.current;
      if (!id || !pending) return;
      setSubmitting(true);
      setError(null);
      try {
        await submitDecision(id, decision, feedback);
        setStatus(decision === "approve" ? "resuming" : "revising");
      } catch (cause) {
        setError(cause instanceof Error ? cause.message : String(cause));
        setSubmitting(false);
      }
    },
    [pending],
  );

  const live = status === "running" || status === "resuming" || status === "revising" || status === "queued";

  return (
    <div className="console-backdrop min-h-screen">
      <div className="mx-auto max-w-[1500px] px-4 py-6 lg:px-8">
        <header className="flex flex-wrap items-center justify-between gap-4">
          <div className="flex items-center gap-3">
            <div className="relative flex h-10 w-10 items-center justify-center rounded-xl border border-emerald-500/40 bg-emerald-500/10">
              <svg viewBox="0 0 24 24" className="h-5 w-5 text-emerald-300" fill="none" strokeWidth="2">
                <path
                  d="M3 12h3l2.5-6 3 12 3-8 2 2h5"
                  stroke="currentColor"
                  strokeLinecap="round"
                  strokeLinejoin="round"
                />
              </svg>
            </div>
            <div>
              <h1 className="text-lg font-semibold tracking-tight text-slate-100">
                TriageGraph
                <span className="ml-2 font-mono text-[11px] font-normal text-slate-500">
                  langgraph · fastapi · sse
                </span>
              </h1>
              <p className="text-xs text-slate-500">
                Production incident → reviewed root cause analysis in one agentic run
              </p>
            </div>
          </div>

          <div className="flex flex-wrap items-center gap-2">
            {health && (
              <>
                <Badge tone={health.llm_enabled ? "emerald" : "slate"}>
                  {health.llm_enabled ? `llm ${health.llm_model}` : "heuristic mode"}
                </Badge>
                <Badge tone={health.github_write_enabled ? "emerald" : "amber"}>
                  {health.github_write_enabled ? "github write" : "dry-run"}
                </Badge>
                <Badge tone="slate">
                  {health.memory_backend} · {health.memory_incidents} kept
                </Badge>
              </>
            )}
            {incidentId && (
              <Badge tone="sky">
                <span className="font-mono normal-case">{incidentId}</span>
              </Badge>
            )}
            <StatusPill status={status} />
          </div>
        </header>

        <main className="mt-6 grid gap-4 xl:grid-cols-[minmax(0,470px)_minmax(0,1fr)]">
          <div className="space-y-4">
            <IncidentInput onSubmit={start} busy={busy || live} error={null} />
            <LiveTrace
              events={events}
              active={live}
              status={streamStatus === "open" ? status : streamStatus}
            />
          </div>
          <div className="min-w-0">
            <RcaReportCard
              state={incidentState}
              pending={pending}
              submitting={submitting}
              error={error}
              onDecision={decide}
            />
          </div>
        </main>

        <footer className="mt-6 flex flex-wrap items-center justify-between gap-2 text-[11px] text-slate-600">
          <span>
            7-node LangGraph workflow: parse → github ⟂ memory → analyze → plan → human approval →
            action
          </span>
          <span className="font-mono">
            human-in-the-loop · nothing executes before you approve
          </span>
        </footer>
      </div>
    </div>
  );
}
