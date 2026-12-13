# Infera

Infera is an in-progress inference benchmark copilot for ML platform engineers.
This repository currently contains the data and deterministic analytics
foundation. The chat client, MCP server, Sarvam model integration, and Docker
Compose startup are planned next.

The bundled AgentPerfBench `trace_replay` snapshot contains 2,932 benchmark
runs. The analytical layer can retrieve runs, report data quality, estimate
costs from explicitly supplied hourly rates, and rank measured configurations
under performance constraints. Cost rankings report incomplete price coverage.

## Validate the current checkpoint

Install [uv](https://docs.astral.sh/uv/getting-started/installation/) and run:

```sh
uv sync --group dev
uv run pytest -q
```

The seven offline tests cover the source import, quality flags, a four-run
recommendation fixture, missing prices, and a regression scenario. They use no
model credits. DuckDB is initialized automatically by
`infera.database.initialize_database` when called by the service. The future
MCP server will call it on startup.

See [architecture](ARCHITECTURE.md), [data source](data/SOURCE.md), and
[column profile](data/PROFILE.md) for decisions, provenance, and limitations.
