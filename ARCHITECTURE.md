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
   model selects tools while the domain layer performs arithmetic,
   quality checks, and filtering. Semantic category mistakes return
   `invalid_input` with valid catalog values. Unsupported combinations return
   `no_matching_records`. Quality exclusions return `insufficient_evidence`.
   Performance constraints with no eligible measured run return `infeasible`.
5. **Backend topology.** The independent MCP server owns DuckDB. A terminal chat
   client currently hosts the agent and connects over Streamable HTTP. A chat
   API can wrap the independently testable orchestrator later. The Sarvam key
   remains in the chat process environment.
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
   errors. Strict server middleware checks raw top-level arguments before the
   SDK's generated outer model can discard extras. Discovery advertises
   `additionalProperties: false`; nested Pydantic request models already
   forbid extras. The chat gateway validates against both provider and MCP
   schemas before execution. The output schema remains generic because
   individual tools can return different data shapes. Input schemas contain
   one `request` object and a local `$defs` reference to its Pydantic model.
   The references resolve in the MCP client. Heterogeneous result data make
   a fully typed envelope a larger refactor, deferred after first integration.

## Phase 3 agent lifecycle

The Python orchestrator in `infera/agent.py` accepts a model provider and an
MCP URL, so tests inject a scripted provider without FastAPI or model credits.
Each user turn opens one official SDK `Client`, negotiates capabilities,
discovers all tool pages, caches definitions for that connection, and closes
the connection after the turn. The next turn refreshes definitions. MCP
traffic uses a transport-specific HTTP client with `trust_env=False`, so
proxy variables cannot divert local or internal calls; Sarvam keeps normal proxy
behavior.

The registry retains the original discovered input schema. The provider
adapter inlines local `$defs` references and, for the three single-`request`
tools, exposes the request fields at the provider function root. This
reversible flattening retains required fields, enums, defaults, numeric
limits, descriptions, and `additionalProperties`. The chat boundary validates
the model's JSON against this schema, wraps it into `{"request": ...}` and
validates against the original MCP schema. `get_catalog` stays unwrapped.
This conservative normalization is used because live provider schema
acceptance could not be checked without a key; a credited live test remains.
The provider-facing recommendation and cost schemas omit
`hourly_prices_usd` and `hourly_usd`. An application-controlled session method
records a user's explicit positive finite hourly rate, and the tool boundary
inserts it after validating model-proposed arguments. The CLI exposes this as
`/price HARDWARE RATE` and `/run-price RUN_ID RATE`. Plain chat text containing
an unconfirmed hourly dollar rate stops with `price_setup_required`; it does
not silently run a recommendation at a different rate. Direct analytical MCP
calls still accept legitimate supplied prices.

The Sarvam adapter uses the OpenAI Python client with base URL
`https://api.sarvam.ai/v2`, model `deepseekv4.1-flash-1017`, Bearer
authentication from `SARVAM_API_KEY`, and `POST /v2/chat/completions` with
`messages`, discovered function `tools`, `tool_choice="auto"`, and
`max_tokens=2048`. It reads `message.tool_calls`, keeps each assistant
tool-call message intact, appends a `role="tool"` message with the matching
`tool_call_id`, and invokes the model again. The documented protocol is in
[Sarvam Chat Completion V2](https://docs.sarvam.ai/api-reference/chat/chat-completions-v2)
and [Sarvam tool calling](https://docs.sarvam.ai/api/token-factory/chat-completions).
Private `reasoning_content` is never stored or emitted.
The provider returns `finish_reason` with every reply. `length` produces a
truncation outcome, an empty completion is rejected, and unexpected
termination or incomplete tool calls cannot become successful answers.

There is no hardcoded question-to-tool routing. The loop permits up to six
model iterations and ten tool calls per user turn, both configurable. Calls
run sequentially so multiple calls in one response remain ordered. Provider,
tool, and overall timeouts are separate. The provider retries a transient
connection, rate, or server error once and has SDK retries disabled. Exact
repeated completed MCP calls stop the turn; a failed transport call may be retried
within the existing call and iteration budgets. One provider timeout covers
both attempts and retry delay. Malformed JSON, unknown tools, or invalid
arguments become bounded tool errors that the model can repair. MCP execution
errors also become tool observations. Domain statuses such as `infeasible`
and `insufficient_evidence` remain normal structured results. Cancellation
propagates and context managers close resources.

Each turn emits request ID, iteration, provider timing and token usage when
available, validated tool arguments, tool timing, domain status or error
category, and total duration. Full tool results are retained separately for
future UI rendering; model observations cap large row lists. The session
keeps the last six user/assistant turns plus a structured prior recommendation,
selected run IDs, verified run/hardware associations, and explicit prices.
For a same-model/profile follow-up, named updates change only the stated
constraint and retain the others. Explicit removal drops the named constraint.
A new task phrase resets state, while a different model/profile does not
inherit the old recommendation. The model still selects tools.

The grounding check reads full structured results, separately from the
model's prose. A catalog call contributes no latency evidence, and an
infeasible result contributes no positive measured candidate. It checks
common latency, throughput, cost, and run ID claims against successful
analytical results with a small rounding tolerance. User-stated limits can
appear in clarifying questions and clearly labeled constraint references.
One bounded correction can use tool evidence; if it still fails, the agent
returns a deterministic grounded fallback. Tool observations are compacted as
data before JSON serialization, retaining status, warnings, key counts and
run IDs. Full results remain available in `AgentResult.tool_results`.

These checks deterministically prevent the reviewed fabricated $9999/month,
catalog-only 999 ms, infeasible 1001 rps, and invented model-supplied price
cases. They do not prove every free-text claim. Unitless numbers, subtle
cross-row attribution, qualitative comparisons, and incomplete caveats can
still depend on model quality. The live smoke applies an additional task-level
check for a qualifying benchmark and an answer that cites its run ID.
Each chat owns a separate `AgentSession`; callers should serialize turns for
one session. Concurrent turns sharing one session are outside this checkpoint.

## Verification at this checkpoint

The default suite uses a scripted model with the actual MCP server and
database. It covers single and multiple calls, call IDs, recommendation then
cost, invalid and misplaced arguments, unknown tools, repeated calls,
iteration and call budgets, provider timeout, connection failure, domain
outcomes, and follow-up context. A mock HTTP transport checks the Sarvam
request shape. Reliability regressions test fabricated numeric claims,
legitimate clarification, price provenance, the exact 200-to-150 ms follow-up,
constraint removal and reset, termination reasons, retry deadlines, safe
compaction, and false-positive live smoke results. The Phase 3 finalization
suite passed **49 tests** locally with `uv run pytest -q` on 2026-12-13.
`python -m infera.live_smoke` is the
optional credited test.
No live Sarvam call was run because `SARVAM_API_KEY` was unavailable in this
workspace. Provider acceptance of the normalized function schemas and
model-selected behavior therefore remain live verification items.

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
- [x] Implement the Sarvam adapter and bounded model-selected tool loop.
- [ ] Deliver a browser client, Compose startup, README, demo, and interview check.

## Recommended next milestone

Run the optional credited live smoke with a real key and inspect its events and
structured evidence. If the normalized schemas are accepted and the answer
passes task-level evaluation, the next build milestone is a minimal browser
client and startup packaging. Controlled comparison remains a later analytical
extension.
