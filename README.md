# Infera

Infera is an inference benchmark copilot for ML platform engineers. It includes
deterministic DuckDB analytics, an independent read-only MCP server, and a
bounded chat agent exposed through FastAPI. Sarvam Token Factory is the default
model provider. A frontend has not been implemented.

The bundled AgentPerfBench `trace_replay` snapshot contains 2,932 benchmark
runs. The analytical layer can retrieve runs, report data quality, estimate
costs from a sourced two-configuration Lambda Cloud snapshot or supplied
hourly rates, and rank measured configurations under performance constraints.
Cost rankings report incomplete price coverage.

## Start with Docker Compose

Docker Desktop or a compatible Docker Engine with Compose is required. Copy
`.env.example` to a local `.env` and set `SARVAM_API_KEY`, or export the key in
your shell. The production command is:

```sh
docker compose up --build
```

For an offline demonstration with predetermined tool-call scenarios, explicitly
select the scripted provider:

```sh
INFERA_PROVIDER=scripted docker compose up --build
```

Compose starts exactly two backend services. `chat-service` publishes port
`8000` and is the only service that receives `SARVAM_API_KEY`. `mcp-server`
listens at `http://mcp-server:8001/mcp` on the internal Compose network; it
publishes no host port and initializes embedded DuckDB from the bundled data.
The chat service starts after MCP is healthy. Both services have health checks.
Images use Python 3.12 and the locked dependencies in `uv.lock`; the same
Dockerfile builds for Apple Silicon ARM64 and Linux AMD64.

`GET /api/health` reports that the chat process is running. `GET /api/ready`
checks provider configuration and live MCP tool discovery; without a Sarvam key
in production mode it returns `503` and never falls back to scripted mode.

Create a session with the first chat request and reuse its `session_id`:

```sh
curl -s http://localhost:8000/api/chat \
  -H 'Content-Type: application/json' \
  -d '{"question":"Find the cheapest measured Llama-3.1-8B chat-medium run with at least 5 requests per second and P99 TTFT under 200 ms"}'
```

The response contains `status`, `answer`, `evidence`, `request_id`,
`provider_mode`, `session_id`, and safe `tool_executions` summaries. It excludes
credentials, private reasoning, raw exception messages, and tool arguments.
To continue, send the returned `session_id` in the next `POST /api/chat` body.
Clear its analysis with:

```sh
curl -s http://localhost:8000/api/session/reset \
  -H 'Content-Type: application/json' \
  -d '{"session_id":"RETURNED_SESSION_ID"}'
```

Sessions live in chat-service memory, expire after one hour of inactivity by
default, and are capped at 500. History is bounded and turns for one session
run serially. Restarting the service clears sessions. `INFERA_SESSION_TTL_SECONDS`
and `INFERA_MAX_SESSIONS` configure the bounds.

For the scripted demo, include `"scenario":"cheapest_single_gpu"` in the
first request. Then send `"scenario":"revise_ttft"` and
`"scenario":"cost"` with the same session ID. The cost scenario uses the
current selected run. Revisions and cost requests without an active selection
return `409`. Scripted mode uses actual MCP and DuckDB results; it does not
interpret arbitrary natural language.

## Validate the implementation

Install [uv](https://docs.astral.sh/uv/getting-started/installation/) and run:

```sh
uv sync --group dev
uv run pytest -q
```

The 68-test offline suite covers the source import, quality flags,
recommendation and pricing behavior, strict MCP validation, real Streamable
HTTP discovery and invocation, staged state rollback, regression cases, and
the FastAPI session flow. It checks the OpenAI-compatible Sarvam request with a
mock transport and uses no model credits.

## Run the MCP server

```sh
uv run python -m infera.mcp_server
```

It listens at `http://127.0.0.1:8001/mcp`. The server initializes DuckDB from
the bundled dataset and pricing snapshot before serving requests. No Sarvam
key is needed. `INFERA_DB_PATH`, `INFERA_MCP_HOST`, and `INFERA_MCP_PORT` can
override the defaults.

From a second terminal, inspect all live tool schemas and call a tool:

```sh
uv run python -m infera.mcp_smoke
uv run python -m infera.mcp_smoke --tool recommend_deployment --args '{"request":{"model":"Llama-3.1-8B","profile":"chat-medium","min_request_throughput":5,"max_p99_ttft_ms":200,"objective":"min_hourly_cost","limit":1}}'
```

The client prints the negotiated protocol version, discovered tool definitions,
and structured result. The cost example reports the priced winner and the
unpriced configurations it cannot rank.

## Production chat through Sarvam

With the MCP server running in one terminal, set `SARVAM_API_KEY` and keep
`INFERA_PROVIDER=sarvam` (the default) in the shell environment. Run in another:

```sh
uv run python -m infera.chat_cli --events
```

The optional credited live smoke asks for a measured recommendation and exits
successfully only when a relevant analytical tool returns a qualifying run and
the final answer cites that run ID:

```sh
uv run python -m infera.live_smoke
```

Missing credentials produce an error. The application never switches to scripted
mode automatically. No live Sarvam call has been verified in this workspace.

## Offline development chat

Run the same MCP server, then select a scripted scenario explicitly:

```sh
INFERA_PROVIDER=scripted uv run python -m infera.chat_cli --scenario cheapest_single_gpu --events
```

This provider sends predetermined tool-call *requests* through normal MCP
discovery and execution. All benchmark values, rankings and costs come from
DuckDB. The terminal labels every answer as scripted development mode. The
input text is recorded as the turn prompt; it is not interpreted as natural
language. Enter `/scenario revise_ttft` after the first recommendation to
exercise a follow-up, or choose `catalog` and `cost`. This is an offline
integration workflow, not a replacement chatbot.

`INFERA_MCP_URL` changes the MCP endpoint. The CLI keeps the last six user and
assistant turns and structured active constraints and selection. The model
chooses `new` for an independent recommendation or `revise` with explicit
changes/removals for a follow-up. Enter `/reset` to clear the session. To
supply a supplier rate, explicitly enter `/price H100 6.00` or
`/run-price 23f0b13a6567 7.00`. A customer's hourly *budget* can be discussed
without creating a supplier price override. Model tool calls cannot set those
override fields. The key stays in the environment and is never written to the
repository. See [.env.example](.env.example) for configuration names.

See [architecture](ARCHITECTURE.md), [data source](data/SOURCE.md),
[column profile](data/PROFILE.md), and the
[pricing snapshot](data/gpu_pricing_snapshot.csv) for decisions and provenance.
