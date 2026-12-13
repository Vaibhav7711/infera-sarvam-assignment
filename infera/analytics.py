"""Deterministic benchmark analytics, independent of MCP and the model provider."""

from __future__ import annotations

import re
from typing import Any

from .database import DATASET_VERSION
from .models import BenchmarkQuery, CostRequest, RecommendationRequest
from .repository import BenchmarkRepository


RUN_COLUMNS = """
    run_id, model, hardware, engine, tensor_parallelism, profile, concurrency,
    num_requests, request_throughput, output_token_throughput,
    p99_ttft_ms, p99_tpot_ms, p99_itl_ms, p99_e2el_ms,
    inferred_completion_fraction, partial_completion_inferred,
    zero_token_or_ttft_metric, zero_tpot_metric, zero_itl_metric,
    approximate_weight_memory_exceeds_vram
"""


def _gpu_count(hardware: str) -> int:
    suffix = re.search(r"x(\d+)$", hardware)
    return int(suffix.group(1)) if suffix else 1


def _result(
    status: str,
    data: Any,
    *,
    metadata: dict[str, Any] | None = None,
    assumptions: list[str] | None = None,
    warnings: list[str] | None = None,
) -> dict[str, Any]:
    return {
        "status": status,
        "data": data,
        "metadata": {
            "dataset_version": DATASET_VERSION,
            "source_file": "trace_replay/summary.parquet",
            **(metadata or {}),
        },
        "assumptions": assumptions or [],
        "warnings": warnings or [],
    }


class BenchmarkAnalytics:
    def __init__(self, repository: BenchmarkRepository):
        self.repository = repository

    def get_catalog(self, model: str | None = None) -> dict[str, Any]:
        fields = {}
        for name in ("model", "hardware", "engine", "profile", "concurrency"):
            fields[name] = [
                row[name]
                for row in self.repository.fetch(
                    f"SELECT DISTINCT {name} FROM benchmarks_raw "
                    f"{'WHERE model = ?' if model else ''} ORDER BY {name}",
                    [model] if model else [],
                )
            ]
        counts = self.repository.one(
            """
            SELECT COUNT(*) AS total_runs,
                COALESCE(SUM(CAST(partial_completion_inferred AS INTEGER)), 0) AS partial_completion_flags,
                COALESCE(SUM(CAST(zero_token_or_ttft_metric AS INTEGER)), 0) AS zero_token_or_ttft_flags,
                COALESCE(SUM(CAST(zero_itl_metric AS INTEGER)), 0) AS zero_itl_flags,
                COALESCE(SUM(CAST(COALESCE(approximate_weight_memory_exceeds_vram, false) AS INTEGER)), 0)
                    AS approximate_memory_flags
            FROM benchmark_quality
            """ + (" WHERE model = ?" if model else ""),
            [model] if model else [],
        )
        if model:
            fields["profile_coverage"] = self.repository.fetch(
                "SELECT profile, COUNT(*) AS runs FROM benchmarks_raw "
                "WHERE model = ? GROUP BY profile ORDER BY profile",
                [model],
            )
        fields["metrics"] = [
            "request_throughput", "output_token_throughput", "p99_ttft_ms",
            "p99_tpot_ms", "p99_itl_ms", "p99_e2el_ms",
        ]
        return _result("success" if counts["total_runs"] else "no_matching_records", fields, metadata=counts)

    def query_benchmarks(self, request: BenchmarkQuery) -> dict[str, Any]:
        conditions: list[str] = []
        parameters: list[Any] = []
        for name in ("model", "profile", "hardware", "engine", "concurrency"):
            value = getattr(request, name)
            if value is not None:
                conditions.append(f"{name} = ?")
                parameters.append(value)
        if request.min_request_throughput is not None:
            conditions.append("request_throughput >= ?")
            parameters.append(request.min_request_throughput)
        if request.max_p99_ttft_ms is not None:
            conditions.append("p99_ttft_ms > 0 AND p99_ttft_ms <= ?")
            parameters.append(request.max_p99_ttft_ms)
        if request.max_p99_tpot_ms is not None:
            conditions.append("p99_tpot_ms > 0 AND p99_tpot_ms <= ?")
            parameters.append(request.max_p99_tpot_ms)
        if request.max_p99_e2el_ms is not None:
            conditions.append("p99_e2el_ms > 0 AND p99_e2el_ms <= ?")
            parameters.append(request.max_p99_e2el_ms)

        source = "benchmark_quality" if request.include_flagged else "benchmarks_validated"
        where = "WHERE " + " AND ".join(conditions) if conditions else ""
        total = self.repository.one(
            f"SELECT COUNT(*) AS count FROM {source} {where}", parameters
        )["count"]
        order = "DESC" if request.descending else "ASC"
        rows = self.repository.fetch(
            f"SELECT {RUN_COLUMNS} FROM {source} {where} "
            f"ORDER BY {request.sort_by} {order}, run_id ASC LIMIT ? OFFSET ?",
            [*parameters, request.limit, request.offset],
        )
        warnings = []
        if any(row["partial_completion_inferred"] for row in rows):
            warnings.append("Some runs imply fewer completed requests than requested.")
        if any(row["zero_token_or_ttft_metric"] or row["zero_itl_metric"] for row in rows):
            warnings.append("Some returned metric values are zero and may be unavailable.")
        if any(row["approximate_weight_memory_exceeds_vram"] for row in rows):
            warnings.append("Some runs have approximate BF16 weight size above listed GPU memory; offloading is unknown.")
        return _result(
            "success" if total else "no_matching_records",
            rows,
            metadata={"matched_records": total, "returned_records": len(rows), "offset": request.offset},
            warnings=warnings,
        )

    def estimate_deployment_cost(self, request: CostRequest) -> dict[str, Any]:
        rows = self.repository.fetch(
            f"SELECT {RUN_COLUMNS} FROM benchmark_quality WHERE run_id = ?",
            [request.run_id],
        )
        if not rows:
            return _result("no_matching_records", None)
        run = rows[0]
        price = request.hourly_usd
        price_source = "user supplied"
        if price is None:
            stored = self.repository.fetch(
                "SELECT hourly_usd, source FROM gpu_pricing WHERE hardware = ?",
                [run["hardware"]],
            )
            if not stored:
                return _result(
                    "missing_data", {"run_id": request.run_id, "hardware": run["hardware"]},
                    warnings=["No hourly price is available for this hardware configuration."],
                )
            price, price_source = stored[0]["hourly_usd"], stored[0]["source"]

        effective_seconds = 3600 * request.utilization
        data = {
            "run_id": request.run_id,
            "hardware": run["hardware"],
            "measured_request_throughput": run["request_throughput"],
            "measured_output_token_throughput": run["output_token_throughput"],
            "hourly_usd": price,
            "monthly_usd": price * request.operating_hours_per_month,
            "usd_per_1000_requests": price * 1000 / (run["request_throughput"] * effective_seconds),
            "usd_per_million_output_tokens": (
                price * 1_000_000 / (run["output_token_throughput"] * effective_seconds)
                if run["output_token_throughput"] > 0 else None
            ),
            "price_source": price_source,
        }
        warnings = []
        if run["partial_completion_inferred"]:
            warnings.append(
                "This run implies incomplete requests; per-unit cost uses its successful-request throughput."
            )
        if run["output_token_throughput"] <= 0:
            warnings.append("Output-token throughput is unavailable, so token unit cost is unavailable.")
        return _result(
            "success", data,
            assumptions=[
                f"The full hardware configuration costs ${price}/hour for {request.operating_hours_per_month} operating hours.",
                f"Usage is {request.utilization:.0%} of measured throughput during those hours.",
            ],
            warnings=warnings,
        )

    def recommend_deployment(self, request: RecommendationRequest) -> dict[str, Any]:
        raw_count = self.repository.one(
            "SELECT COUNT(*) AS count FROM benchmarks_raw WHERE model = ? AND profile = ?",
            [request.model, request.profile],
        )["count"]
        if not raw_count:
            return _result("no_matching_records", [], metadata={"matched_records": 0})

        candidates = self.repository.fetch(
            f"SELECT {RUN_COLUMNS} FROM benchmarks_validated WHERE model = ? AND profile = ?",
            [request.model, request.profile],
        )
        quality_excluded = raw_count - len(candidates)
        eligible = []
        for run in candidates:
            if request.concurrency is not None and run["concurrency"] != request.concurrency:
                continue
            if request.allowed_hardware is not None and run["hardware"] not in request.allowed_hardware:
                continue
            if request.allowed_engines is not None and run["engine"] not in request.allowed_engines:
                continue
            if request.max_gpu_count is not None and _gpu_count(run["hardware"]) > request.max_gpu_count:
                continue
            if request.min_request_throughput is not None and run["request_throughput"] < request.min_request_throughput:
                continue
            if request.max_p99_ttft_ms is not None and run["p99_ttft_ms"] > request.max_p99_ttft_ms:
                continue
            if request.max_p99_tpot_ms is not None and run["p99_tpot_ms"] > request.max_p99_tpot_ms:
                continue
            if request.max_p99_itl_ms is not None and (run["zero_itl_metric"] or run["p99_itl_ms"] > request.max_p99_itl_ms):
                continue
            if request.max_p99_e2el_ms is not None and run["p99_e2el_ms"] > request.max_p99_e2el_ms:
                continue
            run["gpu_count"] = _gpu_count(run["hardware"])
            eligible.append(run)

        if not eligible:
            return _result(
                "infeasible", [],
                metadata={"matched_records": raw_count, "quality_excluded": quality_excluded, "qualifying_records": 0},
                warnings=["No validated measured run satisfies all supplied constraints."],
            )

        prices = {
            row["hardware"]: row["hourly_usd"]
            for row in self.repository.fetch("SELECT hardware, hourly_usd FROM gpu_pricing")
        }
        prices.update(request.hourly_prices_usd)
        for hardware, price in prices.items():
            if price <= 0:
                raise ValueError(f"Hourly price for {hardware} must be positive")
        missing_price_hardware = sorted({
            run["hardware"] for run in eligible if run["hardware"] not in prices
        })
        for run in eligible:
            run["hourly_usd"] = prices.get(run["hardware"])
        warnings = []
        if request.objective == "min_hourly_cost":
            eligible = [run for run in eligible if run["hourly_usd"] is not None]
            if missing_price_hardware:
                warnings.append(
                    "Cost ranking covers priced configurations only; missing prices for: "
                    + ", ".join(missing_price_hardware)
                )
            if not eligible:
                return _result(
                    "missing_data", [],
                    metadata={"matched_records": raw_count, "quality_excluded": quality_excluded},
                    warnings=warnings,
                )
            eligible.sort(key=lambda run: (run["hourly_usd"], -run["request_throughput"], run["run_id"]))
        else:
            eligible.sort(key=lambda run: (-run["request_throughput"], run["p99_e2el_ms"], run["run_id"]))

        selected = eligible[: request.limit]
        for run in selected:
            run["constraint_margins"] = {
                "request_throughput_above_min": (
                    run["request_throughput"] - request.min_request_throughput
                    if request.min_request_throughput is not None else None
                ),
                "p99_ttft_ms_below_max": (
                    request.max_p99_ttft_ms - run["p99_ttft_ms"]
                    if request.max_p99_ttft_ms is not None else None
                ),
                "p99_e2el_ms_below_max": (
                    request.max_p99_e2el_ms - run["p99_e2el_ms"]
                    if request.max_p99_e2el_ms is not None else None
                ),
            }
        return _result(
            "partial_coverage" if request.objective == "min_hourly_cost" and missing_price_hardware else "success",
            selected,
            metadata={
                "matched_records": raw_count,
                "quality_excluded": quality_excluded,
                "qualifying_records": len(eligible),
                "returned_records": len(selected),
                "missing_price_hardware": missing_price_hardware if request.objective == "min_hourly_cost" else [],
            },
            assumptions=["Each candidate is a recorded run for the selected model and workload profile."],
            warnings=warnings,
        )
