"""Independent read-only MCP server for Infera analytics."""

from __future__ import annotations

import os
from pathlib import Path
from typing import Annotated, Any

from mcp.server.mcpserver import MCPServer
from mcp.types import ToolAnnotations
from pydantic import Field

from .analytics import BenchmarkAnalytics
from .database import initialize_database
from .models import BenchmarkQuery, BenchmarkSummaryRequest, CostRequest, RecommendationRequest
from .mcp_validation import StrictToolArguments
from .repository import BenchmarkRepository


DEFAULT_DATABASE = Path(__file__).resolve().parents[1] / "data" / "infera.duckdb"
READ_ONLY = ToolAnnotations(
    readOnlyHint=True, destructiveHint=False, idempotentHint=True, openWorldHint=False
)


def create_server(database_path: Path = DEFAULT_DATABASE) -> MCPServer:
    """Initialize the snapshot before exposing tools over MCP."""
    initialize_database(database_path)
    analytics = BenchmarkAnalytics(BenchmarkRepository(database_path))
    server = MCPServer(
        "Infera",
        description="Read-only measured inference benchmark analytics",
        instructions=(
            "Use these tools for measured AgentPerfBench trace-replay data. "
            "Do not treat benchmark throughput as guaranteed production capacity. "
            "Cost answers require a recorded or user-supplied hardware price."
        ),
    )
    server.middleware.append(StrictToolArguments(server))

    @server.tool(
        description=(
            "Discover available models, hardware, engines, workload profiles, "
            "concurrency values and metrics, with recorded and validated run counts "
            "per workload profile. Use for dataset coverage or counts by profile, and "
            "before choosing or suggesting categorical values. "
            "Do not use for individual run measurements."
        ),
        annotations=READ_ONLY,
        structured_output=True,
    )
    def get_catalog(
        model: Annotated[str | None, Field(description="Optional exact catalog model identifier.")] = None,
    ) -> dict[str, Any]:
        return analytics.get_catalog(model)

    @server.tool(
        description=(
            "List individual measured benchmark runs with filters, sort order, and pagination. "
            "Use for run lookups and top-N lists of specific runs. For general performance "
            "questions (typical, range, or comparison across groups) use summarize_benchmarks; "
            "for constrained deployment decisions use recommend_deployment. "
            "Default quality_mode is validated. Exploratory mode includes flagged runs "
            "but excludes invalid values of the sorted metric. All mode exposes raw "
            "runs and sorts invalid metric values last. Latency limits use milliseconds."
        ),
        annotations=READ_ONLY,
        structured_output=True,
    )
    def query_benchmarks(request: BenchmarkQuery) -> dict[str, Any]:
        return analytics.query_benchmarks(request)

    @server.tool(
        description=(
            "Summarize one run-level metric across ALL matching measured runs: count, minimum, "
            "median and maximum, optionally grouped by workload profile, hardware, engine or "
            "concurrency. Use for general performance questions such as typical latency or "
            "throughput for a model, hardware or profile. Latency metrics are per-run P99, P90, "
            "median or mean values (no P95 exists); the statistics are across runs, not "
            "request-level percentiles. Not for listing individual runs."
        ),
        annotations=READ_ONLY,
        structured_output=True,
    )
    def summarize_benchmarks(request: BenchmarkSummaryRequest) -> dict[str, Any]:
        return analytics.summarize_benchmarks(request)

    @server.tool(
        description=(
            "Rank measured configurations for one model and workload profile under "
            "hard performance constraints. Throughput is requests per second and "
            "latency limits are milliseconds. The default objective maximizes "
            "throughput. Minimum hourly cost uses prices for the entire named hardware "
            "configuration and reports partial coverage if any qualifying price is "
            "missing. Use for deployment shortlists, not raw benchmark exploration."
        ),
        annotations=READ_ONLY,
        structured_output=True,
    )
    def recommend_deployment(request: RecommendationRequest) -> dict[str, Any]:
        return analytics.recommend_deployment(request)

    @server.tool(
        description=(
            "Estimate hourly, monthly, per-thousand-request, and per-million-output-token "
            "cost for one measured run. Explicit run rates override hardware rates, "
            "which override the source snapshot. Defaults are 730 operating "
            "hours per month and 100% utilization. Use for a known run ID, not to rank "
            "candidate configurations."
        ),
        annotations=READ_ONLY,
        structured_output=True,
    )
    def estimate_deployment_cost(request: CostRequest) -> dict[str, Any]:
        return analytics.estimate_deployment_cost(request)

    return server


def main() -> None:
    database_path = Path(os.environ.get("INFERA_DB_PATH", str(DEFAULT_DATABASE)))
    host = os.environ.get("INFERA_MCP_HOST", "127.0.0.1")
    port = int(os.environ.get("INFERA_MCP_PORT", "8001"))
    try:
        create_server(database_path).run(
            transport="streamable-http",
            host=host,
            port=port,
            stateless_http=True,
            json_response=True,
        )
    except KeyboardInterrupt:
        pass


if __name__ == "__main__":
    main()
