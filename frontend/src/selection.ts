import { CostRow, Evidence, RunRow } from "./api";
import { REASONS, int, metricLabel, ms, num, usd } from "./format";

export { metricLabel };

// Pure presentation logic over structured evidence. Every number comes from evidence.

const USABLE = new Set(["success", "partial_coverage"]);
export const isUsable = (item: Evidence) => USABLE.has(item.status);

function canonical(value: unknown): string {
  if (Array.isArray(value)) return `[${value.map(canonical).join(",")}]`;
  if (value && typeof value === "object") {
    return `{${Object.keys(value as object)
      .sort()
      .map((key) => `${key}:${canonical((value as Record<string, unknown>)[key])}`)
      .join(",")}}`;
  }
  return JSON.stringify(value ?? null);
}

const requestKey = (item: Evidence) => `${item.tool_name}|${canonical(item.applied_constraints)}`;

/**
 * The results to present as the answer.
 * - Distinct successful analytical results are all kept (e.g. two cost estimates to compare).
 * - An identical request repeated in the turn keeps only its latest result.
 * - A failed call followed by a successful call of the same tool was a retry; it moves to
 *   supporting evidence. Otherwise only the latest failure per tool is shown.
 * - The catalog is primary only when no analytical tool ran.
 */
export function primaryEvidence(evidence: Evidence[]): Evidence[] {
  const analytical = evidence.filter((item) => item.tool_name !== "get_catalog");
  const pool = analytical.length ? analytical : evidence;
  const latest = new Map<string, Evidence>();
  for (const item of pool) latest.set(requestKey(item), item);
  const unique = pool.filter((item) => latest.get(requestKey(item)) === item);
  return unique.filter((item, index) => {
    if (isUsable(item)) return true;
    const later = unique.slice(index + 1).filter((other) => other.tool_name === item.tool_name);
    return !later.length;
  });
}

export function formatValue(value: unknown, unit: string): string {
  if (unit === "ms") return `${num(value, 2)} ms`; // summary statistics keep two decimals
  return `${num(value)} ${unit === "requests/s" ? "req/s" : unit}`;
}

function scope(constraints: Record<string, unknown>): string {
  const parts: string[] = [];
  if (constraints.model) parts.push(`${constraints.model}`);
  if (constraints.profile) parts.push(`${constraints.profile}`);
  if (constraints.hardware) parts.push(`on ${constraints.hardware}`);
  if (constraints.engine) parts.push(`with ${constraints.engine}`);
  if (constraints.concurrency) parts.push(`at concurrency ${constraints.concurrency}`);
  return parts.length ? ` for ${parts.join(" ")}` : "";
}

export function recommendationHeading(item: Evidence): string {
  const byCost = item.applied_constraints.objective === "min_hourly_cost";
  if (byCost && item.status === "partial_coverage") return "Lowest-cost priced configuration";
  return byCost ? "Lowest-cost qualifying configuration" : "Highest-throughput qualifying configuration";
}

/** One concise, evidence-backed sentence that answers before any table is shown. */
export function leadSentence(item: Evidence): string | null {
  const m = item.metadata;
  if (!isUsable(item)) {
    const reason = typeof m.reason === "string" ? REASONS[m.reason] : null;
    return reason ?? null;
  }
  switch (item.tool_name) {
    case "summarize_benchmarks": {
      const s = item.summary;
      if (!s) return null;
      const o = s.overall;
      return (
        `${metricLabel(s.metric)}${scope(item.applied_constraints)} across ${int(o.count)} ` +
        `${m.quality_mode === "validated" ? "validated " : ""}runs in ${int(o.profiles)} workload profile` +
        `${o.profiles === 1 ? "" : "s"}: median ${formatValue(o.median, s.unit)}, ` +
        `ranging from ${formatValue(o.min, s.unit)} to ${formatValue(o.max, s.unit)}.`
      );
    }
    case "recommend_deployment": {
      const top = item.rows[0] as unknown as RunRow | undefined;
      if (!top) return null;
      const price = top.hourly_usd == null ? "" : ` at ${usd(top.hourly_usd)}/hour`;
      return (
        `${recommendationHeading(item)}: ${top.hardware} with ${top.engine} (run ${top.run_id}), ` +
        `${num(top.request_throughput)} req/s and P99 TTFT ${ms(top.p99_ttft_ms)}${price}.`
      );
    }
    case "estimate_deployment_cost": {
      const row = item.rows[0] as unknown as CostRow | undefined;
      if (!row) return null;
      return (
        `Run ${row.run_id} on ${row.hardware} would cost ${usd(row.monthly_usd)} per month at ` +
        `${usd(row.hourly_usd)}/hour (${int(row.operating_hours_per_month)} hours, ` +
        `${Math.round(row.utilization * 100)}% utilization).`
      );
    }
    case "query_benchmarks":
      return `Showing ${int(m.returned_records)} of ${int(m.matched_records)} matching ${
        m.quality_mode === "validated" ? "validated " : ""
      }runs${scope(item.applied_constraints)}.`;
    case "get_catalog": {
      const c = item.catalog ?? {};
      return (
        `The dataset has ${int(m.total_runs)} recorded runs (${int(m.validated_runs)} validated) across ` +
        `${c.model?.length ?? 0} models, ${c.hardware?.length ?? 0} hardware configurations and ` +
        `${c.profile?.length ?? 0} workload profiles.`
      );
    }
    default:
      return null;
  }
}

/**
 * A catalog lookup made only to check names should not headline a clarification. When the model's
 * explanation asks the user a question, the catalog moves to a collapsed panel; a coverage answer
 * that states facts keeps the catalog as its primary result.
 */
export function catalogIsSecondary(primary: Evidence[], explanation: string | null): boolean {
  const asksUser = Boolean(explanation && /\?\s*$/m.test(explanation));
  return asksUser && primary.length > 0 && primary.every((item) => item.tool_name === "get_catalog");
}
