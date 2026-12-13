# Infera architecture — Phase 4.1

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

Five deterministic tools expose catalog, performance summary, bounded
benchmark retrieval, constrained recommendation and cost estimation.

`summarize_benchmarks` answers general performance questions. It reports
count, minimum, median and maximum of one run-level metric, computed in DuckDB
over all matching runs before group pagination. It accepts validated filters
and optional grouping by workload profile, hardware, engine or concurrency.
Latency metrics are per-run P99, P90, median or mean values; the dataset has
no P95. Statistics across runs are labelled as such and never presented as
request-level percentiles. Values that are zero or missing mean "not
measured", so they are excluded and counted. Tool descriptions and the system
prompt describe when each tool fits:
- general performance questions → `summarize_benchmarks`;
- run lookups → `query_benchmarks`;
- constrained decisions → `recommend_deployment`;
- cost → `estimate_deployment_cost`.

Selection stays with the model through dynamic MCP discovery; there is no
keyword routing. They use parameterized queries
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

Live providers share one `OpenAICompatibleProvider` adapter; each provider is a
small configuration (key variable, base URL, model, token budget), so
orchestration is never duplicated. `SarvamProvider` is the default production
provider. It uses the OpenAI Python client with `https://api.sarvam.ai/v2`, model
`deepseekv4.1-flash-1017`, Bearer authentication from `SARVAM_API_KEY`, and
`POST /v2/chat/completions` with `messages`, discovered function `tools`,
`tool_choice="auto"` and `max_tokens=2048`. Assistant tool-call messages and
tool-call IDs are preserved before the next model invocation. Private
`reasoning_content` is neither stored nor emitted. The implementation follows
[Sarvam Chat Completion V2](https://docs.sarvam.ai/api-reference/chat/chat-completions-v2)
and [Sarvam tool calling](https://docs.sarvam.ai/api/token-factory/chat-completions).

`INFERA_PROVIDER=groq` explicitly selects `GroqProvider`, a temporary live
development provider: `https://api.groq.com/openai/v1`, model
`openai/gpt-oss-120b`, Bearer authentication from `GROQ_API_KEY`,
`max_tokens=4096` because gpt-oss reasoning counts toward completion tokens, and
`include_reasoning=false` so private reasoning is never requested. A 429 is
waited out only when the provider's `retry-after` fits within the existing
per-call deadline (5 s for Sarvam, 20 s for Groq); otherwise the turn ends as
`rate_limited` without committing state. Connections use a 10 s connect
timeout. A timeout or connection error is retried once, and a second failure
ends the turn as `provider_unreachable`, also without committing state. A Groq
`tool_use_failed` 400 is
retried once. Model-facing schemas omit non-semantic JSON Schema `title`
keywords to save prompt tokens; validation still uses the original MCP schemas.

`INFERA_PROVIDER=scripted` explicitly selects offline development scenarios.
Those scripts contain tool-call requests and generic explanations, never
benchmark answers. They exercise normal MCP discovery, execution and DuckDB.
Responses and completion events identify scripted mode. A live mode without its
key fails readiness and chat with `503`; there is no automatic fallback between
any providers.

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
The FastAPI service keeps sessions separate and serializes turns within one
session using a per-session lock. Sessions have a sliding one-hour expiry and a
500-session cap by default; neither state nor history survives a restart.

Supplier rates are removed from model-facing tool schemas. The CLI records a
user's explicit `/price HARDWARE RATE` or `/run-price RUN_ID RATE` action, and
the agent injects the corresponding trusted values after model validation.
A customer's hourly budget is a constraint to interpret, not a supplier
override. The model still chooses tools and interprets natural language.

## Evidence-backed answers and bounded execution

`AgentResult.evidence` exposes tool-call IDs, resolved constraints, status,
rows, coverage metadata, warnings and assumptions for the three analytical tools
and `get_catalog`. Catalog evidence carries one row per workload profile with
recorded and validated run counts (the multi-record group summary) plus the
categorical lists; domain outcomes such as `invalid_input` carry `details`
instead of rows. The backend
deterministically renders measured metrics, selected rank, cost calculations,
price source and quality warnings from these structures. Model text may add a
explanation, returned separately as `AgentResult.explanation`. The filter works
sentence by sentence: sentences with standalone numbers, money, percentages or
ranking words are dropped, and so are markdown tables. Digits inside
identifiers (Llama-3.1-8B, H100, P95) do not count as claims, so a caveat such
as "P95 is not recorded" survives. The explanation is `None` only when nothing
is left. Model-authored numbers and rankings therefore never appear beside the
evidence cards. This prevents a measurement from one
hardware configuration being attributed to another. Bounded correction and
grounded fallback still handle unsupported claims. The grounding check accepts
some numbers that do not appear in the current question, but only next to
constraint wording ("under", "at least", "previously", ≤, ≥):
- limits from this turn's validated tool arguments;
- limits from the session's committed constraints;
- tool-computed constraint margins.

A follow-up can therefore restate "≥ 5 req/s" or "previously 200 ms" without
triggering a fallback, while invented measurements are still rejected. Full tool results remain
separate from model observations, which are compact valid JSON.

The custom loop allows six model iterations and ten tool calls per turn by
default, with independent provider, tool and total deadlines. Sequential tool
execution preserves call IDs and order. One transient provider retry remains
inside a single provider timeout; SDK retries are disabled. Repeated completed
calls stop the turn, while failed transport calls may retry within the same
budgets. Truncated, empty and unexpectedly terminated provider responses are
never treated as successful final answers. Events include request ID,
iteration, validated arguments, timings, usage when available, domain status,
provider mode and error category.

Non-success domain responses are rendered separately from successful benchmark
rows, so invalid input and insufficient evidence cannot be mistaken for runs.
Query answers include all available measured throughput and latency metrics,
including P99 TTFT, TPOT, ITL and end-to-end latency. An unresolved MCP
execution failure marks the turn `partial_failure` and prevents a staged
recommendation from becoming committed state, even if a prior tool succeeded.
Tool exceptions sent back to the model use safe error categories rather than
raw exception strings.

The deterministic cards protect common numerical and attribution errors.
Qualitative explanation and model choice of `new` versus `revise` still depend
on model quality. A live provider may reject the adapted tool schemas or make
a poor tool choice; that remains unverified without credentials.

## FastAPI, web client and Compose topology

`POST /api/chat` wraps the existing agent and returns `answer`, `explanation`,
structured `evidence`, `request_id`, `provider_mode`, `session_id`, `status`,
tool execution summaries and `active_analysis`. Browser evidence is an explicit
allow-list: measured metrics, price and provenance fields, selection counts,
warnings, assumptions and invalid-input details. Internal quality flags, source
file paths and supplier-rate override fields are dropped. Tool summaries carry
tool name, call ID, MCP latency, domain status and safe error category; raw tool
arguments, prompts, keys and private reasoning are never returned.
`active_analysis` is the committed session state (constraints and selected run
IDs), so the client enables follow-ups only when they are valid and shows that a
`partial_failure` or `rate_limited` turn left the previous selection in place.

Requests rejected before a turn runs (unknown scenario, missing credentials, a
scripted follow-up without state) never allocate a session; a session created
for a request that is then rejected is released. `POST /api/session/reset`
clears a known session. `GET /api/info` reports the provider (label, model,
whether its key is configured, whether it interprets natural language), the
scripted scenario catalogue with prerequisites, and a dataset summary fetched
once through `get_catalog` over MCP. `GET /api/health` checks the process;
`GET /api/ready` checks provider configuration and MCP discovery and reports the
discovered tool count. Each turn logs its MCP tool calls with validated
arguments, status, latency and returned run IDs to the chat-service terminal.

The web client is React, TypeScript, Vite, Tailwind CSS and Lucide, compiled to
static files and served by FastAPI at `/`, so the single entry point is
`http://localhost:8000`. It renders every number from `evidence`: a
recommendation card with measured metrics, constraint margins and price source;
a ranked comparison table; applied-constraint chips; a cost breakdown with
operating hours, utilization and price provenance; a per-profile coverage table;
outcome cards for infeasible, insufficient, missing and invalid results; quality
and incomplete-pricing warnings; and expandable supporting evidence and tool
execution panels. Model prose appears only as the separate `explanation`, rendered by
`react-markdown` with raw HTML disabled.

Each answer opens with deterministic lead sentences built from the evidence,
such as "P99 TTFT for Llama-3.1-8B on H100 across 101 validated runs …". Then
come the preserved explanation and the cards, and the view scrolls to the
start of each new answer. Every distinct successful analytical result is
shown, so two cost estimates stay side by side. An identical repeated request
keeps its latest result. A failure followed by a success of the same tool is
treated as a retry and shown only in supporting evidence. A catalog lookup
behind a clarification question becomes a collapsed "Dataset catalog
consulted" panel.

Grounding fallbacks and failures use short customer-facing wording. The
`diagnostics` field carries the grounding claim labels, failure categories and
exception classes for an expandable Diagnostics panel. Without analytical
evidence, factual sentences may cite only numbers from the question, applied
limits or catalog counts, and currency amounts must match a tool-computed
cost. Questions back to the user remain allowed. The
client keeps genuine transcripts in browser storage; when the server session has
expired it keeps the transcript, marks the context loss, and starts a fresh
session on the next question. Scripted mode replaces free text with scenario
buttons whose prompts state exactly what each fixed tool call does.

Compose has exactly two backend services. A multi-stage Dockerfile builds the
client in a Node stage on the build platform and copies the static output into
the Python image used by both services. `chat-service` publishes host port 8000
and alone receives `SARVAM_API_KEY` and `GROQ_API_KEY`. `mcp-server` binds to
0.0.0.0:8001 inside the Compose network without a published host port. Its
DuckDB database is initialized from the bundled Parquet and pricing files on
startup. The chat service targets `http://mcp-server:8001/mcp` and starts only
after the MCP health check succeeds. Locked dependency installation precedes
source copying to preserve build cache.

## Verification and remaining scope

On 2026-12-13 the offline suite passed **93 tests** with `uv run pytest -q`.
The frontend passed 6 vitest tests of result selection and lead sentences.
It covers everything below without model credits:
- the real MCP server over Streamable HTTP, DuckDB, discovery and strict
  validation;
- state revision, removal, reset and staged rollback;
- price precedence and cross-row attribution;
- provider termination and deadlines, including one empty-completion retry;
- scripted mode and session isolation;
- the Phase 3.2 regressions and the HTTP API.

Phase 4 tests add:
- the Groq request shape, using a mock transport;
- no fallback between providers;
- short-wait and surfaced rate limits, including Groq duration headers;
- the `tool_use_failed` retry;
- rate-limited and partially failed turns preserving the committed analysis;
- the separate explanation field;
- catalog profile counts against known data (2,932 recorded and 2,060
  validated);
- the browser evidence allow-list;
- rejected first requests not consuming session capacity;
- `/api/info`, static client serving, and model-facing schemas without titles.

Phase 4.1 tests add:
- the summary statistics against known data (101 runs, 10 profiles, 28.22 /
  180.31 / 22,616.30 ms), invariant under group pagination;
- the P95 → "ok" conversation;
- the invented "$9,999" monthly cost never being shown;
- clarification preservation, and supported counts and limitations surviving
  the explanation filter;
- Unicode-hyphen identifiers and dropped code blocks in explanations;
- constraint-aware grounding on follow-ups;
- `provider_unreachable` turns that change no state;
- diagnostics carrying labels, not model text.

The frontend passes `tsc --noEmit` and a production Vite build. On Apple
Silicon ARM64, the multi-stage Compose build started both services healthy.
`http://localhost:8000` served the client and API, and MCP had no host port.

Headless Chrome, driven by Playwright, verified the scripted workflow at
1440×900 and 390×844:
- recommendation, follow-up revision, monthly cost, coverage by profile, and
  reset;
- follow-up buttons locked until valid;
- transcript persistence across reload;
- recovery from stopping and restarting the MCP server;
- recovery after a chat-service restart dropped the server session;
- no browser console errors.

A UI harness, which replaced the model with fixed tool calls but used real
MCP, verified the live-mode paths:
- Enter and Shift+Enter;
- the lookup table, partial price coverage, and infeasible and invalid
  outcomes;
- rate-limit display;
- the "not applied" rendering of an incomplete turn's tool results.

Live Groq testing used `openai/gpt-oss-120b` through the Compose HTTP API.
Every returned evidence row was recomputed independently from DuckDB with the
model's validated arguments; there were no mismatches. The model chose the
correct tool and arguments for:
- catalog exploration;
- the constrained cost-objective recommendation;
- a `revise` follow-up to 150 ms;
- the monthly cost of the committed selection;
- an infeasible revision, which also cleared the selection;
- the per-profile group summary;
- the lookup;
- the question the data cannot answer (P95), which it declined without
  inventing a value.

Observed limitations:
- **Rate limits.** The development key's per-minute token quota rate-limited
  many turns, because one turn makes two or more calls of about 2.3K prompt
  tokens each. Affected turns ended `rate_limited` without committing state,
  and a later follow-up then correctly found no committed analysis.
- **Unsupported model prose.** Clarification questions sometimes cited model
  or profile names that are not in the catalog. Some final answers contained
  unsupported numeric claims, which the grounding check corrected or replaced
  with the deterministic fallback.
- **Network failures.** The `provider_failure` errors were `APITimeoutError`
  connect timeouts. During those windows, TCP connections to Groq's Cloudflare
  addresses took 3–5 s or timed out, from the host as well as the container.
  Such turns now end `provider_unreachable`, with a 10 s connect budget and
  one retry.

Phase 4.1 browser verification:
- **UI harness** (real MCP and DuckDB, fixed model replies):
  - the P95 → "ok" conversation rendered exactly 101 runs, 10 profiles and
    28.22 / 180.31 / 22,616.30 ms;
  - two cost estimates rendered side by side;
  - a mixed-model lookup gained a Model column;
  - the invented $9,999 was never shown;
  - an unknown model kept its explanation and collapsed the catalog;
  - the partially priced heading appeared;
  - each new answer started 16 px from the top of the view.
- **Scripted flow:** passed again on the rebuilt containers.
- **Live Groq:** the exact conversation could not run because both
  development keys had reached the 200K tokens-per-day limit, which refills
  continuously at about 139 tokens per minute.

Typical model-call latency was 1–4 s; turns that waited out a 429 took 15–30 s.

Not verified:
- No live Sarvam call: `SARVAM_API_KEY` remains unavailable.
- The Linux AMD64 runtime was not re-verified for this phase.
