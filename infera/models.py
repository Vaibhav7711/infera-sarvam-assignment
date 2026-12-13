"""Validated inputs accepted by the analytical domain."""

from __future__ import annotations

from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field, PositiveFloat, model_validator


NUMERIC_FIELDS = {
    "concurrency", "min_request_throughput", "max_p99_ttft_ms",
    "max_p99_tpot_ms", "max_p99_itl_ms", "max_p99_e2el_ms",
    "max_gpu_count", "limit", "offset", "hourly_usd",
    "run_hourly_usd",
    "operating_hours_per_month", "utilization",
}


class StrictModel(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True, allow_inf_nan=False)

    @model_validator(mode="before")
    @classmethod
    def reject_boolean_numbers(cls, values):
        if isinstance(values, dict):
            for name in NUMERIC_FIELDS & values.keys():
                if isinstance(values[name], bool):
                    raise ValueError(f"{name} must be a number, not a boolean")
            for field_name in ("hourly_prices_usd", "run_hourly_prices_usd", "hardware_prices_usd"):
                prices = values.get(field_name)
                if isinstance(prices, dict) and any(isinstance(price, bool) for price in prices.values()):
                    raise ValueError(f"{field_name} values must be numbers, not booleans")
        return values


CatalogValue = Annotated[str, Field(min_length=1)]
QualityMode = Literal["validated", "exploratory", "all"]


class BenchmarkQuery(StrictModel):
    model: CatalogValue | None = Field(default=None, description="Exact catalog model identifier.")
    profile: CatalogValue | None = Field(default=None, description="Exact workload profile identifier.")
    hardware: CatalogValue | None = Field(default=None, description="Exact hardware configuration identifier.")
    engine: CatalogValue | None = Field(default=None, description="Exact serving engine identifier.")
    concurrency: int | None = Field(default=None, ge=1, description="Concurrent requests in the measured run.")
    min_request_throughput: float | None = Field(default=None, ge=0, description="Minimum requests per second.")
    max_p99_ttft_ms: float | None = Field(default=None, gt=0, description="Maximum P99 time to first token, milliseconds.")
    max_p99_tpot_ms: float | None = Field(default=None, gt=0, description="Maximum P99 time per output token, milliseconds.")
    max_p99_e2el_ms: float | None = Field(default=None, gt=0, description="Maximum P99 end-to-end latency, milliseconds.")
    quality_mode: QualityMode = Field(default="validated", description="Validated by default; exploratory allows flagged runs with a valid sort metric; all exposes raw runs with invalid sort values last.")
    sort_by: Literal["request_throughput", "p99_ttft_ms", "p99_e2el_ms"] = Field(default="request_throughput", description="Measured metric used for ordering.")
    descending: bool = Field(default=True, description="Sort highest first when true.")
    limit: int = Field(default=10, ge=1, le=50, description="Maximum returned runs, at most 50.")
    offset: int = Field(default=0, ge=0, description="Zero-based pagination offset.")


SummaryMetric = Literal[
    "request_throughput", "output_token_throughput",
    "p99_ttft_ms", "p90_ttft_ms", "median_ttft_ms", "mean_ttft_ms",
    "p99_tpot_ms", "p90_tpot_ms", "median_tpot_ms", "mean_tpot_ms",
    "p99_itl_ms", "p90_itl_ms", "median_itl_ms", "mean_itl_ms",
    "p99_e2el_ms", "p90_e2el_ms", "median_e2el_ms", "mean_e2el_ms",
]


class BenchmarkSummaryRequest(StrictModel):
    metric: SummaryMetric = Field(description=(
        "Run-level metric to summarize. Latency metrics are one statistic per run over that run's "
        "requests (P99, P90, median or mean); the dataset has no P95. Throughput is per run."))
    model: CatalogValue | None = Field(default=None, description="Exact catalog model identifier.")
    profile: CatalogValue | None = Field(default=None, description="Exact workload profile identifier.")
    hardware: CatalogValue | None = Field(default=None, description="Exact hardware configuration identifier.")
    engine: CatalogValue | None = Field(default=None, description="Exact serving engine identifier.")
    concurrency: int | None = Field(default=None, ge=1, description="Concurrent requests in the measured run.")
    group_by: Literal["profile", "hardware", "engine", "concurrency"] | None = Field(
        default=None, description="Optional grouping; statistics are computed per group across all its runs.")
    quality_mode: Literal["validated", "exploratory"] = Field(
        default="validated", description="Validated by default; exploratory includes quality-flagged runs.")
    limit: int = Field(default=20, ge=1, le=50, description="Maximum returned groups, at most 50.")
    offset: int = Field(default=0, ge=0, description="Zero-based group pagination offset.")


class RecommendationRequest(StrictModel):
    model: CatalogValue = Field(description="Exact catalog model identifier.")
    profile: CatalogValue = Field(description="Exact workload profile identifier.")
    concurrency: int | None = Field(default=None, ge=1, description="Optional exact measured concurrent request count.")
    objective: Literal["max_throughput", "min_hourly_cost"] = Field(default="max_throughput", description="Ranking objective; cost ranking uses priced candidates only.")
    min_request_throughput: float | None = Field(default=None, gt=0, description="Minimum requests per second.")
    max_p99_ttft_ms: float | None = Field(default=None, gt=0, description="Maximum P99 time to first token, milliseconds.")
    max_p99_tpot_ms: float | None = Field(default=None, gt=0, description="Maximum P99 time per output token, milliseconds.")
    max_p99_itl_ms: float | None = Field(default=None, gt=0, description="Maximum P99 inter-token latency, milliseconds.")
    max_p99_e2el_ms: float | None = Field(default=None, gt=0, description="Maximum P99 end-to-end latency, milliseconds.")
    max_gpu_count: int | None = Field(default=None, ge=1, le=8, description="Maximum GPUs in one measured hardware configuration.")
    allowed_hardware: list[CatalogValue] | None = Field(default=None, min_length=1, description="Optional nonempty list of exact hardware identifiers.")
    allowed_engines: list[CatalogValue] | None = Field(default=None, min_length=1, description="Optional nonempty list of exact serving engine identifiers.")
    hourly_prices_usd: dict[str, PositiveFloat] = Field(default_factory=dict, description="User-supplied USD per hour for each entire named hardware configuration; overrides the source snapshot.")
    run_hourly_prices_usd: dict[str, PositiveFloat] = Field(default_factory=dict, description="Explicit USD per hour for individual recorded runs; takes precedence over hardware rates.")
    limit: int = Field(default=3, ge=1, le=10, description="Maximum returned candidates, at most 10.")


class CostRequest(StrictModel):
    run_id: str = Field(min_length=1, description="Exact measured run ID.")
    hourly_usd: float | None = Field(default=None, gt=0, description="Legacy explicit run rate in USD per hour.")
    run_hourly_usd: float | None = Field(default=None, gt=0, description="Explicit USD per hour for this exact run; highest precedence.")
    hardware_prices_usd: dict[str, PositiveFloat] = Field(default_factory=dict, description="Explicit USD per hour rates keyed by measured hardware configuration.")
    operating_hours_per_month: float = Field(default=730, gt=0, le=744, description="Billable operating hours per month; default 730.")
    utilization: float = Field(default=1, gt=0, le=1, description="Fraction of measured throughput used during operating hours; default 1.")

    @model_validator(mode="after")
    def no_conflicting_run_prices(self):
        if self.hourly_usd is not None and self.run_hourly_usd is not None:
            raise ValueError("Specify only one run-specific hourly rate")
        return self
