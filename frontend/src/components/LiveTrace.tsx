import { useEffect, useMemo, useRef } from "react";

import type { TraceEvent } from "../types/incident";
import { Card, Spinner } from "./ui";

const NODE_ORDER: { id: string; label: string }[] = [
  { id: "parse_logs", label: "Parse" },
  { id: "inspect_git", label: "GitHub" },
  { id: "search_memory", label: "Memory" },
  { id: "analyze_root_cause", label: "Analyze" },
  { id: "plan_remediation", label: "Plan" },
  { id: "human_approval", label: "Approval" },
  { id: "execute_action", label: "Action" },
];

const NODE_LABEL: Record<string, string> = Object.fromEntries(
  NODE_ORDER.map((node) => [node.id, node.label]),
);

type NodeState = "idle" | "active" | "done";

function nodeStates(events: TraceEvent[]): Record<string, NodeState> {
  const started: Record<string, number> = {};
  const finished: Record<string, number> = {};
  for (const event of events) {
    const node = event.node ?? "";
    if (!node) continue;
    // `approval_required` / `approval_received` bracket the paused node.
    if (event.type === "node_started" || event.type === "approval_required") {
      started[node] = (started[node] ?? 0) + 1;
    }
    if (event.type === "node_finished" || event.type === "approval_received") {
      finished[node] = (finished[node] ?? 0) + 1;
    }
  }
  const states: Record<string, NodeState> = {};
  for (const node of NODE_ORDER) {
    const s = started[node.id] ?? 0;
    const f = finished[node.id] ?? 0;
    states[node.id] = s === 0 ? "idle" : f >= s ? "done" : "active";
  }
  return states;
}

const GLYPH: Record<string, { glyph: string; className: string }> = {
  incident_created: { glyph: "●", className: "text-slate-400" },
  node_started: { glyph: "▶", className: "text-sky-400" },
  node_finished: { glyph: "✓", className: "text-emerald-400" },
  tool_call: { glyph: "→", className: "text-violet-300" },
  tool_result: { glyph: "←", className: "text-slate-400" },
  finding: { glyph: "✦", className: "text-amber-300" },
  approval_required: { glyph: "⏸", className: "text-amber-400" },
  approval_received: { glyph: "✓", className: "text-emerald-400" },
  incident_completed: { glyph: "⚑", className: "text-emerald-400" },
  incident_failed: { glyph: "✕", className: "text-rose-400" },
};

function shortTime(ts?: string | null): string {
  if (!ts) return "--:--:--";
  const slice = ts.includes("T") ? ts.slice(11, 19) : ts.slice(0, 8);
  return slice || "--:--:--";
}

function duration(ms?: number | null): string | null {
  if (ms === null || ms === undefined) return null;
  return ms >= 1000 ? `${(ms / 1000).toFixed(1)}s` : `${Math.round(ms)}ms`;
}

interface Props {
  events: TraceEvent[];
  active: boolean;
  status: string;
}

export default function LiveTrace({ events, active, status }: Props) {
  const scrollRef = useRef<HTMLDivElement | null>(null);
  const stickRef = useRef(true);
  const states = useMemo(() => nodeStates(events), [events]);

  useEffect(() => {
    const container = scrollRef.current;
    if (container && stickRef.current) {
      container.scrollTop = container.scrollHeight;
    }
  }, [events]);

  const onScroll = () => {
    const container = scrollRef.current;
    if (!container) return;
    const distance = container.scrollHeight - container.scrollTop - container.clientHeight;
    stickRef.current = distance < 80;
  };

  return (
    <Card
      title="Live trace"
      subtitle={`${events.length} event${events.length === 1 ? "" : "s"} streamed over SSE`}
      right={
        active ? (
          <span className="flex items-center gap-1.5 text-[11px] text-sky-300">
            <Spinner /> {status || "running"}
          </span>
        ) : (
          <span className="font-mono text-[11px] text-slate-500">{status || "idle"}</span>
        )
      }
    >
      <div className="flex flex-wrap items-center gap-1.5 border-b border-slate-800/60 px-4 py-2.5">
        {NODE_ORDER.map((node, index) => {
          const state = states[node.id] ?? "idle";
          const tone =
            state === "done"
              ? "border-emerald-500/40 bg-emerald-500/10 text-emerald-300"
              : state === "active"
                ? "border-sky-500/50 bg-sky-500/10 text-sky-200"
                : "border-slate-800 bg-slate-900/60 text-slate-500";
          return (
            <div key={node.id} className="flex items-center gap-1.5">
              <span
                className={`rounded-md border px-2 py-1 text-[11px] font-medium transition-colors ${tone}`}
              >
                {node.label}
              </span>
              {index < NODE_ORDER.length - 1 && <span className="text-slate-700">·</span>}
            </div>
          );
        })}
      </div>

      <div
        ref={scrollRef}
        onScroll={onScroll}
        className="h-[340px] overflow-y-auto px-4 py-3 lg:h-[420px]"
      >
        {events.length === 0 ? (
          <p className="py-10 text-center text-xs text-slate-600">
            No trace yet — paste a stack trace and start an investigation.
          </p>
        ) : (
          <ul className="space-y-2">
            {events.map((event) => {
              const style = GLYPH[event.type] ?? { glyph: "•", className: "text-slate-500" };
              const label = event.node ? (NODE_LABEL[event.node] ?? event.node) : null;
              const took = duration(event.duration_ms);
              return (
                <li key={`${event.seq}-${event.type}`} className="trace-row flex gap-2.5">
                  <span className="mt-0.5 w-14 shrink-0 font-mono text-[10px] text-slate-600">
                    {shortTime(event.ts)}
                  </span>
                  <span className={`mt-0.5 shrink-0 font-mono text-xs ${style.className}`}>
                    {style.glyph}
                  </span>
                  <div className="min-w-0 flex-1">
                    <div className="flex flex-wrap items-center gap-2">
                      {label && (
                        <span className="rounded bg-slate-800/80 px-1.5 py-0.5 font-mono text-[10px] text-slate-400">
                          {label}
                        </span>
                      )}
                      <span className="text-xs font-medium text-slate-200">
                        {event.title ?? event.type}
                      </span>
                      {took && (
                        <span className="font-mono text-[10px] text-slate-500">{took}</span>
                      )}
                    </div>
                    {event.detail && (
                      <p className="mt-0.5 line-clamp-2 break-words font-mono text-[11px] leading-relaxed text-slate-500">
                        {event.detail}
                      </p>
                    )}
                  </div>
                </li>
              );
            })}
          </ul>
        )}
      </div>
    </Card>
  );
}
