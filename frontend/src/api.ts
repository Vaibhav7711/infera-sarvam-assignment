// Types mirror the FastAPI contract in infera/chat_api.py. Evidence is authoritative for numbers.

export type ToolName =
  | "recommend_deployment"
  | "query_benchmarks"
  | "estimate_deployment_cost"
  | "get_catalog"
  | "summarize_benchmarks";

export interface RunRow {
  run_id: string;
  model?: string;
  profile?: string;
  hardware?: string;
  engine?: string;
  tensor_parallelism?: number;
  concurrency?: number;
  num_requests?: number;
  request_throughput?: number | null;
  output_token_throughput?: number | null;
  p99_ttft_ms?: number | null;
  p99_tpot_ms?: number | null;
  p99_itl_ms?: number | null;
  p99_e2el_ms?: number | null;
  gpu_count?: number;
  hourly_usd?: number | null;
  price_source?: string | null;
  price_scope?: string | null;
  quality_warnings?: string[];
  constraint_margins?: Record<string, number | null>;
}

export interface CostRow {
  run_id: string;
  hardware: string;
  measured_request_throughput: number;
  measured_output_token_throughput: number;
  hourly_usd: number;
  monthly_usd: number;
  usd_per_1000_requests: number;
  usd_per_million_output_tokens: number | null;
  price_source: string | null;
  price_scope: string | null;
  price_source_url: string | null;
  price_observed_on: string | null;
  provider_configuration: string | null;
  operating_hours_per_month: number;
  utilization: number;
}

export interface CoverageRow {
  profile: string;
  raw_runs: number;
  validated_runs: number;
}

export interface SummaryStats {
  count: number;
  min: number;
  median: number;
  max: number;
}

export interface SummaryInfo {
  metric: string;
  unit: string;
  statistic: string;
  group_by: string | null;
  overall: SummaryStats & { models: number; profiles: number; hardware: number; engines: number };
}

export interface GroupRow extends SummaryStats {
  group: string | number;
}

export interface Evidence {
  tool_call_id: string;
  tool_name: ToolName;
  status: string;
  applied_constraints: Record<string, unknown>;
  rows: Record<string, unknown>[];
  metadata: Record<string, unknown>;
  warnings: string[];
  assumptions: string[];
  catalog?: Record<string, (string | number)[]>;
  summary?: SummaryInfo;
  details?: Record<string, unknown>;
}

export interface ToolExecution {
  iteration: number;
  tool_name: string;
  tool_call_id: string;
  tool_latency_ms: number;
  tool_result_status: string;
  error_category?: string;
}

export interface ActiveAnalysis {
  constraints: Record<string, unknown>;
  selection: { run_id: string; hardware: string | null; engine: string | null }[];
}

export interface ChatResponse {
  status: string;
  answer: string;
  explanation: string | null;
  session_id: string;
  request_id: string;
  provider_mode: string;
  evidence: Evidence[];
  tool_executions: ToolExecution[];
  active_analysis: ActiveAnalysis | null;
  diagnostics?: { kind: string; detail: string }[];
}

export interface Scenario {
  name: string;
  label: string;
  prompt: string;
  requires: "active_analysis" | "active_selection" | null;
}

export interface ProviderInfo {
  mode: "sarvam" | "groq" | "scripted";
  label: string;
  model: string | null;
  configured: boolean;
  natural_language: boolean;
}

export interface DatasetInfo {
  name: string;
  version: string | null;
  total_runs: number;
  validated_runs: number;
  models: number;
  hardware: number;
  engines: number;
  profiles: number;
}

export interface AppInfo {
  provider: ProviderInfo;
  scenarios: Scenario[];
  session_ttl_seconds: number;
  dataset: DatasetInfo | null;
}

export class ApiError extends Error {
  constructor(public readonly status: number, message: string) {
    super(message);
  }
}

async function request<T>(path: string, init?: RequestInit): Promise<T> {
  let response: Response;
  try {
    response = await fetch(path, {
      ...init,
      headers: { "Content-Type": "application/json", ...(init?.headers ?? {}) },
    });
  } catch {
    throw new ApiError(0, "The Infera service could not be reached.");
  }
  if (!response.ok) {
    let detail = response.statusText;
    try {
      const body = await response.json();
      if (typeof body?.detail === "string") detail = body.detail;
    } catch {
      /* non-JSON error bodies keep the status text */
    }
    throw new ApiError(response.status, detail);
  }
  return response.json() as Promise<T>;
}

export const api = {
  info: () => request<AppInfo>("/api/info"),
  ready: async (): Promise<{ ok: boolean; detail: string; tools?: number }> => {
    try {
      const body = await request<{ mcp_tool_count?: number }>("/api/ready");
      return { ok: true, detail: "Connected", tools: body.mcp_tool_count };
    } catch (error) {
      return { ok: false, detail: error instanceof ApiError ? error.message : "Unavailable" };
    }
  },
  chat: (body: { question: string; session_id?: string | null; scenario?: string }, signal?: AbortSignal) =>
    request<ChatResponse>("/api/chat", { method: "POST", body: JSON.stringify(body), signal }),
  reset: (session_id: string) =>
    request<{ status: string }>("/api/session/reset", { method: "POST", body: JSON.stringify({ session_id }) }),
};
