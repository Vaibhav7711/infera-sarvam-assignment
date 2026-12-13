# Infera

Infera is a chat app for **ML platform engineers deciding which inference
deployment to test next**, the person who would otherwise filter a benchmark
spreadsheet by model, workload, GPU and latency columns. Ask in plain language;
the model picks read-only MCP tools, DuckDB computes every number, and the web
client shows the answer as recommendation cards, ranked tables, cost breakdowns
and expandable evidence with run IDs and tool timings.

The bundled AgentPerfBench `trace_replay` snapshot has **2,932 benchmark runs**
across 9 models, 14 hardware configurations, 2 serving engines and 17 workload
profiles. It loads into DuckDB automatically on first startup. Hourly prices
come from a sourced two-row Lambda Cloud snapshot (A100-40GB and H100); other
hardware is reported as unpriced rather than guessed.

## Run it

Prerequisites: Docker with Compose, and a Sarvam Token Factory key.

```sh
cp .env.example .env        # then set SARVAM_API_KEY in .env (never commit it)
docker compose up --build
```

Open **http://localhost:8000**. That single port serves the web client and the
chat API. Compose runs exactly two services: `chat-service` (FastAPI, the
compiled React client, the model loop) and an internal `mcp-server` (read-only
MCP tools with embedded DuckDB) that publishes no host port.

### Provider modes

The provider is always chosen explicitly with `INFERA_PROVIDER`; Infera never
switches providers or falls back on its own. A missing key makes `/api/ready`
and `/api/chat` return `503` and the client shows the provider as not configured.

| Mode | Model | Key | Use |
| --- | --- | --- | --- |
| `sarvam` (default) | DeepSeek V4.1 Flash (`deepseekv4.1-flash-1017`) via Sarvam Token Factory | `SARVAM_API_KEY` | Production |
| `groq` | `openai/gpt-oss-120b` via Groq | `GROQ_API_KEY` | Temporary live development |
| `scripted` | none | none | Offline demo |

```sh
INFERA_PROVIDER=groq docker compose up --build      # with GROQ_API_KEY in .env or the shell
INFERA_PROVIDER=scripted docker compose up --build  # offline, no key
```

The client labels the active provider in the header and sidebar. **Scripted
Demo Mode** disables free text and offers five buttons: recommend, tighten TTFT,
estimate monthly cost, P99 TTFT summary and coverage by profile. Each sends fixed tool calls
through real MCP discovery and execution. The results are real DuckDB output;
nothing interprets your wording. Follow-up buttons stay locked until the
session has a committed analysis.

## Questions to try

Expected results below were computed directly from DuckDB. A live model may
phrase things differently, but the cards and tables come from tool evidence.

1. **Lookup:** *Show the three highest-throughput Llama-3.1-8B chat-short runs
   on a single H100.*
   Expect `query_benchmarks` returning 3 of 10 matching validated runs:
   `9eaf63be8b63` (vllm, concurrency 80, 22.22 req/s, P99 TTFT 270.73 ms),
   `7a283af5f10f` (sglang, 80, 21.18 req/s, 164.51 ms) and
   `99df64a77ddb` (vllm, 40, 16.62 req/s, 132.83 ms).

2. **Rule and recommendation:** *Find the cheapest Llama-3.1-8B chat-medium
   deployment with at least 5 requests/s and P99 TTFT under 200 ms.*
   Expect `recommend_deployment` with the lowest-hourly-cost objective. It
   applies the quality policy (4 of 84 runs excluded), keeps the 17 runs that
   meet both limits, ranks the 5 priced ones, and selects `89d871970999`:
   A100-40GB, sglang, concurrency 80, 5.65 req/s, P99 TTFT 195.62 ms,
   $1.99/hour. Status is **partial price coverage**, because 12 qualifying
   runs on A100-40GBx2/x4/x8 and H100x2 have no price.
   - *Follow-up:* "Tighten TTFT to 150 ms." The revision keeps the other
     constraints and selects `23f0b13a6567` (H100, sglang, 10.45 req/s,
     120.25 ms, $4.89/hour).
   - *Then:* "What would that cost per month?" Expect $3,569.70 (730 h ×
     $4.89), $0.130 per 1,000 requests and $0.45 per million output tokens.

3. **Group summary:** *How many recorded and validated runs does each workload
   profile have?*
   Expect `get_catalog` with per-profile counts totalling 2,932 recorded and
   2,060 validated runs. For example, chat-medium has 377 recorded and 335
   validated. All seven osworld, swebench and terminalbench profiles have 0
   validated runs.

4. **The data can't answer:** *What is the P95 TTFT for Llama-3.1-8B on H100?*
   The dataset records per-run P99, P90, median and mean latencies, but no
   P95. Expect Infera to say P95 is not recorded and offer the P99 summary
   instead, without inventing a number. If you reply *ok*, expect
   `summarize_benchmarks` over all matching validated runs: 101 runs across 10
   workload profiles. Minimum 28.22 ms, median 180.31 ms, maximum
   22,616.30 ms, broken down by profile. These are statistics across
   run-level P99 values, not request-level percentiles.

## Run the tests

```sh
uv sync --group dev
uv run pytest -q
```

The 93-test offline suite needs no model credits. It runs the real MCP server
over Streamable HTTP against DuckDB. **The rule on a small, known input** is
`tests/test_analytics.py::test_small_fixture_rule_changes_when_latency_limit_changes`:
a four-run fixture whose recommendation changes when the latency limit crosses
3 seconds.

Other checks against known data:
- recommendation and cost regressions on the full dataset;
- catalog profile counts (`tests/test_phase4.py`);
- the browser evidence allow-list;
- session capacity, rate-limit handling and the Groq request shape, checked
  with a mock transport;
- the P99 TTFT summary and the P95 → "ok" conversation (`tests/test_phase41.py`);
- an invented "$9,999" monthly cost that is never shown.

Frontend unit tests (6 vitest tests of result selection and lead sentences),
type checks and production build:

```sh
cd frontend && npm ci && npm test && npm run build
```

## Check an answer against the data

Every response's **Tool execution** panel lists the MCP tool, status, latency
and call ID. **Supporting evidence** lists run IDs, selection counts and
assumptions. The chat-service terminal logs each tool call with its validated
arguments and returned run IDs:

```sh
docker compose logs -f chat-service
```

To re-run the same tool call directly, bypassing the model, use the MCP
client inside the chat container:

```sh
docker compose exec chat-service python -m infera.mcp_smoke --url http://mcp-server:8001/mcp \
  --tool recommend_deployment \
  --args '{"request":{"model":"Llama-3.1-8B","profile":"chat-medium","min_request_throughput":5,"max_p99_ttft_ms":200,"objective":"min_hourly_cost","limit":3}}'
```

Or query DuckDB directly:

```sh
uv run python -c "import duckdb; print(duckdb.connect('data/infera.duckdb', read_only=True).sql(\"SELECT run_id, hardware, engine, request_throughput, p99_ttft_ms FROM benchmarks_validated WHERE model='Llama-3.1-8B' AND profile='chat-medium' AND request_throughput >= 5 AND p99_ttft_ms <= 200 ORDER BY request_throughput DESC\"))"
```

Change a detail, such as the profile, the TTFT limit or the hardware, in
either command to check a modified question.

## API

`POST /api/chat` takes `{"question", "session_id"?, "scenario"?}`.

| Response field | Contents |
| --- | --- |
| `answer` | Deterministic text summary |
| `explanation` | The model's prose, filtered sentence by sentence. Measurements, prices and rankings are dropped; limitations, clarifications and supported counts are kept. `null` when nothing remains. |
| `evidence` | Allow-listed measured fields, metadata, warnings and assumptions per tool result |
| `tool_executions` | Tool name, status, latency and call ID |
| `active_analysis` | Committed constraints and selected run IDs |
| `diagnostics` | Fixed labels for grounding checks, failures and retries, shown in an expandable panel |
| `status`, `request_id`, `provider_mode`, `session_id` | Turn status and identifiers |

Other endpoints:
- `POST /api/session/reset` clears a session's analysis.
- `GET /api/info` reports the provider, scripted scenarios and dataset summary.
- `GET /api/health` and `GET /api/ready` support the container health checks.

Sessions live in memory, expire after one hour of inactivity, and are capped
at 500. A rejected first request does not consume a session slot. The browser
keeps transcripts in local storage. If a server session has expired, the
transcript stays and the next question starts a fresh analysis session.

## Development without Docker

```sh
uv run python -m infera.mcp_server                                  # terminal 1, port 8001
INFERA_PROVIDER=scripted uv run python -m infera.chat_api           # terminal 2, port 8000
cd frontend && npm run dev                                          # optional: Vite on 5173, proxies /api
```

The terminal client (`uv run python -m infera.chat_cli --events`) and the
credited live smoke (`INFERA_PROVIDER=groq uv run python -m infera.live_smoke`)
use the same agent.

See [architecture](ARCHITECTURE.md), [design decisions](DESIGN.md),
[data source](data/SOURCE.md), [column profile](data/PROFILE.md) and the
[pricing snapshot](data/gpu_pricing_snapshot.csv).
