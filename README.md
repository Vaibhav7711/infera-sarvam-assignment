# Infera

Infera is an in-progress inference benchmark copilot for ML platform engineers.
This repository contains the data and deterministic analytics foundation and
an independent read-only MCP server. The chat client, Sarvam model integration,
and Docker Compose startup are planned next.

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

The offline suite covers the source import, quality flags, a four-run
recommendation fixture, pricing, categorical validation, and real MCP
discovery and invocation over Streamable HTTP. It uses no model credits.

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

See [architecture](ARCHITECTURE.md), [data source](data/SOURCE.md),
[column profile](data/PROFILE.md), and the
[pricing snapshot](data/gpu_pricing_snapshot.csv) for decisions and provenance.
