# Infera architecture — Phase 3.1

## User and decision

An ML platform engineer shortlists measured inference serving configurations
for further testing. The user supplies a model, workload profile and constraints.
The answer must identify recorded runs, quality caveats and price provenance.
Benchmark throughput is not a production capacity guarantee.

## Data and analytical boundary

The bundled AgentPerfBench `trace_replay` Parquet snapshot has 2,932 run
summaries. DuckDB imports it idempotently, preserves all raw rows and exposes
quality and validated views. The recommendation policy excludes incomplete,
zero token/TTFT or TPOT, and approximate weight-memory flagged runs. Missing
ITL excludes a run only when ITL is required. Inferred completion and memory
flags are warnings, not proof of failed execution or impossible hardware.

Four deterministic tools expose catalog, bounded benchmark retrieval,
constrained recommendation and cost estimation. They use parameterized queries
and structured `status`, `data`, `metadata`, `assumptions`, and `warnings`.
Domain outcomes such as `infeasible`, `insufficient_evidence` and
`missing_data` remain distinct from protocol failures.

The dataset has no rental rates. A versioned Lambda Cloud snapshot observed
2026-12-13 supplies A100-40GB at $1.99/hour and H100 at $4.89/hour. Both
recommendation and cost estimation apply exact run rate, then hardware rate,
then snapshot, then missing price. Cost estimation resolves run-to-hardware
inside analytics, so identical direct requests produce identical results
regardless of conversation history. Run and hardware overrides remain
available to direct analytical clients but cannot be model-generated.

## MCP and provider topology

The independent read-only MCP server uses the official Python SDK 2.3.0 with
stateless Streamable HTTP and JSON responses. The client negotiates protocol
capabilities, discovers every tool page, caches definitions for a connection,
then refreshes after reconnecting. It calls tools through MCP, not direct
analytics imports. A transport-specific HTTP client ignores proxy variables
for internal MCP traffic; external Sarvam traffic retains normal proxy behavior.

SDK middleware rejects unknown outer tool arguments before the SDK can drop
them. Discovered root schemas advertise `additionalProperties: false`, and
nested Pydantic models forbid extras. The chat gateway validates model
arguments and resolved MCP arguments against their respective JSON schemas.

`SarvamProvider` is the default production provider. It uses the OpenAI Python
client with `https://api.sarvam.ai/v2`, model
`deepseekv4.1-flash-1017`, Bearer authentication from `SARVAM_API_KEY`, and
`POST /v2/chat/completions` with `messages`, discovered function `tools`,
`tool_choice="auto"` and `max_tokens=2048`. Assistant tool-call messages and
tool-call IDs are preserved before the next model invocation. Private
`reasoning_content` is neither stored nor emitted. The implementation follows
[Sarvam Chat Completion V2](https://docs.sarvam.ai/api-reference/chat/chat-completions-v2)
and [Sarvam tool calling](https://docs.sarvam.ai/api/token-factory/chat-completions).

`INFERA_PROVIDER=scripted` explicitly selects offline development scenarios.
Those scripts contain tool-call requests and generic explanations, never
benchmark answers. They exercise normal MCP discovery, execution and DuckDB.
Responses and completion events identify scripted mode. Missing Sarvam
credentials fail in production mode; there is no automatic fallback.

## Structured conversation and trust boundaries

The registry retains the original MCP schemas. The provider adapter inlines
local `$defs` and flattens the single `request` wrapper. For recommendations it
derives `operation=new|revise` and an optional `remove` list from the discovered
fields. `new` requires model and profile and starts an independent analysis.
`revise` requires an active analysis, inherits omitted fields, applies explicit
changes, and deletes explicit removals. Conflicting, unknown or invalid
operations fail before MCP execution. The resolved request is checked against
the original MCP schema. The MCP server itself has no conversation state.

Each in-memory `AgentSession` holds committed active constraints, active
selected configurations, a bounded five-entry recommendation history,
explicit rates and recent user/assistant messages. Recommendation changes are
staged during a turn and committed only after a completed answer. Infeasible
results retain applied constraints but clear the active selection. Provider or
MCP infrastructure failure preserves the previous committed decision. `/reset`
explicitly clears a session; no regex extracts or rewrites user constraints.
Callers must keep sessions separate and serialize turns within one session.

Supplier rates are removed from model-facing tool schemas. The CLI records a
user's explicit `/price HARDWARE RATE` or `/run-price RUN_ID RATE` action, and
the agent injects the corresponding trusted values after model validation.
A customer's hourly budget is a constraint to interpret, not a supplier
override. The model still chooses tools and interprets natural language.

## Evidence-backed answers and bounded execution

`AgentResult.evidence` exposes analytical tool-call IDs, resolved constraints,
status, rows, coverage metadata, warnings and assumptions. The backend
deterministically renders measured metrics, selected rank, cost calculations,
price source and quality warnings from these structures. Model text may add a
nonnumeric explanation; model-authored numbers, hardware claims and rankings
are omitted from the displayed answer. This prevents a measurement from one
hardware configuration being attributed to another. Bounded correction and
grounded fallback still handle unsupported claims. Full tool results remain
separate for a future UI, while model observations are compact valid JSON.

The custom loop allows six model iterations and ten tool calls per turn by
default, with independent provider, tool and total deadlines. Sequential tool
execution preserves call IDs and order. One transient provider retry remains
inside a single provider timeout; SDK retries are disabled. Repeated completed
calls stop the turn, while failed transport calls may retry within the same
budgets. Truncated, empty and unexpectedly terminated provider responses are
never treated as successful final answers. Events include request ID,
iteration, validated arguments, timings, usage when available, domain status,
provider mode and error category.

The deterministic cards protect common numerical and attribution errors.
Qualitative explanation and model choice of `new` versus `revise` still depend
on model quality. A live provider may reject the adapted tool schemas or make
a poor tool choice; that remains unverified without credentials.

## Verification and next milestone

The complete offline suite passed **60 tests** with `uv run pytest -q` on
2026-12-13. It covers real MCP HTTP and DuckDB, schema discovery and strict
validation, state revision/removal/reset, staged rollback, infeasible selection
clearing, price precedence including first direct H100 estimate, cross-row
attribution, provider termination and deadlines, scripted mode, and session
isolation. An HTTP mock checks Sarvam request shape. No live Sarvam call was
run because `SARVAM_API_KEY` was unavailable.

Next, run the optional credited live smoke with a real key and inspect the
operation schema and evidence. After that verification, build the minimal
browser client and startup packaging. The frontend and advanced comparison
tool remain outside Phase 3.1.
