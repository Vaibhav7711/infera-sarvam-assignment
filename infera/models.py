"""Validated inputs accepted by the analytical domain."""

from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, PositiveFloat


class StrictModel(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)


class BenchmarkQuery(StrictModel):
    model: str | None = None
    profile: str | None = None
    hardware: str | None = None
    engine: str | None = None
    concurrency: int | None = Field(default=None, ge=1)
    min_request_throughput: float | None = Field(default=None, ge=0)
    max_p99_ttft_ms: float | None = Field(default=None, gt=0)
    max_p99_tpot_ms: float | None = Field(default=None, gt=0)
    max_p99_e2el_ms: float | None = Field(default=None, gt=0)
    include_flagged: bool = True
    sort_by: Literal["request_throughput", "p99_ttft_ms", "p99_e2el_ms"] = "request_throughput"
    descending: bool = True
    limit: int = Field(default=10, ge=1, le=50)
    offset: int = Field(default=0, ge=0)


class RecommendationRequest(StrictModel):
    model: str = Field(min_length=1)
    profile: str = Field(min_length=1)
    concurrency: int | None = Field(default=None, ge=1)
    objective: Literal["max_throughput", "min_hourly_cost"] = "max_throughput"
    min_request_throughput: float | None = Field(default=None, gt=0)
    max_p99_ttft_ms: float | None = Field(default=None, gt=0)
    max_p99_tpot_ms: float | None = Field(default=None, gt=0)
    max_p99_itl_ms: float | None = Field(default=None, gt=0)
    max_p99_e2el_ms: float | None = Field(default=None, gt=0)
    max_gpu_count: int | None = Field(default=None, ge=1, le=8)
    allowed_hardware: list[str] | None = None
    allowed_engines: list[str] | None = None
    hourly_prices_usd: dict[str, PositiveFloat] = Field(default_factory=dict)
    limit: int = Field(default=3, ge=1, le=10)


class CostRequest(StrictModel):
    run_id: str = Field(min_length=1)
    hourly_usd: float | None = Field(default=None, gt=0)
    operating_hours_per_month: float = Field(default=730, gt=0, le=744)
    utilization: float = Field(default=1, gt=0, le=1)
