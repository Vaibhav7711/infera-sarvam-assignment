# Infera architecture and implementation checklist

## User and decision

An ML platform engineer uses recorded inference benchmarks to shortlist measured
serving configurations for further testing. The user selects a model, workload,
and performance constraints. Results identify measured runs and expose data
quality warnings. They do not claim production capacity, model quality, or
unmeasured cost.

## Current architecture decisions

1. **Source and storage.** Bundle the original AgentPerfBench `trace_replay`
   Parquet file and import it into embedded DuckDB on first startup. Its 2,932
   run summaries meet the assignment's record requirement. DuckDB supports
   controlled analytical queries without an external database service. The
   accepted trade-off is that this is a fixed benchmark snapshot.
2. **Quality.** Keep every source row in `benchmarks_raw`. The
   `benchmark_quality` view exposes metric flags, an inferred completion
   fraction, and an approximate BF16 weight-memory check based on the dataset
   card's model and GPU specifications. `benchmarks_validated` excludes runs
   with zero token/first-token metrics, evidence of incomplete requests, or
   approximate weights above listed GPU memory for recommendation use. Queries
   can still inspect all raw runs with `quality_mode="all"`. Ordinary retrieval
   defaults to validated runs. `exploratory` includes flagged runs with a
   positive value for the sorted metric. In `all`, invalid sort values appear
   last. A zero ITL blocks only ITL-constrained recommendations. Completion
   and memory flags are inferences, not proof of a failed benchmark or
   impossible execution. CPU offloading is undocumented.
3. **Prices.** The dataset contains no rental rates. A versioned snapshot from
   [Lambda Cloud](https://lambda.com/pricing), observed 2026-12-13, provides
   two exact single-GPU prices: A100 SXM 40 GB at $1.99/hour and H100 SXM
   80 GB at $4.89/hour. The snapshot includes provider, configuration, GPU
   count, currency, URL, and observation date. It is loaded idempotently at
   startup. Request-supplied rates override stored rates. Cost ranking reports
   priced and unpriced qualifying runs and labels partial coverage. Rates
   refer to the entire named hardware configuration. The provider page says
   applicable taxes are additional.
4. **Analytical boundary.** Domain functions return structured, bounded results
   from parameterized DuckDB queries. MCP tools call these functions. The
   future model will select tools while the domain layer performs arithmetic,
   quality checks, and filtering. Semantic category mistakes return
   `invalid_input` with valid catalog values. Unsupported combinations return
   `no_matching_records`. Quality exclusions return `insufficient_evidence`.
   Performance constraints with no eligible measured run return `infeasible`.
5. **Backend topology.** The planned FastAPI chat service and independent MCP
   server are the two backend services. The MCP server owns DuckDB. The chat
   service will connect over Streamable HTTP and keep the Sarvam key private.
6. **Table scope.** Model and hardware specifications have small source-backed
   tables because they support quality checks. Workload profiles are already
   named in the raw rows, and deployment metrics are derived from each run and
   a stated price. Separate tables for those would duplicate source data.
7. **MCP protocol.** The independent server uses the official MCP Python SDK
   2.3.0 and stateless Streamable HTTP with JSON responses. The SDK client
   negotiates using modern `server/discover` or the legacy `initialize`
   handshake. It discovers tools with `tools/list` and invokes them with
   `tools/call`. `MCPServer` derives input schemas from typed tool functions
   and Pydantic models. Synchronous handlers run on SDK worker threads.
   Each domain query opens a read-only DuckDB connection. Startup finishes
   the idempotent import before HTTP serving. Shutdown has no persistent
   database handle to close. The SDK owns HTTP server shutdown.
8. **Tool boundaries.** Initial tools are `get_catalog` for valid values and
   coverage, `query_benchmarks` for bounded run retrieval,
   `recommend_deployment` for deterministic constrained ranking, and
   `estimate_deployment_cost` for a single run. The tools contain no SQL.
   Their annotations declare read-only, idempotent, closed-world behavior.
   Domain outcomes use structured `status`, `data`, `metadata`, `assumptions`,
   and `warnings`. Malformed tool arguments and unknown names produce MCP tool
   errors. The output schema currently describes a generic object because
   individual tools can return different data shapes. Input schemas contain
   one `request` object and a local `$defs` reference to its Pydantic model.
   The references resolve in the MCP client. The Sarvam adapter must verify
   function-schema compatibility before forwarding them to the model.

## Alternatives and trade-offs

- Direct Parquet scans are possible, but a persisted DuckDB import gives the
  service a stable startup check and an explicit place for quality views and
  sourced prices.
- A general SQL tool would provide open-ended queries but would make the model
  responsible for query correctness. Domain-specific MCP tools can validate
  inputs and return compact evidence.
- A cost estimate based on guessed GPU prices would appear complete while
  hiding an unsupported assumption. Cost analysis requires explicit rates.
- Stateless HTTP keeps each tool call independent. Conversation state belongs
  to the future chat service. The accepted trade-off is no MCP session state.
- The generic output schema gives the client a structured result but limited
  static detail about each tool's data payload. The common envelope and
  run IDs make responses inspectable at runtime.

## MCP tool input shape

| Tool | Required input | Optional input | Output purpose |
| --- | --- | --- | --- |
| `get_catalog` | None | `model` | Valid values and raw/validated profile coverage |
| `query_benchmarks` | `request` object | All request fields are optional | Paginated measured runs, default validated |
| `recommend_deployment` | `request.model`, `request.profile` | Constraints, objective, prices, limit | Ranked measured candidates and coverage counts |
| `estimate_deployment_cost` | `request.run_id` | Rate override, operating hours, utilization | Derived cost with price provenance |

The live schemas, including defaults and nested references, are printed by
`python -m infera.mcp_smoke`. This table is a reading aid, and the SDK's
discovered schemas are authoritative.

## Priority checklist

- [x] Inspect the empty workspace and assignment.
- [x] Pin and bundle the original `trace_replay` dataset.
- [x] Profile source columns and audit quality findings.
- [x] Initialize DuckDB idempotently and expose quality views.
- [x] Build catalog, filtered retrieval, cost calculations, and recommendation.
- [x] Test source validation, analytics, and rule behavior offline.
- [x] Expose domain functions through a real MCP server.
- [x] Test discovery and tool calls over actual Streamable HTTP.
- [ ] Implement the Sarvam adapter and bounded model-selected tool loop.
- [ ] Deliver a browser client, Compose startup, README, demo, and interview check.

## Questions for the next architecture checkpoint

- Will Sarvam accept the SDK's local `$defs` references in discovered function
  schemas, or should the provider adapter inline those references?
- How should the agent present partial price coverage and quality exclusions
  when it summarizes a recommendation?
- Controlled comparison is the next high-priority analytical tool after the
  first working model-selected MCP invocation.
