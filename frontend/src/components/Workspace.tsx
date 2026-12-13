import {
  ArrowUp,
  CircleDollarSign,
  Database,
  FlaskConical,
  Gauge,
  Layers,
  Lock,
  Search,
  Sparkles,
  TrendingDown,
} from "lucide-react";
import { KeyboardEvent, useEffect, useRef, useState } from "react";
import { ActiveAnalysis, AppInfo, Scenario } from "../api";
import { constraintChips, int } from "../format";
import { cx } from "./ui";

export const EXAMPLES = [
  {
    icon: TrendingDown,
    kind: "Recommendation",
    text: "Find the cheapest Llama-3.1-8B chat-medium deployment with at least 5 requests/s and P99 TTFT under 200 ms.",
  },
  {
    icon: Search,
    kind: "Lookup",
    text: "Show the three highest-throughput Llama-3.1-8B chat-short runs on a single H100.",
  },
  {
    icon: Layers,
    kind: "Group summary",
    text: "How many recorded and validated runs does each workload profile have?",
  },
  {
    icon: CircleDollarSign,
    kind: "Cost",
    text: "What would run 89d871970999 cost per month at full utilization?",
  },
];

const CAPABILITIES = [
  { icon: Gauge, title: "Shortlist under constraints", text: "Rank measured configurations by throughput or hourly cost within latency and GPU limits." },
  { icon: Search, title: "Inspect recorded runs", text: "Look up P99 TTFT, TPOT, ITL and end-to-end latency with quality flags." },
  { icon: CircleDollarSign, title: "Estimate cost", text: "Hourly, monthly and unit costs from a sourced price snapshot, with coverage gaps stated." },
];

export function scenarioBlocked(s: Scenario, active: ActiveAnalysis | null): string | null {
  if (s.requires === "active_analysis" && !active) return "Run a recommendation first";
  if (s.requires === "active_selection" && !active?.selection.length) return "Needs a selected run from a recommendation";
  return null;
}

export function EmptyState({
  info,
  disabled,
  onAsk,
  onScenario,
}: {
  info: AppInfo | null;
  disabled: boolean;
  onAsk: (text: string) => void;
  onScenario: (s: Scenario) => void;
}) {
  const scripted = info?.provider.mode === "scripted";
  const d = info?.dataset;
  return (
    <div className="mx-auto w-full max-w-3xl px-4 pb-10 pt-10 sm:px-6 sm:pt-16">
      <div className="flex size-10 items-center justify-center rounded-xl bg-indigo-50 text-indigo-700 ring-1 ring-indigo-600/10">
        <Sparkles className="size-5" aria-hidden />
      </div>
      <h1 className="mt-5 text-2xl font-semibold tracking-tight text-zinc-900">Which inference deployment should you test next?</h1>
      <p className="mt-2 max-w-2xl text-[15px] leading-relaxed text-zinc-600">
        Infera answers from measured AgentPerfBench trace-replay runs
        {d ? (
          <>
            {" "}
            — <span className="tabular-nums">{int(d.total_runs)}</span> recorded runs across {d.models} models, {d.hardware} hardware
            configurations and {d.profiles} workload profiles
          </>
        ) : null}
        . Every number in an answer comes from an analytical tool result, with run IDs and quality caveats.
      </p>

      <ul className="mt-8 hidden gap-3 sm:grid sm:grid-cols-3">
        {CAPABILITIES.map(({ icon: Icon, title, text }) => (
          <li key={title} className="rounded-xl border border-zinc-200 bg-white p-4">
            <Icon className="size-4 text-indigo-600" aria-hidden />
            <p className="mt-2.5 text-sm font-medium text-zinc-900">{title}</p>
            <p className="mt-1 text-sm leading-snug text-zinc-600">{text}</p>
          </li>
        ))}
      </ul>

      {scripted ? (
        <section className="mt-9" aria-labelledby="scenarios-heading">
          <div className="flex items-center gap-2">
            <FlaskConical className="size-4 text-indigo-600" aria-hidden />
            <h2 id="scenarios-heading" className="text-sm font-semibold text-zinc-900">
              Scripted demo scenarios
            </h2>
          </div>
          <p className="mt-1 text-sm text-zinc-600">
            No language model is connected. Each scenario sends fixed tool calls through MCP and shows the real DuckDB results.
          </p>
          <ul className="mt-3 grid gap-2.5 sm:grid-cols-2">
            {info!.scenarios.map((s) => {
              const blocked = scenarioBlocked(s, null);
              return (
                <li key={s.name}>
                  <button
                    type="button"
                    disabled={disabled || Boolean(blocked)}
                    onClick={() => onScenario(s)}
                    className="h-full w-full rounded-xl border border-zinc-200 bg-white p-4 text-left hover:border-indigo-300 hover:bg-indigo-50/30 focus-visible:outline-2 focus-visible:outline-indigo-600 disabled:cursor-not-allowed disabled:bg-zinc-50 disabled:hover:border-zinc-200"
                  >
                    <span className="flex items-center gap-1.5 text-sm font-medium text-zinc-900">
                      {blocked && <Lock className="size-3.5 text-zinc-400" aria-hidden />}
                      {s.label}
                    </span>
                    <span className="mt-1 block text-sm leading-snug text-zinc-600">{s.prompt}</span>
                    {blocked && <span className="mt-1.5 block text-xs text-zinc-500">{blocked}</span>}
                  </button>
                </li>
              );
            })}
          </ul>
        </section>
      ) : (
        <section className="mt-9" aria-labelledby="examples-heading">
          <h2 id="examples-heading" className="text-sm font-semibold text-zinc-900">
            Try a question
          </h2>
          <ul className="mt-3 grid gap-2.5 sm:grid-cols-2">
            {EXAMPLES.map(({ icon: Icon, kind, text }) => (
              <li key={kind}>
                <button
                  type="button"
                  disabled={disabled}
                  onClick={() => onAsk(text)}
                  className="h-full w-full rounded-xl border border-zinc-200 bg-white p-4 text-left hover:border-indigo-300 hover:bg-indigo-50/30 focus-visible:outline-2 focus-visible:outline-indigo-600 disabled:cursor-not-allowed disabled:opacity-60"
                >
                  <span className="flex items-center gap-1.5 text-xs font-medium text-zinc-500">
                    <Icon className="size-3.5" aria-hidden /> {kind}
                  </span>
                  <span className="mt-1.5 block text-sm leading-snug text-zinc-800">{text}</span>
                </button>
              </li>
            ))}
          </ul>
        </section>
      )}
      <p className="mt-8 flex items-center gap-1.5 text-xs text-zinc-500">
        <Database className="size-3.5" aria-hidden />
        Benchmark throughput is a recorded measurement, not a production capacity guarantee.
      </p>
    </div>
  );
}

export function ActiveAnalysisBar({ active }: { active: ActiveAnalysis }) {
  const chips = constraintChips(active.constraints);
  const selected = active.selection[0];
  return (
    <div className="flex min-w-0 items-center gap-2 overflow-x-auto text-xs text-zinc-600" aria-label="Active analysis">
      <span className="shrink-0 font-medium text-zinc-700">Active analysis</span>
      {chips.slice(0, 6).map((c) => (
        <span key={c} className="shrink-0 rounded border border-zinc-200 bg-white px-1.5 py-0.5">
          {c}
        </span>
      ))}
      <span className="shrink-0 text-zinc-500">
        {selected ? `· selected ${selected.hardware} (${selected.run_id})` : "· no qualifying selection"}
      </span>
    </div>
  );
}

export function Composer({
  info,
  disabled,
  disabledReason,
  pending,
  active,
  onSend,
  onScenario,
}: {
  info: AppInfo | null;
  disabled: boolean;
  disabledReason: string | null;
  pending: boolean;
  active: ActiveAnalysis | null;
  onSend: (text: string) => void;
  onScenario: (s: Scenario) => void;
}) {
  const [text, setText] = useState("");
  const ref = useRef<HTMLTextAreaElement>(null);
  const scripted = info?.provider.mode === "scripted";
  const freeTextDisabled = disabled || scripted || !info;

  useEffect(() => {
    const el = ref.current;
    if (!el) return;
    el.style.height = "auto";
    el.style.height = `${Math.min(el.scrollHeight, 200)}px`;
  }, [text]);

  useEffect(() => {
    if (!pending && !freeTextDisabled) ref.current?.focus();
  }, [pending, freeTextDisabled]);

  const submit = () => {
    const value = text.trim();
    if (!value || pending || freeTextDisabled) return;
    onSend(value);
    setText("");
  };

  const onKey = (e: KeyboardEvent<HTMLTextAreaElement>) => {
    if (e.key === "Enter" && !e.shiftKey && !e.nativeEvent.isComposing) {
      e.preventDefault();
      submit();
    }
  };

  return (
    <div className="mx-auto w-full max-w-3xl px-4 pb-4 sm:px-6">
      {active && (
        <div className="mb-2 hidden sm:block">
          <ActiveAnalysisBar active={active} />
        </div>
      )}
      {scripted && info && (
        <div className="-mx-1 mb-2 flex gap-1.5 overflow-x-auto px-1 pb-0.5 sm:flex-wrap" role="group" aria-label="Scripted scenarios">
          {info.scenarios.map((s) => {
            const blocked = scenarioBlocked(s, active);
            return (
              <button
                key={s.name}
                type="button"
                disabled={disabled || pending || Boolean(blocked)}
                onClick={() => onScenario(s)}
                title={blocked ?? s.prompt}
                className="inline-flex shrink-0 items-center gap-1.5 rounded-full border border-zinc-200 bg-white px-3 py-1.5 text-xs font-medium text-zinc-700 hover:border-indigo-300 hover:text-indigo-800 focus-visible:outline-2 focus-visible:outline-indigo-600 disabled:cursor-not-allowed disabled:text-zinc-400 disabled:hover:border-zinc-200"
              >
                {blocked && <Lock className="size-3" aria-hidden />}
                {s.label}
              </button>
            );
          })}
        </div>
      )}
      <form
        onSubmit={(e) => {
          e.preventDefault();
          submit();
        }}
        className={cx(
          "flex items-end gap-2 rounded-2xl border bg-white p-2 pl-4 shadow-sm transition-colors",
          freeTextDisabled ? "border-zinc-200 bg-zinc-50" : "border-zinc-300 focus-within:border-indigo-500 focus-within:ring-2 focus-within:ring-indigo-500/15",
        )}
      >
        <label htmlFor="composer" className="sr-only">
          Ask about inference deployments
        </label>
        <textarea
          id="composer"
          ref={ref}
          rows={1}
          value={text}
          onChange={(e) => setText(e.target.value)}
          onKeyDown={onKey}
          disabled={freeTextDisabled}
          maxLength={4000}
          placeholder={
            disabledReason ??
            (scripted
              ? "Free-text questions need a live model provider. Use the scenarios above."
              : "Ask about throughput, latency, cost or coverage…")
          }
          className="max-h-[200px] min-h-[24px] flex-1 resize-none self-center bg-transparent py-1.5 text-[15px] leading-6 text-zinc-900 placeholder:text-zinc-400 focus:outline-none disabled:cursor-not-allowed"
        />
        <button
          type="submit"
          disabled={freeTextDisabled || pending || !text.trim()}
          aria-label="Send"
          className="flex size-9 shrink-0 items-center justify-center rounded-xl bg-indigo-700 text-white hover:bg-indigo-800 focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-indigo-600 disabled:bg-zinc-200 disabled:text-zinc-400"
        >
          <ArrowUp className="size-4" aria-hidden />
        </button>
      </form>
      <p className="mt-2 px-1 text-center text-[11px] text-zinc-400">
        {scripted ? "Scripted demo mode: fixed tool calls, real benchmark results." : "Enter to send · Shift+Enter for a new line · Answers cite recorded runs, not production guarantees."}
      </p>
    </div>
  );
}
