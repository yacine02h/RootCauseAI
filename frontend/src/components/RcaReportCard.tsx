import { useState } from "react";

import type { ApprovalPayload, Decision, IncidentState, RcaReport, Severity } from "../types/incident";
import {
  Badge,
  Card,
  Chip,
  CodeBlock,
  ConfidenceBar,
  DiffBlock,
  ErrorNote,
  Section,
  Spinner,
} from "./ui";
import type { Tone } from "./ui";

const SEVERITY_TONE: Record<Severity, Tone> = {
  critical: "rose",
  high: "amber",
  medium: "sky",
  low: "slate",
};

const RISK_TONE: Record<string, Tone> = { high: "rose", medium: "amber", low: "emerald" };

const EVIDENCE_TONE: Record<string, Tone> = {
  commit: "violet",
  memory: "sky",
  code: "emerald",
  log: "slate",
};

function SeverityBadge({ severity }: { severity: Severity }) {
  return <Badge tone={SEVERITY_TONE[severity] ?? "slate"}>{severity}</Badge>;
}

function RcaBody({ rca, state }: { rca: RcaReport; state: IncidentState }) {
  const previous = rca.previous_incident;
  return (
    <>
      <Section title="Root cause">
        <p className="whitespace-pre-line text-[13px] leading-relaxed text-slate-300">
          {rca.root_cause}
        </p>
      </Section>

      {rca.contributing_factors?.length > 0 && (
        <Section title="Contributing factors">
          <ul className="space-y-1">
            {rca.contributing_factors.map((factor, index) => (
              <li key={index} className="flex gap-2 text-[12px] leading-relaxed text-slate-400">
                <span className="mt-1.5 h-1 w-1 shrink-0 rounded-full bg-slate-600" />
                <span>{factor}</span>
              </li>
            ))}
          </ul>
        </Section>
      )}

      <Section title="Evidence">
        <ul className="space-y-2">
          {rca.evidence?.map((item, index) => (
            <li key={index} className="rounded-lg border border-slate-800/70 bg-slate-950/60 p-2.5">
              <div className="flex flex-wrap items-center gap-2">
                <Badge tone={EVIDENCE_TONE[item.source] ?? "slate"}>{item.source}</Badge>
                {item.url ? (
                  <a
                    href={item.url}
                    target="_blank"
                    rel="noreferrer"
                    className="min-w-0 truncate font-mono text-[11px] text-sky-300 underline decoration-sky-500/40 hover:decoration-sky-300"
                  >
                    {item.label}
                  </a>
                ) : (
                  <span className="min-w-0 break-words font-mono text-[11px] text-slate-300">
                    {item.label}
                  </span>
                )}
              </div>
              {item.detail && (
                <p className="mt-1 break-words font-mono text-[11px] leading-relaxed text-slate-500">
                  {item.detail}
                </p>
              )}
            </li>
          ))}
        </ul>
      </Section>

      {previous && (
        <Section
          title="Recurring incident"
          right={<Badge tone="amber">seen before · {previous.score}</Badge>}
        >
          <div className="rounded-lg border border-amber-500/25 bg-amber-500/5 p-2.5">
            <p className="text-[12px] font-medium text-amber-200">
              {previous.id} — {previous.summary}
            </p>
            {previous.resolution && (
              <p className="mt-1.5 text-[12px] leading-relaxed text-slate-400">
                <span className="text-slate-500">Resolved before by: </span>
                {previous.resolution}
              </p>
            )}
            {previous.resolved_in && (
              <p className="mt-1 font-mono text-[11px] text-slate-500">{previous.resolved_in}</p>
            )}
          </div>
        </Section>
      )}
      {state.git?.suspect && (
        <Section
          title="Suspect commit"
          right={
            state.git.suspect.touches_failing_line ? (
              <Badge tone="rose">touches the failing line</Badge>
            ) : undefined
          }
        >
          <div className="rounded-lg border border-slate-800/70 bg-slate-950/60 p-2.5">
            <p className="text-[12px] text-slate-300">{state.git.suspect.message}</p>
            <div className="mt-1.5 flex flex-wrap items-center gap-2">
              <Chip>{state.git.suspect.sha.slice(0, 7)}</Chip>
              <Chip>{state.git.suspect.author}</Chip>
              <Chip>{state.git.suspect.date ? state.git.suspect.date.slice(0, 10) : "date unknown"}</Chip>
              {typeof state.git.suspect.days_before_incident === "number" && (
                <Chip>{state.git.suspect.days_before_incident}d before</Chip>
              )}
              <Chip>
                +{state.git.suspect.additions ?? 0}/-{state.git.suspect.deletions ?? 0}
              </Chip>
              {state.git.suspect.html_url && (
                <a
                  href={state.git.suspect.html_url}
                  target="_blank"
                  rel="noreferrer"
                  className="font-mono text-[11px] text-sky-300 underline decoration-sky-500/40"
                >
                  view on GitHub ↗
                </a>
              )}
            </div>
            {state.git.suspect.files?.map((file, index) =>
              file.patch ? (
                <details key={index} className="mt-2">
                  <summary className="cursor-pointer font-mono text-[11px] text-slate-500 hover:text-slate-300">
                    diff · {file.filename}
                  </summary>
                  <div className="mt-1.5">
                    <DiffBlock diff={file.patch} />
                  </div>
                </details>
              ) : null,
            )}
          </div>
        </Section>
      )}

      {state.git?.code?.excerpt && (
        <Section title="Code context" right={<Chip>{state.git.code.path}</Chip>}>
          <CodeBlock>{state.git.code.excerpt}</CodeBlock>
        </Section>
      )}

      {state.memory?.length > 0 && (
        <Section title="Similar incidents in memory">
          <ul className="space-y-1">
            {state.memory.slice(0, 3).map((hit, index) => (
              <li key={index} className="flex items-baseline gap-2 text-[12px] text-slate-400">
                <Chip>{hit.id}</Chip>
                <span className="min-w-0 flex-1">{hit.summary}</span>
                <span className="font-mono text-[11px] text-slate-600">{hit.score}</span>
              </li>
            ))}
          </ul>
        </Section>
      )}
    </>
  );
}

function PlanSection({ state, plan }: { state: IncidentState; plan: NonNullable<IncidentState["plan"]> }) {
  return (
    <>
      <Section
        title={`Remediation plan · revision ${plan.revision}`}
        right={
          <div className="flex items-center gap-1.5">
            <Badge tone={RISK_TONE[plan.risk] ?? "slate"}>risk {plan.risk}</Badge>
            <Chip>{plan.generated_by}</Chip>
          </div>
        }
      >
        <p className="mb-2 text-[12px] text-slate-400">{plan.summary}</p>
        <ol className="space-y-2">
          {plan.steps.map((step) => (
            <li key={step.order} className="rounded-lg border border-slate-800/70 bg-slate-950/60 p-2.5">
              <div className="flex items-start gap-2">
                <span className="mt-0.5 flex h-5 w-5 shrink-0 items-center justify-center rounded-md border border-slate-700 bg-slate-900 font-mono text-[10px] text-slate-400">
                  {step.order}
                </span>
                <div className="min-w-0">
                  <p className="text-[12px] font-medium text-slate-200">{step.title}</p>
                  <p className="mt-0.5 break-words text-[12px] leading-relaxed text-slate-500">
                    {step.detail}
                  </p>
                  <div className="mt-1.5 flex gap-1.5">
                    <Chip>{step.owner}</Chip>
                    {step.effort && <Chip>{step.effort}</Chip>}
                  </div>
                </div>
              </div>
            </li>
          ))}
        </ol>
      </Section>

      {plan.patch && (
        <Section title="Draft patch" right={<Chip>{plan.patch.file}</Chip>}>
          <p className="mb-2 text-[12px] text-slate-400">{plan.patch.summary}</p>
          {plan.patch.diff ? <DiffBlock diff={plan.patch.diff} /> : null}
          {plan.patch.note && (
            <p className="mt-2 text-[11px] italic leading-relaxed text-slate-500">{plan.patch.note}</p>
          )}
        </Section>
      )}

      <Section title="Verification & rollback">
        <ul className="space-y-1">
          {plan.verification.map((item, index) => (
            <li key={index} className="flex gap-2 text-[12px] leading-relaxed text-slate-400">
              <span className="mt-1.5 h-1 w-1 shrink-0 rounded-full bg-emerald-500/70" />
              <span>{item}</span>
            </li>
          ))}
        </ul>
        <p className="mt-2 rounded-lg border border-slate-800/70 bg-slate-950/60 p-2.5 text-[12px] leading-relaxed text-slate-400">
          <span className="text-slate-500">Rollback: </span>
          {plan.rollback}
        </p>
        {state.approval?.feedback && (
          <p className="mt-2 text-[11px] text-slate-500">
            Reviewer note: <span className="text-slate-400">{state.approval.feedback}</span>
          </p>
        )}
      </Section>
    </>
  );
}
function ApprovalPanel({
  pending,
  submitting,
  onDecision,
}: {
  pending: ApprovalPayload;
  submitting: boolean;
  onDecision: (decision: Decision, feedback?: string) => void;
}) {
  const [feedback, setFeedback] = useState("");
  const [localError, setLocalError] = useState<string | null>(null);

  const check = (): boolean => {
    if (feedback.trim().length < 5) {
      setLocalError("Describe what should change before re-running the planner.");
      return false;
    }
    setLocalError(null);
    return true;
  };

  return (
    <Section
      title="Human approval required"
      right={<Badge tone="amber">graph paused · revision {pending.revision}</Badge>}
    >
      <p className="mb-2 text-[12px] leading-relaxed text-slate-400">{pending.question}</p>
      <p className="mb-3 text-[11px] leading-relaxed text-slate-600">
        Nothing has been executed yet. Approving runs the action node (opens a GitHub issue when
        <span className="font-mono"> GITHUB_TOKEN </span> is configured, and always writes the RCA report).
      </p>

      <textarea
        value={feedback}
        onChange={(event) => setFeedback(event.target.value)}
        disabled={submitting}
        placeholder="Optional feedback — e.g. 'verify the DNS change before reverting, and add a rollback drill'"
        className="mb-3 h-20 w-full resize-y rounded-lg border border-slate-800 bg-slate-950/80 p-2.5 text-[12px] text-slate-300 outline-none placeholder:text-slate-700 focus:border-amber-500/50 disabled:opacity-60"
      />

      {(localError ?? null) && <div className="mb-3"><ErrorNote>{localError}</ErrorNote></div>}

      <div className="flex flex-wrap gap-2">
        <button
          type="button"
          disabled={submitting}
          onClick={() => onDecision("approve")}
          className="flex items-center gap-2 rounded-lg border border-emerald-500/40 bg-emerald-500/15 px-3.5 py-2 text-xs font-semibold text-emerald-200 transition-colors hover:bg-emerald-500/25 disabled:cursor-not-allowed disabled:opacity-50"
        >
          {submitting ? <Spinner /> : "✓"} Approve &amp; execute
        </button>
        <button
          type="button"
          disabled={submitting}
          onClick={() => check() && onDecision("edit", feedback)}
          className="flex items-center gap-2 rounded-lg border border-amber-500/40 bg-amber-500/10 px-3.5 py-2 text-xs font-semibold text-amber-200 transition-colors hover:bg-amber-500/20 disabled:cursor-not-allowed disabled:opacity-50"
        >
          ✎ Request changes
        </button>
        <button
          type="button"
          disabled={submitting}
          onClick={() => check() && onDecision("reject", feedback)}
          className="flex items-center gap-2 rounded-lg border border-rose-500/40 bg-rose-500/10 px-3.5 py-2 text-xs font-semibold text-rose-200 transition-colors hover:bg-rose-500/20 disabled:cursor-not-allowed disabled:opacity-50"
        >
          ✕ Reject
        </button>
      </div>
    </Section>
  );
}

function ActionSection({ action }: { action: NonNullable<IncidentState["action"]> }) {
  return (
    <Section
      title="Executed action"
      right={<Badge tone={action.dry_run ? "amber" : "emerald"}>{action.dry_run ? "dry run" : "issue opened"}</Badge>}
    >
      {action.dry_run ? (
        <p className="mb-2 rounded-lg border border-amber-500/25 bg-amber-500/5 p-2.5 text-[12px] leading-relaxed text-amber-200/90">
          No GitHub write happened — <span className="font-mono">GITHUB_TOKEN</span> is not configured.
          This issue would have been created: <span className="text-amber-100">{action.issue.title}</span>
        </p>
      ) : (
        <p className="mb-2 text-[12px] text-slate-300">
          <a
            href={action.issue.html_url ?? "#"}
            target="_blank"
            rel="noreferrer"
            className="text-sky-300 underline decoration-sky-500/40"
          >
            GitHub issue #{action.issue.number} ↗
          </a>
        </p>
      )}
      <div className="flex flex-wrap gap-1.5">
        {action.issue.labels?.map((label) => (
          <Chip key={label}>{label}</Chip>
        ))}
        {action.memory_id && <Chip>memory · {action.memory_id}</Chip>}
      </div>
      <p className="mt-2 break-all font-mono text-[11px] text-slate-600">{action.report_path}</p>
      {action.error && <div className="mt-2"><ErrorNote>{action.error}</ErrorNote></div>}
    </Section>
  );
}
interface Props {
  state: IncidentState | null;
  pending: ApprovalPayload | null;
  submitting: boolean;
  error: string | null;
  onDecision: (decision: Decision, feedback?: string) => void;
}

export default function RcaReportCard({ state, pending, submitting, error, onDecision }: Props) {
  const rca = state?.rca ?? null;
  const plan = state?.plan ?? null;
  const parsed = state?.parsed ?? null;

  if (!rca) {
    return (
      <Card title="Root cause analysis" subtitle="Awaiting the first analysis pass">
        <div className="flex flex-col items-center gap-3 px-4 py-16 text-center">
          <div className="relative flex h-9 w-9 items-center justify-center rounded-full border border-emerald-500/40 bg-emerald-500/10 text-emerald-300">
            <span className="ping-soft absolute inset-0 rounded-full" />
            <span className="relative font-mono text-xs">RCA</span>
          </div>
          <p className="max-w-xs text-xs leading-relaxed text-slate-500">
            The report appears here as soon as the analyzer has correlated the log, the recent
            commits and the incident memory.
          </p>
          {error && <div className="w-full max-w-sm"><ErrorNote>{error}</ErrorNote></div>}
        </div>
      </Card>
    );
  }

  const generatedBy = rca.generated_by === "llm" ? "model reasoning" : "deterministic heuristics";

  return (
    <Card
      title="Root cause analysis"
      subtitle={rca.summary}
      right={
        <div className="flex flex-wrap items-center justify-end gap-1.5">
          <SeverityBadge severity={rca.severity} />
          {rca.is_recurring && <Badge tone="amber">recurring</Badge>}
        </div>
      }
    >
      <div className="flex flex-wrap items-center gap-3 border-b border-slate-800/60 px-4 py-2.5">
        <ConfidenceBar value={rca.confidence} />
        <Chip>{rca.category}</Chip>
        <Chip>{rca.generated_by === "llm" ? "llm" : "heuristic"}</Chip>
        {parsed && (
          <Chip>
            {parsed.exception_type} @ {parsed.file || "unknown"}:{parsed.line ?? "?"}
          </Chip>
        )}
        <span className="text-[11px] text-slate-600">from {generatedBy}</span>
      </div>

      {state && <RcaBody rca={rca} state={state} />}
      {state && plan && <PlanSection state={state} plan={plan} />}

      {pending ? (
        <ApprovalPanel
          key={pending.request_id}
          pending={pending}
          submitting={submitting}
          onDecision={onDecision}
        />
      ) : state?.action ? (
        <ActionSection action={state.action} />
      ) : state?.approval ? (
        <Section title="Human approval">
          <p className="text-[12px] text-slate-400">
            Revision {state.approval.revision} — decision{" "}
            <span className="font-semibold text-slate-200">{state.approval.decision}</span> at{" "}
            {state.approval.decided_at}.
          </p>
          {state.approval.history && state.approval.history.length > 1 && (
            <div className="mt-2 flex flex-wrap gap-1.5">
              {state.approval.history.map((entry, index) => (
                <Chip key={index}>
                  {entry.decision} · rev {entry.revision}
                </Chip>
              ))}
            </div>
          )}
        </Section>
      ) : null}
    </Card>
  );
}
