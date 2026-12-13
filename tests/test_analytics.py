import pytest
from pydantic import ValidationError

from infera.models import BenchmarkQuery, CostRequest, RecommendationRequest


def test_catalog_and_bounded_lookup(analytics):
    catalog = analytics.get_catalog()
    assert catalog["metadata"]["total_runs"] == 2932
    assert "Llama-3.1-8B" in catalog["data"]["model"]
    scoped = analytics.get_catalog("Llama-3.1-8B")
    assert scoped["data"]["model"] == ["Llama-3.1-8B"]
    assert any(row["profile"] == "chat-medium" for row in scoped["data"]["profile_coverage"])

    result = analytics.query_benchmarks(
        BenchmarkQuery(
            model="Llama-3.1-8B", profile="chat-medium",
            hardware="H100x2", engine="vllm", concurrency=1,
        )
    )
    assert result["status"] == "success"
    assert result["metadata"]["matched_records"] == 1
    assert result["data"][0]["run_id"] == "f6c530ee5005"


def test_small_fixture_rule_changes_when_latency_limit_changes(four_run_analytics):
    common = dict(
        model="Llama-3.1-8B", profile="chat-medium", concurrency=1,
        max_gpu_count=2, limit=1,
    )
    five_seconds = four_run_analytics.recommend_deployment(
        RecommendationRequest(**common, max_p99_e2el_ms=5000)
    )
    three_seconds = four_run_analytics.recommend_deployment(
        RecommendationRequest(**common, max_p99_e2el_ms=3000)
    )
    assert five_seconds["data"][0]["run_id"] == "f9fab82f00c5"
    assert five_seconds["metadata"]["qualifying_records"] == 4
    assert three_seconds["data"][0]["run_id"] == "f6c530ee5005"
    assert three_seconds["metadata"]["qualifying_records"] == 1
    assert three_seconds["data"][0]["p99_e2el_ms"] <= 3000


def test_full_data_regression_with_explicit_partial_price_coverage(analytics):
    common = dict(
        model="Llama-3.1-8B", profile="chat-medium",
        objective="min_hourly_cost", min_request_throughput=5,
        hourly_prices_usd={"A100-40GB": 1.99, "H100": 4.89}, limit=1,
    )
    loose = analytics.recommend_deployment(
        RecommendationRequest(**common, max_p99_ttft_ms=200)
    )
    tight = analytics.recommend_deployment(
        RecommendationRequest(**common, max_p99_ttft_ms=150)
    )
    assert loose["status"] == tight["status"] == "partial_coverage"
    assert loose["data"][0]["run_id"] == "89d871970999"
    assert tight["data"][0]["run_id"] == "23f0b13a6567"
    assert loose["metadata"]["missing_price_hardware"]


def test_cost_requires_a_price_and_uses_explicit_utilization(analytics):
    missing = analytics.estimate_deployment_cost(CostRequest(run_id="89d871970999"))
    assert missing["status"] == "missing_data"

    result = analytics.estimate_deployment_cost(
        CostRequest(run_id="89d871970999", hourly_usd=2, operating_hours_per_month=100, utilization=0.5)
    )
    assert result["status"] == "success"
    assert result["data"]["monthly_usd"] == 200
    assert result["data"]["usd_per_1000_requests"] == pytest.approx(
        2 * 1000 / (5.651781905360581 * 1800)
    )
    assert result["data"]["price_source"] == "user supplied"


def test_infeasible_missing_and_invalid_inputs(analytics):
    infeasible = analytics.recommend_deployment(
        RecommendationRequest(model="Llama-3.1-8B", profile="chat-medium", min_request_throughput=1000)
    )
    assert infeasible["status"] == "infeasible"
    assert infeasible["data"] == []

    unknown = analytics.query_benchmarks(BenchmarkQuery(model="unlisted model"))
    assert unknown["status"] == "no_matching_records"
    with pytest.raises(ValidationError):
        BenchmarkQuery(limit=1000)
    with pytest.raises(ValidationError):
        RecommendationRequest(model="Llama-3.1-8B", profile="chat-medium", hourly_prices_usd={"H100": -1})
