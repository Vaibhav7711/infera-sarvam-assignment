import {
  AlertTriangle,
  Ban,
  CircleDollarSign,
  Database,
  ExternalLink,
  Info,
  ListOrdered,
  SearchX,
  Sparkles,
  Table2,
} from "lucide-react";
import { CostRow, CoverageRow, Evidence, GroupRow, RunRow } from "../api";
import { DOMAIN_STATUS, REASONS, constraintChips, int, ms, num, priceSource, usd } from "../format";
import { formatValue, metricLabel, recommendationHeading } from "../selection";
import { Chip, Metric, Pill, RunId, SectionLabel, cx } from "./ui";

const card = "rounded-xl border border-zinc-200 bg-white";

export function StatusPill({ status }: { status: string }) {
  const s = DOMAIN_STATUS[status] ?? { label: status.replace(/_/g, " "), tone: "neutral" as const };
  return <Pill tone={s.tone}>{s.label}</Pill>;
}

export function ConstraintChips({ constraints, label = "Applied constraints" }: { constraints: Record<string, unknown>; label?: string }) {
  const chips = constraintChips(constraints);
  if (!chips.length) return null;
  return (
    <div>
      <SectionLabel>{label}</SectionLabel>
      <ul className="mt-2 flex flex-wrap gap-1.5" aria-label={label}>
        {chips.map((chip) => (
          <li key={chip}>
            <Chip>{chip}</Chip>
          </li>
        ))}
      </ul>
    </div>
  );
}

export function Warnings({ warnings, title = "Quality and coverage warnings" }: { warnings: string[]; title?: string }) {
  if (!warnings.length) return null;
  return (
    <div className="rounded-lg border border-amber-200 bg-amber-50/70 px-3.5 py-3" role="note">
      <div className="flex items-center gap-2 text-sm font-medium text-amber-900">
        <AlertTriangle className="size-4" aria-hidden />
        {title}
      </div>
      <ul className="mt-1.5 list-disc space-y-1 pl-9 text-sm text-amber-900/90">
        {warnings.map((w) => (
          <li key={w}>{w}</li>
        ))}
      </ul>
    </div>
  );
}

function Funnel({ metadata }: { metadata: Record<string, unknown> }) {
  const steps: [string, unknown][] = [
    ["Recorded runs in scope", metadata.raw_matching_records],
    ["Excluded by quality policy", metadata.quality_excluded_records],
    ["Meet all constraints", metadata.performance_qualified_records],
  ];
  if (typeof metadata.unpriced_qualifying_records === "number" && metadata.unpriced_qualifying_records > 0) {
    steps.push(["Qualifying without a price", metadata.unpriced_qualifying_records]);
  }
  steps.push(["Shown", metadata.returned_records]);
  const shown = steps.filter(([, v]) => typeof v === "number");
  if (!shown.length) return null;
  return (
    <dl className="grid grid-cols-2 gap-x-6 gap-y-3 sm:grid-cols-3 lg:grid-cols-5">
      {shown.map(([label, value]) => (
        <div key={label}>
          <dt className="text-xs text-zinc-500">{label}</dt>
          <dd className="text-sm font-semibold tabular-nums text-zinc-900">{int(value)}</dd>
        </div>
      ))}
    </dl>
  );
}

function margins(row: RunRow): string[] {
  const m = row.constraint_margins ?? {};
  const out: string[] = [];
  if (typeof m.request_throughput_above_min === "number") out.push(`${num(m.request_throughput_above_min)} req/s above minimum`);
  if (typeof m.p99_ttft_ms_below_max === "number") out.push(`${ms(m.p99_ttft_ms_below_max)} under the TTFT limit`);
  if (typeof m.p99_e2el_ms_below_max === "number") out.push(`${ms(m.p99_e2el_ms_below_max)} under the end-to-end limit`);
  return out;
}

function RunTable({
  rows,
  highlightFirst,
  showPrice,
  extended,
  sortBy,
}: {
  rows: RunRow[];
  highlightFirst?: boolean;
  showPrice?: boolean;
  extended?: boolean;
  sortBy?: string;
}) {
  // Mixed-scope results need model and profile columns to stay unambiguous.
  const showModel = new Set(rows.map((r) => r.model)).size > 1;
  const showProfile = new Set(rows.map((r) => r.profile)).size > 1;
  const head = (key: string, label: string, right = true) => (
    <th
      scope="col"
      aria-sort={sortBy === key ? "descending" : undefined}
      className={cx("px-3 py-2 font-medium", right && "text-right", sortBy === key && "text-indigo-700")}
    >
      {label}
    </th>
  );
  const cell = "px-3 py-2 text-right tabular-nums text-zinc-700";
  return (
    <div className="overflow-x-auto rounded-lg border border-zinc-200">
      <table className="w-full min-w-[720px] whitespace-nowrap text-left text-sm">
        <thead className="bg-zinc-50 text-xs text-zinc-500">
          <tr>
            {highlightFirst && <th scope="col" className="px-3 py-2 font-medium">Rank</th>}
            {showModel && head("model", "Model", false)}
            {showProfile && head("profile", "Profile", false)}
            {head("hardware", "Hardware", false)}
            {head("engine", "Engine", false)}
            {head("concurrency", "Concurrency")}
            {head("request_throughput", "Req/s")}
            {extended && head("output_token_throughput", "Output tok/s")}
            {head("p99_ttft_ms", "P99 TTFT")}
            {head("p99_tpot_ms", "P99 TPOT")}
            {extended && head("p99_itl_ms", "P99 ITL")}
            {head("p99_e2el_ms", "P99 end-to-end")}
            {showPrice && head("hourly_usd", "$/hour")}
            <th scope="col" className="px-3 py-2 font-medium">Run ID</th>
          </tr>
        </thead>
        <tbody className="divide-y divide-zinc-100">
          {rows.map((r, i) => (
            <tr key={r.run_id} className={cx(highlightFirst && i === 0 && "bg-indigo-50/40")}>
              {highlightFirst && <td className="px-3 py-2 font-medium text-zinc-900">{i + 1}</td>}
              {showModel && <td className="px-3 py-2 text-zinc-900">{r.model}</td>}
              {showProfile && <td className="px-3 py-2 text-zinc-700">{r.profile}</td>}
              <td className="px-3 py-2 font-medium text-zinc-900">{r.hardware}</td>
              <td className="px-3 py-2 text-zinc-700">{r.engine}</td>
              <td className={cell}>{int(r.concurrency)}</td>
              <td className={cx(cell, "text-zinc-900")}>{num(r.request_throughput)}</td>
              {extended && <td className={cell}>{num(r.output_token_throughput, 0)}</td>}
              <td className={cell}>{ms(r.p99_ttft_ms)}</td>
              <td className={cell}>{ms(r.p99_tpot_ms)}</td>
              {extended && <td className={cell}>{r.p99_itl_ms == null ? "Not measured" : ms(r.p99_itl_ms)}</td>}
              <td className={cell}>{ms(r.p99_e2el_ms)}</td>
              {showPrice && <td className={cell}>{r.hourly_usd == null ? "No price" : usd(r.hourly_usd)}</td>}
              <td className="px-3 py-2">
                <code className="font-mono text-xs text-zinc-600">{r.run_id}</code>
              </td>
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}

export function RecommendationView({ item }: { item: Evidence }) {
  const rows = item.rows as unknown as RunRow[];
  const top = rows[0];
  if (!top) return <OutcomeView item={item} />;
  const missing = (item.metadata.missing_price_hardware as string[] | undefined) ?? [];
  const runWarnings = item.warnings.filter((w) => !w.startsWith("Cost ranking covers priced"));
  return (
    <div className="space-y-4">
      <article className={cx(card, "overflow-hidden")} aria-label="Recommended configuration">
        <div className="flex flex-wrap items-start justify-between gap-3 border-b border-zinc-100 px-5 pb-4 pt-4">
          <div className="min-w-0">
            <SectionLabel icon={<Sparkles className="size-3.5 text-indigo-600" aria-hidden />}>
              {recommendationHeading(item)}
            </SectionLabel>
            <h3 className="mt-1.5 text-lg font-semibold text-zinc-900">
              {top.hardware} <span className="font-normal text-zinc-400">·</span> {top.engine}
            </h3>
            <p className="mt-0.5 text-sm text-zinc-600">
              {top.model} · {top.profile} · tensor parallel {int(top.tensor_parallelism)} · concurrency {int(top.concurrency)}
            </p>
          </div>
          <div className="sm:text-right">
            <StatusPill status={item.status} />
            <div className="mt-2 text-lg font-semibold tabular-nums text-zinc-900">
              {top.hourly_usd == null ? "No price" : `${usd(top.hourly_usd)}`}
              {top.hourly_usd != null && <span className="text-sm font-normal text-zinc-500"> /hour</span>}
            </div>
            <div className="text-xs text-zinc-500">{priceSource(top.price_source, top.price_scope)}</div>
          </div>
        </div>
        <dl className="grid grid-cols-2 gap-x-6 gap-y-4 px-5 py-4 sm:grid-cols-3 lg:grid-cols-6">
          <Metric label="Throughput" value={`${num(top.request_throughput)} req/s`} />
          <Metric label="Output tokens" value={`${num(top.output_token_throughput, 0)} tok/s`} />
          <Metric label="P99 TTFT" value={ms(top.p99_ttft_ms)} />
          <Metric label="P99 TPOT" value={ms(top.p99_tpot_ms)} />
          <Metric label="P99 ITL" value={top.p99_itl_ms == null ? "Not measured" : ms(top.p99_itl_ms)} />
          <Metric label="P99 end-to-end" value={ms(top.p99_e2el_ms)} />
        </dl>
        <div className="flex flex-wrap items-center justify-between gap-2 border-t border-zinc-100 bg-zinc-50/60 px-5 py-2.5 text-xs text-zinc-600">
          <span>{margins(top).join(" · ") || "Measured on the recorded benchmark run"}</span>
          <span className="inline-flex items-center gap-1.5">
            Run <RunId id={top.run_id} />
          </span>
        </div>
      </article>

      <ConstraintChips constraints={item.applied_constraints} />

      {missing.length > 0 && (
        <div className="flex gap-2.5 rounded-lg border border-amber-200 bg-amber-50/70 px-3.5 py-3 text-sm text-amber-900" role="note">
          <CircleDollarSign className="mt-0.5 size-4 shrink-0" aria-hidden />
          <div>
            <p className="font-medium">Incomplete price coverage</p>
            <p className="mt-0.5 text-amber-900/90">
              {int(item.metadata.unpriced_qualifying_records)} qualifying runs have no hourly price and are not ranked by cost:{" "}
              {missing.join(", ")}.
            </p>
          </div>
        </div>
      )}

      {rows.length > 1 && (
        <section aria-label="Ranked comparison">
          <SectionLabel icon={<ListOrdered className="size-3.5" aria-hidden />}>Ranked comparison</SectionLabel>
          <div className="mt-2">
            <RunTable rows={rows} highlightFirst showPrice />
          </div>
        </section>
      )}

      <Warnings warnings={runWarnings} />
    </div>
  );
}

export function CostView({ item }: { item: Evidence }) {
  const row = item.rows[0] as unknown as CostRow | undefined;
  if (!row) return <OutcomeView item={item} />;
  return (
    <div className="space-y-4">
      <article className={card} aria-label="Cost estimate">
        <div className="flex flex-wrap items-start justify-between gap-4 border-b border-zinc-100 px-5 py-4">
          <div>
            <SectionLabel icon={<CircleDollarSign className="size-3.5 text-indigo-600" aria-hidden />}>Cost estimate</SectionLabel>
            <h3 className="mt-1.5 text-lg font-semibold text-zinc-900">{row.hardware}</h3>
            <p className="mt-0.5 inline-flex items-center gap-1.5 text-sm text-zinc-600">
              Run <RunId id={row.run_id} />
            </p>
          </div>
          <div className="sm:text-right">
            <div className="text-xs text-zinc-500">Monthly</div>
            <div className="text-2xl font-semibold tabular-nums text-zinc-900">{usd(row.monthly_usd)}</div>
            <div className="text-xs tabular-nums text-zinc-500">
              {int(row.operating_hours_per_month)} h × {usd(row.hourly_usd)}/hour
            </div>
          </div>
        </div>
        <dl className="grid grid-cols-2 gap-x-6 gap-y-4 px-5 py-4 sm:grid-cols-4">
          <Metric label="Hourly" value={usd(row.hourly_usd)} />
          <Metric label="Per 1,000 requests" value={usd(row.usd_per_1000_requests, 3)} />
          <Metric
            label="Per 1M output tokens"
            value={row.usd_per_million_output_tokens == null ? "Unavailable" : usd(row.usd_per_million_output_tokens)}
          />
          <Metric label="Utilization" value={`${Math.round(row.utilization * 100)}%`} />
        </dl>
        <div className="space-y-1 border-t border-zinc-100 bg-zinc-50/60 px-5 py-3 text-xs text-zinc-600">
          <p className="tabular-nums">
            Unit costs use the run's measured {num(row.measured_request_throughput)} req/s and{" "}
            {num(row.measured_output_token_throughput, 0)} output tokens/s.
          </p>
          <p>
            Price: {priceSource(row.price_source, row.price_scope)}
            {row.provider_configuration && <> · {row.provider_configuration}</>}
            {row.price_observed_on && <> · observed {row.price_observed_on}</>}
            {row.price_source_url && (
              <>
                {" · "}
                <a
                  href={row.price_source_url}
                  target="_blank"
                  rel="noreferrer noopener"
                  className="inline-flex items-center gap-0.5 font-medium text-indigo-700 hover:underline"
                >
                  source <ExternalLink className="size-3" aria-hidden />
                </a>
              </>
            )}
          </p>
        </div>
      </article>
      <Warnings warnings={item.warnings} />
    </div>
  );
}

export function CatalogView({ item }: { item: Evidence }) {
  const rows = [...(item.rows as unknown as CoverageRow[])].sort((a, b) => b.raw_runs - a.raw_runs);
  const m = item.metadata;
  const catalog = item.catalog ?? {};
  const total = typeof m.total_runs === "number" ? m.total_runs : 0;
  const validated = typeof m.validated_runs === "number" ? m.validated_runs : 0;
  const model = item.applied_constraints.model;
  return (
    <div className="space-y-4">
      <article className={card} aria-label="Dataset coverage">
        <div className="border-b border-zinc-100 px-5 py-4">
          <SectionLabel icon={<Database className="size-3.5 text-indigo-600" aria-hidden />}>
            Dataset coverage{model ? ` · ${model}` : ""}
          </SectionLabel>
          <dl className="mt-3 grid grid-cols-2 gap-x-6 gap-y-4 sm:grid-cols-3 lg:grid-cols-6">
            <Metric label="Recorded runs" value={int(total)} />
            <Metric
              label="Pass quality policy"
              value={int(validated)}
              hint={total ? `${Math.round((validated / total) * 100)}% of recorded` : undefined}
            />
            <Metric label="Models" value={int(catalog.model?.length)} />
            <Metric label="Hardware configs" value={int(catalog.hardware?.length)} />
            <Metric label="Engines" value={int(catalog.engine?.length)} />
            <Metric label="Workload profiles" value={int(catalog.profile?.length)} />
          </dl>
        </div>
        <div className="overflow-x-auto">
          <table className="w-full min-w-[520px] text-left text-sm">
            <caption className="sr-only">Recorded and validated runs by workload profile</caption>
            <thead className="bg-zinc-50 text-xs text-zinc-500">
              <tr>
                <th scope="col" className="px-5 py-2 font-medium">Workload profile</th>
                <th scope="col" className="px-3 py-2 text-right font-medium">Recorded</th>
                <th scope="col" className="px-3 py-2 text-right font-medium">Validated</th>
                <th scope="col" className="w-[34%] px-5 py-2 font-medium">Share passing quality policy</th>
              </tr>
            </thead>
            <tbody className="divide-y divide-zinc-100">
              {rows.map((r) => {
                const share = r.raw_runs ? r.validated_runs / r.raw_runs : 0;
                return (
                  <tr key={r.profile}>
                    <td className="px-5 py-2 font-medium text-zinc-900">{r.profile}</td>
                    <td className="px-3 py-2 text-right tabular-nums text-zinc-700">{int(r.raw_runs)}</td>
                    <td className={cx("px-3 py-2 text-right tabular-nums", r.validated_runs ? "text-zinc-900" : "text-zinc-400")}>
                      {int(r.validated_runs)}
                    </td>
                    <td className="px-5 py-2">
                      <div className="flex items-center gap-2">
                        <div className="h-1.5 flex-1 overflow-hidden rounded-full bg-zinc-100" aria-hidden>
                          <div className="h-full rounded-full bg-indigo-500" style={{ width: `${share * 100}%` }} />
                        </div>
                        <span className="w-10 text-right text-xs tabular-nums text-zinc-500">{Math.round(share * 100)}%</span>
                      </div>
                    </td>
                  </tr>
                );
              })}
            </tbody>
          </table>
        </div>
        <div className="border-t border-zinc-100 bg-zinc-50/60 px-5 py-3 text-xs text-zinc-600">
          Quality flags across recorded runs: inferred partial completion {int(m.partial_completion_flags)} · zero token or TTFT{" "}
          {int(m.zero_token_or_ttft_flags)} · ITL not measured {int(m.zero_itl_flags)} · weights may exceed GPU memory{" "}
          {int(m.approximate_memory_flags)}
        </div>
      </article>
      <dl className="grid gap-3 text-sm sm:grid-cols-2">
        {(["model", "hardware", "engine", "concurrency"] as const).map((key) =>
          catalog[key]?.length ? (
            <div key={key} className="rounded-lg border border-zinc-200 bg-white px-3.5 py-3">
              <dt className="text-xs font-medium text-zinc-500">
                {{ model: "Models", hardware: "Hardware configurations", engine: "Serving engines", concurrency: "Concurrency levels" }[key]}
              </dt>
              <dd className="mt-1.5 flex flex-wrap gap-1">
                {catalog[key]!.map((v) => (
                  <Chip key={String(v)}>{v}</Chip>
                ))}
              </dd>
            </div>
          ) : null,
        )}
      </dl>
    </div>
  );
}

export function QueryView({ item }: { item: Evidence }) {
  const rows = item.rows as unknown as RunRow[];
  if (!rows.length) return <OutcomeView item={item} />;
  const m = item.metadata;
  const first = rows[0]!;
  const sameModel = rows.every((r) => r.model === first.model && r.profile === first.profile);
  return (
    <div className="space-y-4">
      <section className="space-y-2" aria-label="Benchmark lookup">
        <div className="flex flex-wrap items-center justify-between gap-2">
          <SectionLabel icon={<Table2 className="size-3.5 text-indigo-600" aria-hidden />}>
            Measured runs{sameModel ? ` · ${first.model} · ${first.profile}` : ""}
          </SectionLabel>
          <span className="text-xs tabular-nums text-zinc-500">
            Showing {int(m.returned_records)} of {int(m.matched_records)} matching {m.quality_mode === "validated" ? "validated " : ""}runs
          </span>
        </div>
        <RunTable rows={rows} extended sortBy={item.applied_constraints.sort_by as string | undefined} />
      </section>
      <ConstraintChips constraints={item.applied_constraints} label="Filters" />
      <Warnings warnings={item.warnings} />
    </div>
  );
}

export function SummaryView({ item }: { item: Evidence }) {
  const s = item.summary;
  if (!s) return <OutcomeView item={item} />;
  const groups = item.rows as unknown as GroupRow[];
  const groupLabel = { profile: "Workload profile", hardware: "Hardware", engine: "Engine", concurrency: "Concurrency" }[
    s.group_by ?? ""
  ];
  const value = (v: number) => formatValue(v, s.unit);
  return (
    <div className="space-y-4">
      <article className={card} aria-label="Performance summary">
        <div className="border-b border-zinc-100 px-5 py-4">
          <SectionLabel icon={<Table2 className="size-3.5 text-indigo-600" aria-hidden />}>
            {metricLabel(s.metric)} · summary across runs
          </SectionLabel>
          <dl className="mt-3 grid grid-cols-2 gap-x-6 gap-y-4 sm:grid-cols-5">
            <Metric label="Runs summarized" value={int(s.overall.count)} />
            <Metric label="Workload profiles" value={int(s.overall.profiles)} />
            <Metric label="Minimum" value={value(s.overall.min)} />
            <Metric label="Median" value={value(s.overall.median)} />
            <Metric label="Maximum" value={value(s.overall.max)} />
          </dl>
        </div>
        {groups.length > 0 && (
          <div className="overflow-x-auto">
            <table className="w-full min-w-[560px] whitespace-nowrap text-left text-sm">
              <caption className="sr-only">{metricLabel(s.metric)} by {groupLabel}</caption>
              <thead className="bg-zinc-50 text-xs text-zinc-500">
                <tr>
                  <th scope="col" className="px-5 py-2 font-medium">{groupLabel}</th>
                  <th scope="col" className="px-3 py-2 text-right font-medium">Runs</th>
                  <th scope="col" className="px-3 py-2 text-right font-medium">Minimum</th>
                  <th scope="col" className="px-3 py-2 text-right font-medium">Median</th>
                  <th scope="col" className="px-5 py-2 text-right font-medium">Maximum</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-zinc-100">
                {groups.map((g) => (
                  <tr key={String(g.group)}>
                    <td className="px-5 py-2 font-medium text-zinc-900">{g.group}</td>
                    <td className="px-3 py-2 text-right tabular-nums text-zinc-700">{int(g.count)}</td>
                    <td className="px-3 py-2 text-right tabular-nums text-zinc-700">{value(g.min)}</td>
                    <td className="px-3 py-2 text-right tabular-nums text-zinc-900">{value(g.median)}</td>
                    <td className="px-5 py-2 text-right tabular-nums text-zinc-700">{value(g.max)}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
        <div className="space-y-1 border-t border-zinc-100 bg-zinc-50/60 px-5 py-3 text-xs text-zinc-600">
          {item.assumptions.map((a) => (
            <p key={a}>{a}</p>
          ))}
          {typeof item.metadata.group_count === "number" && groups.length < (item.metadata.group_count as number) && (
            <p className="tabular-nums">
              Showing {groups.length} of {int(item.metadata.group_count)} groups.
            </p>
          )}
        </div>
      </article>
      <ConstraintChips constraints={item.applied_constraints} label="Scope" />
      <Warnings warnings={item.warnings} />
    </div>
  );
}

export function OutcomeView({ item }: { item: Evidence }) {
  const reason = typeof item.metadata.reason === "string" ? item.metadata.reason : null;
  const invalid = (item.details?.invalid_fields ?? {}) as Record<string, { unknown: unknown[]; valid_values: unknown[] }>;
  const Icon = item.status === "invalid_input" ? Ban : item.status === "infeasible" ? SearchX : Info;
  return (
    <div className="space-y-4">
      <article className={cx(card, "px-5 py-4")} aria-label="Analytical outcome">
        <div className="flex items-start gap-3">
          <div className="rounded-lg bg-zinc-100 p-2 text-zinc-600">
            <Icon className="size-4" aria-hidden />
          </div>
          <div className="min-w-0 flex-1">
            <div className="flex flex-wrap items-center gap-2">
              <h3 className="font-semibold text-zinc-900">{(DOMAIN_STATUS[item.status] ?? { label: item.status }).label}</h3>
              <code className="font-mono text-xs text-zinc-400">{item.tool_name}</code>
            </div>
            <p className="mt-1 text-sm text-zinc-600">
              {(reason && REASONS[reason]) || "The analytical tool returned no qualifying measured result."}
            </p>
            {Object.entries(invalid).map(([field, info]) => (
              <div key={field} className="mt-3 text-sm">
                <p className="text-zinc-700">
                  Unknown {field.replace(/_/g, " ")}: <span className="font-medium">{info.unknown.join(", ")}</span>
                </p>
                <p className="mt-1.5 text-xs text-zinc-500">Available values</p>
                <div className="mt-1 flex flex-wrap gap-1">
                  {info.valid_values.slice(0, 24).map((v) => (
                    <Chip key={String(v)}>{String(v)}</Chip>
                  ))}
                </div>
              </div>
            ))}
            {item.tool_name === "recommend_deployment" && (
              <div className="mt-4">
                <Funnel metadata={item.metadata} />
              </div>
            )}
          </div>
        </div>
      </article>
      <ConstraintChips
        constraints={item.applied_constraints}
        label={item.status === "invalid_input" ? "Requested constraints" : "Applied constraints"}
      />
      <Warnings warnings={item.warnings} />
    </div>
  );
}

export function EvidenceView({ item }: { item: Evidence }) {
  if (item.status !== "success" && item.status !== "partial_coverage") return <OutcomeView item={item} />;
  switch (item.tool_name) {
    case "recommend_deployment":
      return <RecommendationView item={item} />;
    case "estimate_deployment_cost":
      return <CostView item={item} />;
    case "get_catalog":
      return <CatalogView item={item} />;
    case "summarize_benchmarks":
      return <SummaryView item={item} />;
    default:
      return <QueryView item={item} />;
  }
}

export { Funnel };
