import type { ReactNode } from "react";

export type Tone = "emerald" | "amber" | "rose" | "sky" | "slate" | "violet";

const TONE_CLASSES: Record<Tone, string> = {
  emerald: "border-emerald-500/30 bg-emerald-500/10 text-emerald-300",
  amber: "border-amber-500/30 bg-amber-500/10 text-amber-300",
  rose: "border-rose-500/30 bg-rose-500/10 text-rose-300",
  sky: "border-sky-500/30 bg-sky-500/10 text-sky-300",
  slate: "border-slate-600/40 bg-slate-800/60 text-slate-300",
  violet: "border-violet-500/30 bg-violet-500/10 text-violet-300",
};

export function Badge({ tone, children }: { tone: Tone; children: ReactNode }) {
  return (
    <span
      className={`inline-flex items-center gap-1 rounded-md border px-2 py-0.5 text-[11px] font-semibold uppercase tracking-wide ${TONE_CLASSES[tone]}`}
    >
      {children}
    </span>
  );
}

export function Chip({ children }: { children: ReactNode }) {
  return (
    <span className="inline-flex items-center rounded border border-slate-700/70 bg-slate-900/80 px-1.5 py-0.5 font-mono text-[11px] text-slate-400">
      {children}
    </span>
  );
}

export function Card({
  title,
  subtitle,
  right,
  children,
  className = "",
}: {
  title?: ReactNode;
  subtitle?: ReactNode;
  right?: ReactNode;
  children: ReactNode;
  className?: string;
}) {
  return (
    <section
      className={`rounded-xl border border-slate-800/80 bg-slate-950/70 shadow-[0_0_0_1px_rgba(15,23,42,0.6)] backdrop-blur-sm ${className}`}
    >
      {(title || right) && (
        <header className="flex items-start justify-between gap-3 border-b border-slate-800/70 px-4 py-3">
          <div className="min-w-0">
            {title && (
              <h2 className="truncate text-sm font-semibold tracking-wide text-slate-200">{title}</h2>
            )}
            {subtitle && <p className="mt-0.5 truncate text-xs text-slate-500">{subtitle}</p>}
          </div>
          {right && <div className="shrink-0">{right}</div>}
        </header>
      )}
      {children}
    </section>
  );
}

export function Section({
  title,
  right,
  children,
}: {
  title: string;
  right?: ReactNode;
  children: ReactNode;
}) {
  return (
    <div className="border-t border-slate-800/60 px-4 py-3 first:border-t-0">
      <div className="mb-2 flex items-center justify-between gap-2">
        <h3 className="text-[11px] font-semibold uppercase tracking-[0.14em] text-slate-500">{title}</h3>
        {right}
      </div>
      {children}
    </div>
  );
}

export function Spinner({ className = "h-3.5 w-3.5" }: { className?: string }) {
  return (
    <svg className={`animate-spin ${className}`} viewBox="0 0 24 24" fill="none" aria-hidden="true">
      <circle cx="12" cy="12" r="10" stroke="currentColor" strokeWidth="3" className="opacity-20" />
      <path
        d="M12 2a10 10 0 0 1 10 10"
        stroke="currentColor"
        strokeWidth="3"
        strokeLinecap="round"
      />
    </svg>
  );
}

export function ConfidenceBar({ value }: { value: number }) {
  const pct = Math.max(0, Math.min(1, value)) * 100;
  const tone = pct >= 70 ? "bg-emerald-400" : pct >= 45 ? "bg-amber-400" : "bg-rose-400";
  return (
    <div className="flex items-center gap-2">
      <div className="h-1.5 w-24 overflow-hidden rounded-full bg-slate-800">
        <div className={`h-full rounded-full ${tone}`} style={{ width: `${pct}%` }} />
      </div>
      <span className="font-mono text-[11px] text-slate-400">{pct.toFixed(0)}%</span>
    </div>
  );
}

export function CodeBlock({ children, tone = "slate" }: { children: string; tone?: "slate" | "rose" }) {
  const colors = tone === "rose" ? "border-rose-500/30 bg-rose-950/20 text-rose-200" : "border-slate-800 bg-slate-950 text-slate-300";
  return (
    <pre
      className={`overflow-x-auto rounded-lg border p-2.5 font-mono text-[11px] leading-relaxed ${colors}`}
    >
      {children}
    </pre>
  );
}

/** Renders a unified diff with +/- line colouring. */
export function DiffBlock({ diff }: { diff: string }) {
  return (
    <pre className="overflow-x-auto rounded-lg border border-slate-800 bg-slate-950 p-2.5 font-mono text-[11px] leading-relaxed">
      {diff.split("\n").map((line, index) => {
        const tone = line.startsWith("+")
          ? "text-emerald-300"
          : line.startsWith("-")
            ? "text-rose-300"
            : line.startsWith("@@")
              ? "text-sky-300"
              : "text-slate-400";
        return (
          <div key={index} className={tone}>
            {line || " "}
          </div>
        );
      })}
    </pre>
  );
}

export function ErrorNote({ children }: { children: ReactNode }) {
  return (
    <p className="rounded-lg border border-rose-500/40 bg-rose-950/30 px-3 py-2 text-xs text-rose-200">
      {children}
    </p>
  );
}
