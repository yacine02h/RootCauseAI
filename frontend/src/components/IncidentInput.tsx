import { useState } from "react";

import { SAMPLES } from "../lib/samples";
import type { TriageInput } from "../types/incident";
import { Card, ErrorNote, Spinner } from "./ui";

interface Props {
  onSubmit: (input: TriageInput) => void;
  busy: boolean;
  error: string | null;
  defaultRepo?: string;
}

export default function IncidentInput({ onSubmit, busy, error, defaultRepo = "" }: Props) {
  const [logText, setLogText] = useState(SAMPLES[0].log);
  const [repo, setRepo] = useState(defaultRepo);
  const [service, setService] = useState("");
  const [invalid, setInvalid] = useState<string | null>(null);

  const submit = () => {
    if (logText.trim().length < 10) {
      setInvalid("Paste at least a few lines of the stack trace or log.");
      return;
    }
    if (repo.trim() && !/^[A-Za-z0-9_.-]+\/[A-Za-z0-9_.-]+$/.test(repo.trim())) {
      setInvalid("Repository must look like `owner/name`.");
      return;
    }
    setInvalid(null);
    onSubmit({
      log_text: logText,
      repo: repo.trim() || null,
      service: service.trim() || null,
    });
  };

  return (
    <Card
      title="Incident input"
      subtitle="Paste the stack trace or the log excerpt from the failing service"
      right={
        <span className="font-mono text-[11px] text-slate-500">
          {logText.trim() ? `${logText.trim().length.toLocaleString()} chars` : "empty"}
        </span>
      }
    >
      <div className="space-y-3 p-4">
        <div className="flex flex-wrap gap-1.5">
          {SAMPLES.map((sample) => (
            <button
              key={sample.id}
              type="button"
              title={sample.hint}
              onClick={() => {
                setLogText(sample.log);
                setInvalid(null);
              }}
              className="rounded-md border border-slate-700/70 bg-slate-900/70 px-2 py-1 text-[11px] text-slate-400 transition-colors hover:border-emerald-500/40 hover:text-emerald-300"
            >
              {sample.label}
            </button>
          ))}
        </div>

        <textarea
          value={logText}
          onChange={(event) => setLogText(event.target.value)}
          spellCheck={false}
          placeholder={'Traceback (most recent call last):\n  File "/srv/app/...", line 63, in post\nConnectionError: Connection refused'}
          className="h-45 w-full resize-y rounded-lg border border-slate-800 bg-slate-950/80 p-3 font-mono text-[11px] leading-relaxed text-slate-300 outline-none transition-colors placeholder:text-slate-700 focus:border-emerald-500/50"
        />

        <div className="grid gap-3 sm:grid-cols-2">
          <label className="block">
            <span className="mb-1 block text-[11px] font-medium uppercase tracking-wide text-slate-500">
              GitHub repo
            </span>
            <input
              value={repo}
              onChange={(event) => setRepo(event.target.value)}
              placeholder="owner/name (optional)"
              spellCheck={false}
              className="w-full rounded-lg border border-slate-800 bg-slate-950/80 px-3 py-2 font-mono text-xs text-slate-300 outline-none placeholder:text-slate-700 focus:border-emerald-500/50"
            />
          </label>
          <label className="block">
            <span className="mb-1 block text-[11px] font-medium uppercase tracking-wide text-slate-500">
              Service
            </span>
            <input
              value={service}
              onChange={(event) => setService(event.target.value)}
              placeholder="auto-detected from the log"
              spellCheck={false}
              className="w-full rounded-lg border border-slate-800 bg-slate-950/80 px-3 py-2 font-mono text-xs text-slate-300 outline-none placeholder:text-slate-700 focus:border-emerald-500/50"
            />
          </label>
        </div>

        {(invalid || error) && <ErrorNote>{invalid ?? error}</ErrorNote>}

        <button
          type="button"
          onClick={submit}
          disabled={busy}
          className="flex w-full items-center justify-center gap-2 rounded-lg border border-emerald-500/40 bg-emerald-500/15 px-4 py-2.5 text-sm font-semibold text-emerald-200 transition-colors hover:bg-emerald-500/25 disabled:cursor-not-allowed disabled:border-slate-800 disabled:bg-slate-900 disabled:text-slate-600"
        >
          {busy ? (
            <>
              <Spinner className="h-4 w-4" /> Investigating…
            </>
          ) : (
            <>Run triage →</>
          )}
        </button>

        <p className="text-[11px] leading-relaxed text-slate-600">
          The agent parses the stack trace, inspects recent commits on GitHub, searches incident
          memory for a recurring signature, and drafts an RCA — then <span className="text-slate-400">pauses</span> so
          you can approve, reject or edit the plan before anything is executed.
        </p>
      </div>
    </Card>
  );
}
