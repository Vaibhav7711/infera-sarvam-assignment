import { describe, expect, it } from "vitest";
import { Evidence } from "./api";
import { catalogIsSecondary, leadSentence, primaryEvidence, recommendationHeading } from "./selection";

const item = (over: Partial<Evidence>): Evidence => ({
  tool_call_id: Math.random().toString(36).slice(2),
  tool_name: "recommend_deployment",
  status: "success",
  applied_constraints: {},
  rows: [],
  metadata: {},
  warnings: [],
  assumptions: [],
  ...over,
});

describe("primaryEvidence", () => {
  it("keeps distinct successful results such as two cost estimates", () => {
    const a = item({ tool_name: "estimate_deployment_cost", applied_constraints: { run_id: "89d871970999" } });
    const b = item({ tool_name: "estimate_deployment_cost", applied_constraints: { run_id: "23f0b13a6567" } });
    expect(primaryEvidence([a, b])).toEqual([a, b]);
  });

  it("keeps only the latest result of an identical repeated request", () => {
    const first = item({ applied_constraints: { model: "Llama-3.1-8B", profile: "chat-medium" } });
    const repeat = item({ applied_constraints: { profile: "chat-medium", model: "Llama-3.1-8B" } });
    expect(primaryEvidence([first, repeat])).toEqual([repeat]);
  });

  it("treats a failure followed by a success of the same tool as a retry", () => {
    const failed = item({ status: "invalid_input", applied_constraints: { model: "bad" } });
    const fixed = item({ applied_constraints: { model: "Llama-3.1-8B" } });
    expect(primaryEvidence([failed, fixed])).toEqual([fixed]);
    expect(primaryEvidence([failed])).toEqual([failed]);
  });

  it("uses the catalog only when no analytical tool ran", () => {
    const catalog = item({ tool_name: "get_catalog" });
    const lookup = item({ tool_name: "query_benchmarks" });
    expect(primaryEvidence([catalog, lookup])).toEqual([lookup]);
    expect(primaryEvidence([catalog])).toEqual([catalog]);
    expect(catalogIsSecondary([catalog], "Llama-4-Scout is not in the dataset. Which model should I analyse?")).toBe(true);
    expect(catalogIsSecondary([catalog], "The catalog shows the available benchmark scope.")).toBe(false);
    expect(catalogIsSecondary([catalog], null)).toBe(false);
  });
});

describe("recommendationHeading", () => {
  it("says priced configuration when price coverage is partial", () => {
    const partial = item({ status: "partial_coverage", applied_constraints: { objective: "min_hourly_cost" } });
    expect(recommendationHeading(partial)).toBe("Lowest-cost priced configuration");
    expect(recommendationHeading({ ...partial, status: "success" })).toBe("Lowest-cost qualifying configuration");
  });
});

describe("leadSentence", () => {
  it("answers a general latency question from the summary statistics", () => {
    const summary = item({
      tool_name: "summarize_benchmarks",
      applied_constraints: { metric: "p99_ttft_ms", model: "Llama-3.1-8B", hardware: "H100" },
      metadata: { quality_mode: "validated" },
      summary: {
        metric: "p99_ttft_ms", unit: "ms", statistic: "p99", group_by: "profile",
        overall: { count: 101, min: 28.2231, median: 180.3126, max: 22616.304, models: 1, profiles: 10, hardware: 1, engines: 2 },
      },
    });
    expect(leadSentence(summary)).toBe(
      "P99 TTFT for Llama-3.1-8B on H100 across 101 validated runs in 10 workload profiles: " +
        "median 180.31 ms, ranging from 28.22 ms to 22,616.30 ms.",
    );
  });
});
