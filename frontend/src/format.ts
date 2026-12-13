// Presentation only: every number shown comes from structured evidence, never from prose.

export function num(value: unknown, digits = 2): string {
  if (typeof value !== "number" || !Number.isFinite(value)) return "—";
  return value.toLocaleString("en-US", { minimumFractionDigits: digits, maximumFractionDigits: digits });
}

export function int(value: unknown): string {
  return typeof value === "number" && Number.isFinite(value) ? value.toLocaleString("en-US") : "—";
}

export function usd(value: unknown, digits = 2): string {
  if (typeof value !== "number" || !Number.isFinite(value)) return "—";
  return "$" + num(value, digits);
}

export function ms(value: unknown): string {
  return typeof value === "number" && Number.isFinite(value) ? `${num(value, value >= 100 ? 0 : 1)} ms` : "—";
}

export function seconds(msValue: number): string {
  return msValue < 1000 ? `${Math.round(msValue)} ms` : `${(msValue / 1000).toFixed(1)} s`;
}

const METRIC_LABELS: Record<string, string> = {
  request_throughput: "Request throughput",
  output_token_throughput: "Output token throughput",
};

export function metricLabel(metric: string): string {
  if (METRIC_LABELS[metric]) return METRIC_LABELS[metric]!;
  const [stat, name] = metric.split("_");
  const statLabel = { p99: "P99", p90: "P90", median: "Median", mean: "Mean" }[stat ?? ""] ?? stat;
  const nameLabel = { ttft: "TTFT", tpot: "TPOT", itl: "ITL", e2el: "end-to-end latency" }[name ?? ""] ?? name;
  return `${statLabel} ${nameLabel}`;
}


const METRIC_NAMES: Record<string, string> = {
  request_throughput: "throughput",
  p99_ttft_ms: "P99 TTFT",
  p99_e2el_ms: "P99 end-to-end",
};

export function constraintChips(constraints: Record<string, unknown>): string[] {
  const chips: string[] = [];
  const c = constraints;
  const push = (cond: unknown, text: string) => {
    if (cond !== undefined && cond !== null) chips.push(text);
  };
  push(c.model, String(c.model));
  push(c.profile, `Profile ${c.profile}`);
  if (c.objective === "min_hourly_cost") chips.push("Objective: lowest hourly cost");
  if (c.objective === "max_throughput") chips.push("Objective: highest throughput");
  push(c.min_request_throughput, `≥ ${c.min_request_throughput} req/s`);
  push(c.max_p99_ttft_ms, `P99 TTFT ≤ ${c.max_p99_ttft_ms} ms`);
  push(c.max_p99_tpot_ms, `P99 TPOT ≤ ${c.max_p99_tpot_ms} ms`);
  push(c.max_p99_itl_ms, `P99 ITL ≤ ${c.max_p99_itl_ms} ms`);
  push(c.max_p99_e2el_ms, `P99 end-to-end ≤ ${c.max_p99_e2el_ms} ms`);
  push(c.max_gpu_count, `≤ ${c.max_gpu_count} GPU${c.max_gpu_count === 1 ? "" : "s"}`);
  push(c.concurrency, `Concurrency ${c.concurrency}`);
  push(c.hardware, `Hardware ${c.hardware}`);
  push(c.engine, `Engine ${c.engine}`);
  if (Array.isArray(c.allowed_hardware)) chips.push(`Hardware: ${c.allowed_hardware.join(", ")}`);
  if (Array.isArray(c.allowed_engines)) chips.push(`Engine: ${c.allowed_engines.join(", ")}`);
  if (typeof c.sort_by === "string") {
    chips.push(`Sorted by ${METRIC_NAMES[c.sort_by] ?? c.sort_by} ${c.descending === false ? "ascending" : "descending"}`);
  }
  if (c.quality_mode && c.quality_mode !== "validated") chips.push(`Quality mode ${c.quality_mode}`);
  if (typeof c.metric === "string") chips.push(`Metric: ${metricLabel(c.metric)}`);
  if (typeof c.group_by === "string") chips.push(`Grouped by ${c.group_by}`);
  push(c.run_id, `Run ${c.run_id}`);
  push(c.operating_hours_per_month, `${c.operating_hours_per_month} h/month`);
  if (typeof c.utilization === "number") chips.push(`${Math.round(c.utilization * 100)}% utilization`);
  return chips;
}

export const DOMAIN_STATUS: Record<string, { label: string; tone: "ok" | "warn" | "neutral" | "error" }> = {
  success: { label: "Measured result", tone: "ok" },
  partial_coverage: { label: "Partial price coverage", tone: "warn" },
  infeasible: { label: "No feasible configuration", tone: "neutral" },
  insufficient_evidence: { label: "Insufficient evidence", tone: "warn" },
  missing_data: { label: "Missing data", tone: "warn" },
  no_matching_records: { label: "No matching runs", tone: "neutral" },
  invalid_input: { label: "Invalid input", tone: "error" },
};

export const REASONS: Record<string, string> = {
  no_measured_combination: "No runs were recorded for this model and workload profile combination.",
  all_matching_runs_fail_quality_policy: "Every matching run fails the recommendation quality policy.",
  required_metric_unavailable: "The runs that pass the quality policy lack a metric this request requires.",
  only_quality_excluded_runs_satisfy_constraints:
    "Only runs excluded by the quality policy meet these constraints, so none can be recommended.",
  validated_runs_fail_performance_constraints: "No validated run meets every performance constraint.",
  no_performance_qualified_run_has_price: "Qualifying runs exist, but none has an hourly price to rank by cost.",
  incomplete_price_coverage: "Cost ranking covers priced hardware only.",
  unknown_categorical_value: "A requested model, profile, hardware or engine is not in the dataset.",
  unknown_run_id: "The run ID is not in the dataset.",
  price_unavailable: "No hourly price is available for this hardware configuration.",
  request_throughput_unavailable: "The run has no positive request throughput, so unit cost is undefined.",
  no_measured_runs_match_filters: "No measured run matches these filters.",
  matching_runs_fail_quality_policy: "Matching runs exist but all fail the quality policy.",
  matching_runs_lack_valid_metric: "Matching runs exist, but none has a valid value for this metric.",
};

// Customer-facing wording; technical details live in the expandable diagnostics panel.
const INCOMPLETE = "I couldn't complete this answer. Please try again or rephrase the question.";
export const AGENT_STATUS: Record<string, string> = {
  partial_failure: "Part of the analysis couldn't be completed, so your previous analysis is unchanged. Please try again.",
  timeout: "This took too long to answer. Please try again.",
  error: "Something went wrong while answering. Please try again.",
  rate_limited: "The model service is busy right now.",
  provider_unreachable: "The model service couldn't be reached. Your analysis is unchanged; please try again.",
  truncated_generation: INCOMPLETE,
  empty_completion: INCOMPLETE,
  repeated_call: INCOMPLETE,
  tool_budget_exhausted: INCOMPLETE,
  iteration_exhausted: INCOMPLETE,
  incomplete_tool_calls: INCOMPLETE,
  unexpected_termination: INCOMPLETE,
};

export const UNVERIFIED =
  "I couldn't verify an answer from the benchmark data. Try naming a model, workload profile, hardware or run ID.";

export const TOOL_LABELS: Record<string, string> = {
  recommend_deployment: "Recommendation",
  query_benchmarks: "Benchmark lookup",
  estimate_deployment_cost: "Cost estimate",
  get_catalog: "Dataset catalog",
  summarize_benchmarks: "Performance summary",
};

export function priceSource(source: unknown, scope: unknown): string {
  if (!source) return "No price";
  const where = scope === "snapshot" ? "snapshot" : scope === "run" ? "run rate" : scope === "hardware" ? "supplied rate" : "";
  return where ? `${source} · ${where}` : String(source);
}
