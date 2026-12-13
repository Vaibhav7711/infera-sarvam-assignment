# Infera

Infera is an inference benchmark copilot for ML platform engineers. This
checkpoint contains deterministic DuckDB analytics, an independent read-only
MCP server, and a bounded DeepSeek V4.1 Flash chat agent through Sarvam Token
Factory. A frontend and Compose startup remain future work.

The bundled AgentPerfBench `trace_replay` snapshot contains 2,932 benchmark
runs. The analytical layer can retrieve runs, report data quality, estimate
costs from a sourced two-configuration Lambda Cloud snapshot or supplied
hourly rates, and rank measured configurations under performance constraints.
Cost rankings report incomplete price coverage.

## Validate the current checkpoint

Install [uv](https://docs.astral.sh/uv/getting-started/installation/) and run:

```sh
uv sync --group dev
uv run pytest -q
```

The offline suite covers the source import, quality flags, recommendation and
pricing behavior, strict MCP validation, real Streamable HTTP discovery and
invocation, and a scripted model driving the agent through the real MCP server.
It also checks the OpenAI-compatible HTTP request with a mock transport. It
uses no model credits.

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
