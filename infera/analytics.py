"""Deterministic benchmark analytics, independent of MCP and the model provider."""

from __future__ import annotations

import re
from typing import Any

from .database import DATASET_VERSION
from .models import BenchmarkQuery, BenchmarkSummaryRequest, CostRequest, RecommendationRequest
from .quality import combined_warnings, public_run, run_warnings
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

    def _validate_categories(self, selections: dict[str, Any]) -> dict[str, Any] | None:
        invalid = {}
        for field, selected in selections.items():
            if selected is None:
                continue
            catalog_field = field.removeprefix("allowed_")
            if field == "hourly_prices_usd":
                catalog_field = "hardware"
            elif catalog_field == "engines":
                catalog_field = "engine"
            elif catalog_field == "hardware":
                catalog_field = "hardware"
            valid_values = [
                row[catalog_field]
                for row in self.repository.fetch(
                    f"SELECT DISTINCT {catalog_field} FROM benchmarks_raw ORDER BY {catalog_field}"
                )
            ]
            selected_values = selected if isinstance(selected, list) else [selected]
            unknown = [value for value in selected_values if value not in valid_values]
            if unknown:
                invalid[field] = {"unknown": unknown, "valid_values": valid_values}
        if invalid:
            return _result(
                "invalid_input", {"invalid_fields": invalid},
                metadata={"reason": "unknown_categorical_value"},
            )
        return None

    def get_catalog(self, model: str | None = None) -> dict[str, Any]:
        invalid = self._validate_categories({"model": model})
        if invalid:
            return invalid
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
                COUNT(*) FILTER (
                    WHERE NOT partial_completion_inferred
                      AND NOT zero_token_or_ttft_metric
                      AND NOT zero_tpot_metric
                      AND NOT COALESCE(approximate_weight_memory_exceeds_vram, false)
                      AND request_throughput > 0 AND p99_e2el_ms > 0
                ) AS validated_runs,
                COALESCE(SUM(CAST(partial_completion_inferred AS INTEGER)), 0) AS partial_completion_flags,
                COALESCE(SUM(CAST(zero_token_or_ttft_metric AS INTEGER)), 0) AS zero_token_or_ttft_flags,
                COALESCE(SUM(CAST(zero_itl_metric AS INTEGER)), 0) AS zero_itl_flags,
                COALESCE(SUM(CAST(COALESCE(approximate_weight_memory_exceeds_vram, false) AS INTEGER)), 0)
                    AS approximate_memory_flags
            FROM benchmark_quality
            """ + (" WHERE model = ?" if model else ""),
            [model] if model else [],
        )
        fields["profile_coverage"] = self.repository.fetch(
            """SELECT raw.profile, COUNT(*) AS raw_runs,
                COUNT(validated.run_id) AS validated_runs
            FROM benchmarks_raw AS raw
            LEFT JOIN benchmarks_validated AS validated ON raw.run_id = validated.run_id
            """ + ("WHERE raw.model = ? " if model else "")
            + "GROUP BY raw.profile ORDER BY raw.profile",
            [model] if model else [],
        )
        fields["metrics"] = [
            "request_throughput", "output_token_throughput", "p99_ttft_ms",
            "p99_tpot_ms", "p99_itl_ms", "p99_e2el_ms",
        ]
        return _result("success" if counts["total_runs"] else "no_matching_records", fields, metadata=counts)

    def query_benchmarks(self, request: BenchmarkQuery) -> dict[str, Any]:
        invalid = self._validate_categories({
            "model": request.model, "profile": request.profile,
            "hardware": request.hardware, "engine": request.engine,
            "concurrency": request.concurrency,
        })
        if invalid:
            return invalid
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

        if request.quality_mode == "exploratory":
            conditions.append(f"{request.sort_by} > 0")
        source = "benchmarks_validated" if request.quality_mode == "validated" else "benchmark_quality"
        where = "WHERE " + " AND ".join(conditions) if conditions else ""
        total = self.repository.one(
            f"SELECT COUNT(*) AS count FROM {source} {where}", parameters
        )["count"]
        raw_total = self.repository.one(
            f"SELECT COUNT(*) AS count FROM benchmark_quality {where}", parameters
        )["count"]
        order = "DESC" if request.descending else "ASC"
        invalid_last = (
            f"CASE WHEN {request.sort_by} <= 0 THEN 1 ELSE 0 END ASC, "
            if request.quality_mode == "all" else ""
        )
        rows = self.repository.fetch(
            f"SELECT {RUN_COLUMNS} FROM {source} {where} "
            f"ORDER BY {invalid_last}{request.sort_by} {order}, run_id ASC LIMIT ? OFFSET ?",
            [*parameters, request.limit, request.offset],
        )
        warnings = combined_warnings(rows)
        if request.quality_mode != "validated":
            warnings.append("Exploratory measurements may fail recommendation quality checks.")
        status = "success" if total else "no_matching_records"
        if not total and request.quality_mode == "validated" and raw_total:
            status = "insufficient_evidence"
        reason = {
            "no_matching_records": "no_measured_runs_match_filters",
            "insufficient_evidence": "matching_runs_fail_quality_policy",
        }.get(status)
        return _result(
            status,
            [public_run(row) for row in rows],
            metadata={
                "raw_matching_records": raw_total,
                "quality_excluded_records": raw_total - total if request.quality_mode == "validated" else 0,
                "matched_records": total, "returned_records": len(rows),
                "offset": request.offset, "quality_mode": request.quality_mode,
                "reason": reason,
            },
            warnings=warnings,
        )

    def summarize_benchmarks(self, request: BenchmarkSummaryRequest) -> dict[str, Any]:
        """Count, minimum, median and maximum of one run-level metric across ALL matching runs."""
        invalid = self._validate_categories({
            "model": request.model, "profile": request.profile, "hardware": request.hardware,
            "engine": request.engine, "concurrency": request.concurrency,
        })
        if invalid:
            return invalid
        conditions, parameters = [], []
        for name in ("model", "profile", "hardware", "engine", "concurrency"):
            value = getattr(request, name)
            if value is not None:
                conditions.append(f"{name} = ?")
                parameters.append(value)
        where = " AND ".join(conditions) or "TRUE"
        metric = request.metric  # a validated Literal, safe to interpolate as an identifier
        source = "benchmarks_validated" if request.quality_mode == "validated" else "benchmark_quality"
        raw_total = self.repository.one(f"SELECT COUNT(*) AS n FROM benchmark_quality WHERE {where}", parameters)["n"]
        in_scope = self.repository.one(f"SELECT COUNT(*) AS n FROM {source} WHERE {where}", parameters)["n"]
        # Zero or missing values mean "not measured" in the source, never zero latency.
        measured = f"{where} AND {metric} IS NOT NULL AND {metric} > 0"
        overall = self.repository.one(
            f"""SELECT COUNT(*) AS count, MIN({metric}) AS min, MEDIAN({metric}) AS median,
                MAX({metric}) AS max, COUNT(DISTINCT model) AS models, COUNT(DISTINCT profile) AS profiles,
                COUNT(DISTINCT hardware) AS hardware, COUNT(DISTINCT engine) AS engines
            FROM {source} WHERE {measured}""", parameters)
        unit = "ms" if metric.endswith("_ms") else "requests/s" if metric == "request_throughput" else "tokens/s"
        statistic = metric.split("_")[0] if metric.endswith("_ms") else "per-run"
        metadata = {
            "raw_matching_records": raw_total, "matched_records": in_scope,
            "quality_excluded_records": raw_total - in_scope if request.quality_mode == "validated" else 0,
            "metric_unavailable_records": in_scope - overall["count"], "summarized_records": overall["count"],
            "quality_mode": request.quality_mode,
        }
        if not overall["count"]:
            status = "no_matching_records" if not raw_total else "insufficient_evidence"
            return _result(status, None, metadata={**metadata, "reason": (
                "no_measured_runs_match_filters" if not raw_total else "matching_runs_lack_valid_metric")})
        groups, group_count = [], 0
        if request.group_by:
            group = request.group_by  # validated Literal
            group_count = self.repository.one(
                f"SELECT COUNT(DISTINCT {group}) AS n FROM {source} WHERE {measured}", parameters)["n"]
            groups = self.repository.fetch(
                f"""SELECT {group} AS "group", COUNT(*) AS count, MIN({metric}) AS min,
                    MEDIAN({metric}) AS median, MAX({metric}) AS max
                FROM {source} WHERE {measured} GROUP BY {group}
                ORDER BY count DESC, "group" LIMIT ? OFFSET ?""",
                [*parameters, request.limit, request.offset])
        metadata.update({"group_count": group_count, "returned_groups": len(groups), "offset": request.offset})
        noun = {"p99": "99th-percentile", "p90": "90th-percentile", "median": "median", "mean": "mean"}.get(statistic)
        assumptions = [
            f"Statistics cover all {overall['count']} matching runs before group pagination.",
            (f"Each value is one run's {noun} {metric.split('_')[1].upper()} across that run's requests. "
             "Minimum, median and maximum are taken across runs; they are not request-level percentiles "
             "of the combined traffic, and the dataset records no P95.")
            if noun else "Each value is one run's measured throughput.",
        ]
        warnings = []
        if metadata["metric_unavailable_records"]:
            warnings.append(f"{metadata['metric_unavailable_records']} matching runs lack a valid {metric} value and are excluded.")
        if metadata["quality_excluded_records"]:
            warnings.append(f"{metadata['quality_excluded_records']} matching recorded runs were excluded by the general quality policy.")
        return _result("success", {
            "metric": metric, "unit": unit, "statistic": statistic, "group_by": request.group_by,
            "overall": dict(overall), "groups": [dict(row) for row in groups],
        }, metadata=metadata, assumptions=assumptions, warnings=warnings)

    def estimate_deployment_cost(self, request: CostRequest) -> dict[str, Any]:
        rows = self.repository.fetch(
            f"SELECT {RUN_COLUMNS} FROM benchmark_quality WHERE run_id = ?",
            [request.run_id],
        )
        if not rows:
            return _result(
                "no_matching_records", None,
                metadata={"reason": "unknown_run_id"},
            )
        run = rows[0]
        invalid = self._validate_categories({"hourly_prices_usd": list(request.hardware_prices_usd)})
        if invalid:
            return invalid
        run_price = request.run_hourly_usd if request.run_hourly_usd is not None else request.hourly_usd
        hardware_price = request.hardware_prices_usd.get(run["hardware"])
        price = run_price if run_price is not None else hardware_price
        price_scope = "run" if run_price is not None else "hardware" if hardware_price is not None else "snapshot"
        price_source = "user supplied" if price is not None else None
        price_source_url = None
        price_observed_on = None
        provider_configuration = None
        if price is None:
            stored = self.repository.fetch(
                """SELECT hourly_usd, source, source_url, checked_on, provider_configuration
                FROM gpu_pricing WHERE hardware = ?""",
                [run["hardware"]],
            )
            if not stored:
                return _result(
                    "missing_data", {"run_id": request.run_id, "hardware": run["hardware"]},
                    metadata={"reason": "price_unavailable"},
                    warnings=[*run_warnings(run), "No hourly price is available for this hardware configuration."],
                )
            price, price_source = stored[0]["hourly_usd"], stored[0]["source"]
            price_source_url = stored[0]["source_url"]
            price_observed_on = stored[0]["checked_on"].isoformat()
            provider_configuration = stored[0]["provider_configuration"]

        if run["request_throughput"] <= 0:
            return _result(
                "insufficient_evidence", {"run_id": request.run_id},
                metadata={"reason": "request_throughput_unavailable"},
                warnings=[*run_warnings(run), "Positive request throughput is required for per-unit cost."],
            )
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
            "price_scope": price_scope,
            "price_source_url": price_source_url,
            "price_observed_on": price_observed_on,
            "provider_configuration": provider_configuration,
            "operating_hours_per_month": request.operating_hours_per_month,
            "utilization": request.utilization,
        }
        warnings = run_warnings(run)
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
        invalid = self._validate_categories({
            "model": request.model, "profile": request.profile,
            "concurrency": request.concurrency,
            "allowed_hardware": request.allowed_hardware,
            "allowed_engines": request.allowed_engines,
            "hourly_prices_usd": list(request.hourly_prices_usd),
        })
        if invalid:
            return invalid

        def in_scope(run: dict[str, Any]) -> bool:
            if request.concurrency is not None and run["concurrency"] != request.concurrency:
                return False
            if request.allowed_hardware is not None and run["hardware"] not in request.allowed_hardware:
                return False
            if request.allowed_engines is not None and run["engine"] not in request.allowed_engines:
                return False
            if request.max_gpu_count is not None and _gpu_count(run["hardware"]) > request.max_gpu_count:
                return False
            return True

        def meets_performance(run: dict[str, Any]) -> bool:
            if request.min_request_throughput is not None and run["request_throughput"] < request.min_request_throughput:
                return False
            if request.max_p99_ttft_ms is not None and (run["p99_ttft_ms"] <= 0 or run["p99_ttft_ms"] > request.max_p99_ttft_ms):
                return False
            if request.max_p99_tpot_ms is not None and (run["p99_tpot_ms"] <= 0 or run["p99_tpot_ms"] > request.max_p99_tpot_ms):
                return False
            if request.max_p99_itl_ms is not None and (run["zero_itl_metric"] or run["p99_itl_ms"] > request.max_p99_itl_ms):
                return False
            if request.max_p99_e2el_ms is not None and (run["p99_e2el_ms"] <= 0 or run["p99_e2el_ms"] > request.max_p99_e2el_ms):
                return False
            return True

        parameters = [request.model, request.profile]
        raw_rows = [
            run for run in self.repository.fetch(
                f"SELECT {RUN_COLUMNS} FROM benchmark_quality WHERE model = ? AND profile = ?",
                parameters,
            ) if in_scope(run)
        ]
        candidates = [
            run for run in self.repository.fetch(
                f"SELECT {RUN_COLUMNS} FROM benchmarks_validated WHERE model = ? AND profile = ?",
                parameters,
            ) if in_scope(run)
        ]
        raw_count = len(raw_rows)
        quality_excluded = raw_count - len(candidates)
        metadata = {
            "raw_matching_records": raw_count,
            "quality_excluded_records": quality_excluded,
            "general_quality_eligible_records": len(candidates),
            "required_metric_available_records": len(candidates),
            "required_metric_excluded_records": 0,
            "performance_qualified_records": 0,
            "priced_qualifying_records": 0,
            "unpriced_qualifying_records": 0,
            "returned_records": 0,
        }
        if not raw_count:
            return _result(
                "no_matching_records", [],
                metadata={**metadata, "reason": "no_measured_combination"},
            )
        if not candidates:
            return _result(
                "insufficient_evidence", [],
                metadata={**metadata, "reason": "all_matching_runs_fail_quality_policy"},
                warnings=["All matching measured runs were excluded by the recommendation quality policy."],
            )

        metric_available = [
            run for run in candidates
            if request.max_p99_itl_ms is None or not run["zero_itl_metric"]
        ]
        metadata["required_metric_available_records"] = len(metric_available)
        metadata["required_metric_excluded_records"] = len(candidates) - len(metric_available)
        if not metric_available:
            return _result(
                "insufficient_evidence", [],
                metadata={**metadata, "reason": "required_metric_unavailable"},
                warnings=["All generally valid runs lack a required metric measurement."],
            )

        eligible = []
        for run in metric_available:
            if not meets_performance(run):
                continue
            run["gpu_count"] = _gpu_count(run["hardware"])
            eligible.append(run)
        metadata["performance_qualified_records"] = len(eligible)

        if not eligible:
            flagged_qualified = any(meets_performance(run) for run in raw_rows)
            return _result(
                "insufficient_evidence" if flagged_qualified else "infeasible", [],
                metadata={
                    **metadata,
                    "reason": (
                        "only_quality_excluded_runs_satisfy_constraints"
                        if flagged_qualified else "validated_runs_fail_performance_constraints"
                    ),
                },
                warnings=[
                    "Only quality-excluded runs satisfy the performance constraints."
                    if flagged_qualified else "No validated measured run satisfies all supplied constraints."
                ],
            )

        prices = {
            row["hardware"]: {"hourly_usd": row["hourly_usd"], "source": row["source"]}
            for row in self.repository.fetch("SELECT hardware, hourly_usd, source FROM gpu_pricing")
        }
        prices.update({
            hardware: {"hourly_usd": price, "source": "user supplied"}
            for hardware, price in request.hourly_prices_usd.items()
        })
        for hardware, details in prices.items():
            if details["hourly_usd"] <= 0:
                raise ValueError(f"Hourly price for {hardware} must be positive")
        for run in eligible:
            run_price = request.run_hourly_prices_usd.get(run["run_id"])
            details = prices.get(run["hardware"])
            run["hourly_usd"] = run_price if run_price is not None else details["hourly_usd"] if details else None
            run["price_source"] = "user supplied" if run_price is not None else details["source"] if details else None
            run["price_scope"] = "run" if run_price is not None else "hardware" if run["hardware"] in request.hourly_prices_usd else "snapshot" if details else None
        missing_price_hardware = sorted({run["hardware"] for run in eligible if run["hourly_usd"] is None})
        metadata["priced_qualifying_records"] = sum(run["hourly_usd"] is not None for run in eligible)
        metadata["unpriced_qualifying_records"] = len(eligible) - metadata["priced_qualifying_records"]
        warnings = []
        if quality_excluded:
            warnings.append(f"{quality_excluded} matching recorded runs were excluded by the general quality policy.")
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
                    metadata={
                        **metadata, "missing_price_hardware": missing_price_hardware,
                        "reason": "no_performance_qualified_run_has_price",
                    },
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
        warnings.extend(w for w in combined_warnings(selected) if w not in warnings)
        return _result(
            "partial_coverage" if request.objective == "min_hourly_cost" and missing_price_hardware else "success",
            [public_run(run) for run in selected],
            metadata={
                **metadata,
                "returned_records": len(selected),
                "missing_price_hardware": missing_price_hardware if request.objective == "min_hourly_cost" else [],
                "reason": "incomplete_price_coverage" if request.objective == "min_hourly_cost" and missing_price_hardware else None,
            },
            assumptions=[
                "Each candidate is a recorded run for the selected model and workload profile.",
                "Concurrent request levels may differ between candidates unless concurrency is specified.",
            ],
            warnings=warnings,
        )
