import { AlertCircle, Database, FileSearch, Info, Loader2, RotateCcw, ShieldAlert, Wrench } from "lucide-react";
import { useEffect, useState } from "react";
import { ChatResponse, Evidence, ToolExecution } from "../api";
import { AGENT_STATUS, REASONS, TOOL_LABELS, UNVERIFIED, int, seconds } from "../format";
import { catalogIsSecondary, leadSentence, primaryEvidence } from "../selection";
import { Turn } from "../store";
import { CatalogView, EvidenceView, Funnel, StatusPill } from "./evidence";
import { Prose } from "./Prose";
import { Logo } from "./Sidebar";
import { Disclosure, Pill, RunId, cx } from "./ui";

const METADATA_LABELS: Record<string, string> = {
  raw_matching_records: "Recorded runs in scope",
  quality_excluded_records: "Excluded by quality policy",
  general_quality_eligible_records: "Pass quality policy",
  required_metric_excluded_records: "Missing a required metric",
  performance_qualified_records: "Meet all constraints",
  priced_qualifying_records: "Qualifying with a price",
  unpriced_qualifying_records: "Qualifying without a price",
  matched_records: "Matching runs",
  returned_records: "Returned",
  total_runs: "Recorded runs",
  summarized_records: "Runs summarized",
  metric_unavailable_records: "Missing this metric",
  group_count: "Groups",
  validated_runs: "Validated runs",
};

function runIds(item: Evidence): string[] {
  return item.rows.map((r) => r.run_id).filter((v): v is string => typeof v === "string");
}

function SupportingEvidence({ evidence }: { evidence: Evidence[] }) {
  const ids = [...new Set(evidence.flatMap(runIds))];
  return (
    <Disclosure
      title="Supporting evidence"
      icon={<FileSearch className="size-4 text-zinc-500" aria-hidden />}
      meta={`${evidence.length} tool result${evidence.length === 1 ? "" : "s"}${ids.length ? ` · ${ids.length} run ID${ids.length === 1 ? "" : "s"}` : ""}`}
    >
      <div className="space-y-4">
        {evidence.map((item) => {
          const counts = Object.entries(METADATA_LABELS).filter(([key]) => typeof item.metadata[key] === "number");
          const reason = typeof item.metadata.reason === "string" ? item.metadata.reason : null;
          return (
            <section key={item.tool_call_id} className="space-y-2.5 text-sm">
              <div className="flex flex-wrap items-center gap-2">
                <span className="font-medium text-zinc-900">{TOOL_LABELS[item.tool_name] ?? item.tool_name}</span>
                <code className="font-mono text-xs text-zinc-500">{item.tool_name}</code>
                <StatusPill status={item.status} />
              </div>
              {reason && <p className="text-zinc-600">{REASONS[reason] ?? reason}</p>}
              {item.tool_name === "recommend_deployment" ? (
                <Funnel metadata={item.metadata} />
              ) : (
                counts.length > 0 && (
                  <dl className="grid grid-cols-2 gap-x-6 gap-y-2 sm:grid-cols-4">
                    {counts.map(([key, label]) => (
                      <div key={key}>
                        <dt className="text-xs text-zinc-500">{label}</dt>
                        <dd className="font-medium tabular-nums text-zinc-900">{int(item.metadata[key])}</dd>
                      </div>
                    ))}
                  </dl>
                )
              )}
              {runIds(item).length > 0 && (
                <div>
                  <p className="text-xs text-zinc-500">Run IDs</p>
                  <ul className="mt-1 flex flex-wrap gap-x-3 gap-y-1">
                    {runIds(item).map((id) => (
                      <li key={id}>
                        <RunId id={id} />
                      </li>
                    ))}
                  </ul>
                </div>
              )}
              {item.assumptions.length > 0 && (
                <div>
                  <p className="text-xs text-zinc-500">Assumptions</p>
                  <ul className="mt-1 list-disc space-y-0.5 pl-5 text-zinc-700">
                    {item.assumptions.map((a) => (
                      <li key={a}>{a}</li>
                    ))}
                  </ul>
                </div>
              )}
              {typeof item.metadata.dataset_version === "string" && (
                <p className="text-xs text-zinc-500">Source: {item.metadata.dataset_version}</p>
              )}
            </section>
          );
        })}
      </div>
    </Disclosure>
  );
}

function ToolDetails({ tools, roundTripMs, requestId }: { tools: ToolExecution[]; roundTripMs?: number; requestId: string }) {
  const toolMs = tools.reduce((sum, t) => sum + (t.tool_latency_ms ?? 0), 0);
  return (
    <Disclosure
      title="Tool execution"
      icon={<Wrench className="size-4 text-zinc-500" aria-hidden />}
      meta={`${tools.length} MCP call${tools.length === 1 ? "" : "s"}${roundTripMs ? ` · ${seconds(roundTripMs)} total` : ""}`}
    >
      {tools.length ? (
        <div className="overflow-x-auto">
          <table className="w-full min-w-[480px] text-left text-sm">
            <thead className="text-xs text-zinc-500">
              <tr>
                <th scope="col" className="py-1.5 pr-3 font-medium">Step</th>
                <th scope="col" className="py-1.5 pr-3 font-medium">Tool</th>
                <th scope="col" className="py-1.5 pr-3 font-medium">Result</th>
                <th scope="col" className="py-1.5 pr-3 text-right font-medium">MCP latency</th>
                <th scope="col" className="py-1.5 font-medium">Call ID</th>
              </tr>
            </thead>
            <tbody className="divide-y divide-zinc-100">
              {tools.map((t) => (
                <tr key={t.tool_call_id + t.iteration}>
                  <td className="py-1.5 pr-3 text-zinc-500">{t.iteration}</td>
                  <td className="py-1.5 pr-3">
                    <code className="font-mono text-xs text-zinc-800">{t.tool_name}</code>
                  </td>
                  <td className="py-1.5 pr-3">
                    {t.tool_result_status === "error" ? (
                      <Pill tone="error">{(t.error_category ?? "error").replace(/_/g, " ")}</Pill>
                    ) : (
                      <StatusPill status={t.tool_result_status} />
                    )}
                  </td>
                  <td className="py-1.5 pr-3 text-right tabular-nums text-zinc-700">{seconds(t.tool_latency_ms)}</td>
                  <td className="py-1.5">
                    <code className="font-mono text-xs text-zinc-500">{t.tool_call_id}</code>
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      ) : (
        <p className="text-sm text-zinc-600">The model answered without calling a tool.</p>
      )}
      <p className="mt-3 text-xs text-zinc-500">
        {tools.length > 0 && <>Time in MCP tools {seconds(toolMs)} · </>}
        {roundTripMs !== undefined && <>Round trip {seconds(roundTripMs)} · </>}
        Request <code className="font-mono">{requestId}</code>
      </p>
    </Disclosure>
  );
}

function Pending({ since, provider }: { since: number; provider: string }) {
  const [now, setNow] = useState(Date.now());
  useEffect(() => {
    const t = setInterval(() => setNow(Date.now()), 1000);
    return () => clearInterval(t);
  }, []);
  return (
    <div className="flex items-center gap-2.5 text-sm text-zinc-600" role="status">
      <Loader2 className="size-4 animate-spin text-indigo-600" aria-hidden />
      Working with {provider} and the benchmark tools
      <span className="tabular-nums text-zinc-400">{Math.max(0, Math.floor((now - since) / 1000))}s</span>
    </div>
  );
}

function Callout({ tone, title, children, onRetry }: { tone: "error" | "warn"; title: string; children?: React.ReactNode; onRetry?: () => void }) {
  return (
    <div
      role="alert"
      className={cx(
        "flex gap-3 rounded-lg border px-4 py-3 text-sm",
        tone === "error" ? "border-rose-200 bg-rose-50/70 text-rose-900" : "border-amber-200 bg-amber-50/70 text-amber-900",
      )}
    >
      {tone === "error" ? <AlertCircle className="mt-0.5 size-4 shrink-0" aria-hidden /> : <ShieldAlert className="mt-0.5 size-4 shrink-0" aria-hidden />}
      <div className="min-w-0 flex-1">
        <p className="font-medium">{title}</p>
        {children && <div className="mt-0.5 opacity-90">{children}</div>}
      </div>
      {onRetry && (
        <button
          type="button"
          onClick={onRetry}
          className="inline-flex h-8 shrink-0 items-center gap-1.5 self-start rounded-md border border-current/20 bg-white px-2.5 text-xs font-medium hover:bg-white/60 focus-visible:outline-2 focus-visible:outline-indigo-600"
        >
          <RotateCcw className="size-3.5" aria-hidden /> Retry
        </button>
      )}
    </div>
  );
}

function Diagnostics({ response }: { response: ChatResponse }) {
  const items = response.diagnostics ?? [];
  return (
    <Disclosure
      title="Diagnostics"
      icon={<Info className="size-4 text-zinc-500" aria-hidden />}
      meta={response.status.replace(/_/g, " ")}
    >
      <dl className="space-y-1.5 text-sm">
        <div className="flex gap-2">
          <dt className="w-32 shrink-0 text-zinc-500">Status</dt>
          <dd><code className="font-mono text-xs">{response.status}</code></dd>
        </div>
        {items.map((item, i) => (
          <div key={i} className="flex gap-2">
            <dt className="w-32 shrink-0 text-zinc-500">{item.kind.replace(/_/g, " ")}</dt>
            <dd className="text-zinc-700">{item.detail || "—"}</dd>
          </div>
        ))}
        <div className="flex gap-2">
          <dt className="w-32 shrink-0 text-zinc-500">Request</dt>
          <dd><code className="font-mono text-xs">{response.request_id}</code></dd>
        </div>
      </dl>
    </Disclosure>
  );
}

function ResponseBody({ response, onRetry }: { response: ChatResponse; onRetry?: () => void }) {
  const fallback = response.status === "grounding_fallback";
  const ok = response.status === "success" || fallback;
  const primary = primaryEvidence(response.evidence);
  const scripted = response.provider_mode === "scripted";
  // Model prose appears only as the separately filtered explanation; a fallback never shows model text.
  const prose = response.evidence.length
    ? response.explanation
    : response.explanation ?? (ok && !fallback ? response.answer : null);
  const catalogAside = ok && catalogIsSecondary(primary, prose);
  const shown = catalogAside ? [] : primary;
  const leads = ok ? shown.map(leadSentence).filter((text): text is string => Boolean(text)) : [];
  const showDiagnostics = !ok || fallback || (response.diagnostics?.length ?? 0) > 0;
  return (
    <div className="space-y-4">
      {!ok && (
        <Callout
          tone={["partial_failure", "rate_limited", "provider_unreachable"].includes(response.status) ? "warn" : "error"}
          title={AGENT_STATUS[response.status] ?? "I couldn't complete this answer. Please try again."}
          onRetry={onRetry}
        >
          {response.status === "rate_limited" ? /Retry in about \d+ seconds\./.exec(response.answer)?.[0] ?? null : null}
        </Callout>
      )}
      {fallback && !response.evidence.length && <p className="max-w-3xl text-[15px] leading-relaxed text-zinc-800">{UNVERIFIED}</p>}
      {leads.length > 0 && (
        <div className="max-w-3xl space-y-1 text-[15px] font-medium leading-relaxed text-zinc-900">
          {leads.map((text) => (
            <p key={text}>{text}</p>
          ))}
        </div>
      )}
      {prose && (
        <div>
          <Prose text={prose} />
          {scripted && <span className="text-xs text-zinc-400">Fixed scenario text</span>}
        </div>
      )}
      {fallback && response.evidence.length > 0 && (
        <p className="text-xs text-zinc-500">Showing results verified against the benchmark data.</p>
      )}
      {ok ? (
        shown.map((item) => <EvidenceView key={item.tool_call_id} item={item} />)
      ) : (
        primary.length > 0 && (
          // Tool results from a turn that did not complete were never committed to the analysis.
          <section className="space-y-4 rounded-xl border border-dashed border-zinc-300 p-4" aria-label="Results not applied">
            <p className="text-xs font-medium text-zinc-500">
              Tool results from this incomplete turn — not applied; the active analysis is unchanged
            </p>
            <div className="space-y-4 opacity-80">
              {primary.map((item) => (
                <EvidenceView key={item.tool_call_id} item={item} />
              ))}
            </div>
          </section>
        )
      )}
      {(response.evidence.length > 0 || response.tool_executions.length > 0 || showDiagnostics) && (
        <div className="space-y-2 pt-1">
          {catalogAside && (
            <Disclosure
              title="Dataset catalog consulted"
              icon={<Database className="size-4 text-zinc-500" aria-hidden />}
              meta={`${int(primary[0]!.metadata.total_runs)} runs · ${primary[0]!.catalog?.profile?.length ?? 0} profiles`}
            >
              <CatalogView item={primary[primary.length - 1]!} />
            </Disclosure>
          )}
          {response.evidence.length > 0 && <SupportingEvidence evidence={response.evidence} />}
          <ToolDetails tools={response.tool_executions} requestId={response.request_id} />
          {showDiagnostics && <Diagnostics response={response} />}
        </div>
      )}
      {ok && shown.some((e) => e.tool_name !== "get_catalog" && (e.status === "success" || e.status === "partial_coverage")) && (
        <p className="text-xs text-zinc-500">
          Recorded benchmark measurements and stated cost estimates, not guaranteed production capacity.
        </p>
      )}
    </div>
  );
}

export function TurnView({
  turn,
  providerLabel,
  onRetry,
  canRetry,
}: {
  turn: Turn;
  providerLabel: string;
  onRetry: () => void;
  canRetry: boolean;
}) {
  const scripted = turn.response?.provider_mode === "scripted";
  return (
    <div className="space-y-5">
      <div className="flex justify-end">
        <div className="max-w-[85%] rounded-2xl rounded-br-md bg-zinc-100 px-4 py-2.5 text-[15px] leading-relaxed text-zinc-900 sm:max-w-[70%]">
          {turn.scenario && (
            <span className="mb-1 block text-[11px] font-medium uppercase tracking-wide text-zinc-500">Scripted scenario</span>
          )}
          <p className="whitespace-pre-wrap">{turn.question}</p>
        </div>
      </div>
      <div id={`answer-${turn.id}`} className="flex gap-3">
        <div aria-hidden className="mt-0.5 shrink-0">
          <Logo compact />
        </div>
        <div className="min-w-0 flex-1" aria-live="polite">
          {turn.response && (
            <div className="mb-2 flex flex-wrap items-center gap-2 text-xs text-zinc-500">
              <span className="font-medium text-zinc-700">Infera</span>
              {scripted && <Pill tone="accent">Scripted demo</Pill>}
            </div>
          )}
          {turn.pending && <Pending since={turn.createdAt} provider={providerLabel} />}
          {turn.error && (
            <Callout
              tone={turn.error.kind === "expired" || turn.error.kind === "interrupted" ? "warn" : "error"}
              title={turn.error.kind === "expired" ? "Session expired" : turn.error.kind === "interrupted" ? "Answer interrupted" : "Request failed"}
              onRetry={canRetry ? onRetry : undefined}
            >
              {turn.error.message}
            </Callout>
          )}
          {turn.response && <ResponseBody response={turn.response} onRetry={canRetry ? onRetry : undefined} />}
        </div>
      </div>
    </div>
  );
}
