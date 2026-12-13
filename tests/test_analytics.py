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
    assert five_seconds["metadata"]["performance_qualified_records"] == 4
    assert three_seconds["data"][0]["run_id"] == "f6c530ee5005"
    assert three_seconds["metadata"]["performance_qualified_records"] == 1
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
    missing = analytics.estimate_deployment_cost(CostRequest(run_id="f6c530ee5005"))
    assert missing["status"] == "missing_data"

    sourced = analytics.estimate_deployment_cost(CostRequest(run_id="89d871970999"))
    assert sourced["data"]["hourly_usd"] == 1.99
    assert sourced["data"]["price_source"] == "Lambda Cloud"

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
    assert unknown["status"] == "invalid_input"
    with pytest.raises(ValidationError):
        BenchmarkQuery(limit=1000)
    with pytest.raises(ValidationError):
        RecommendationRequest(model="Llama-3.1-8B", profile="chat-medium", hourly_prices_usd={"H100": -1})


def test_quality_modes_keep_invalid_latency_out_of_ordinary_rankings(analytics):
    request = dict(sort_by="p99_ttft_ms", descending=False, limit=3)
    validated = analytics.query_benchmarks(BenchmarkQuery(**request))
    exploratory = analytics.query_benchmarks(BenchmarkQuery(**request, quality_mode="exploratory"))
    raw = analytics.query_benchmarks(BenchmarkQuery(**request, quality_mode="all"))
    assert all(run["p99_ttft_ms"] > 0 for run in validated["data"])
    assert all(run["p99_ttft_ms"] > 0 for run in exploratory["data"])
    assert all(run["p99_ttft_ms"] > 0 for run in raw["data"])
    zero_runs = analytics.query_benchmarks(
        BenchmarkQuery(quality_mode="all", sort_by="p99_ttft_ms", descending=False, limit=50, offset=2896)
    )
    assert any(run["p99_ttft_ms"] == 0 for run in zero_runs["data"])


def test_insufficient_evidence_and_catalog_coverage(analytics):
    catalog = analytics.get_catalog("Llama-3.1-8B")
    coverage = next(
        row for row in catalog["data"]["profile_coverage"]
        if row["profile"] == "osworld-multiturn-short"
    )
    assert coverage == {
        "profile": "osworld-multiturn-short", "raw_runs": 32, "validated_runs": 0
    }
    request = RecommendationRequest(
        model="Llama-3.1-8B", profile="osworld-multiturn-short"
    )
    result = analytics.recommend_deployment(request)
    assert result["status"] == "insufficient_evidence"
    assert result["metadata"]["raw_matching_records"] == 32
    assert result["metadata"]["quality_excluded_records"] == 32
    ordinary_query = analytics.query_benchmarks(
        BenchmarkQuery(model="Llama-3.1-8B", profile="osworld-multiturn-short")
    )
    assert ordinary_query["status"] == "insufficient_evidence"


def test_invalid_category_and_unsupported_combination(analytics):
    invalid = analytics.recommend_deployment(
        RecommendationRequest(
            model="Llama-3.1-8B", profile="chat-medium",
            allowed_hardware=["H1000"],
        )
    )
    assert invalid["status"] == "invalid_input"
    assert "H100" in invalid["data"]["invalid_fields"]["allowed_hardware"]["valid_values"]
    unsupported = analytics.recommend_deployment(
        RecommendationRequest(
            model="Llama-3.1-8B", profile="chat-medium",
            allowed_hardware=["H100"], allowed_engines=["sglang"], concurrency=5,
        )
    )
    assert unsupported["status"] == "no_matching_records"
    assert BenchmarkQuery(min_request_throughput="5").min_request_throughput == 5
    with pytest.raises(ValidationError):
        BenchmarkQuery(concurrency=True)
    with pytest.raises(ValidationError):
        BenchmarkQuery(min_request_throughput=float("nan"))
    with pytest.raises(ValidationError):
        RecommendationRequest(model="Llama-3.1-8B", profile="chat-medium", allowed_hardware=[])


def test_cost_ranking_reports_complete_count_breakdown(analytics):
    result = analytics.recommend_deployment(
        RecommendationRequest(
            model="Llama-3.1-8B", profile="chat-medium",
            min_request_throughput=5, max_p99_ttft_ms=200,
            objective="min_hourly_cost", limit=1,
        )
    )
    assert result["status"] == "partial_coverage"
    assert result["data"][0]["run_id"] == "89d871970999"
    assert result["metadata"]["raw_matching_records"] == 84
    assert result["metadata"]["quality_excluded_records"] == 4
    assert result["metadata"]["performance_qualified_records"] == 17
    assert result["metadata"]["priced_qualifying_records"] == 5
    assert result["metadata"]["unpriced_qualifying_records"] == 12
    assert result["metadata"]["returned_records"] == 1


def test_zero_itl_is_metric_specific(analytics):
    run = analytics.query_benchmarks(
        BenchmarkQuery(
            model="gpt-oss-20b", profile="coding-singleturn",
            hardware="H100", engine="vllm", concurrency=1,
        )
    )
    assert run["status"] == "success"
    assert run["data"][0]["run_id"] == "bfa85d41cc6c"
    assert run["data"][0]["zero_itl_metric"] is True
    assert run["data"][0]["p99_itl_ms"] is None
    assert any("ITL" in warning for warning in run["warnings"])

    common = dict(
        model="gpt-oss-20b", profile="coding-singleturn", concurrency=1,
        allowed_hardware=["H100"], allowed_engines=["vllm"],
    )
    throughput = analytics.recommend_deployment(RecommendationRequest(**common))
    itl = analytics.recommend_deployment(
        RecommendationRequest(**common, max_p99_itl_ms=1000)
    )
    assert throughput["status"] == "success"
    assert itl["status"] == "insufficient_evidence"
    assert itl["metadata"]["reason"] == "required_metric_unavailable"


def test_h100x2_missing_itl_and_memory_warning(analytics):
    base = dict(model="gpt-oss-20b", profile="coding-singleturn",
                allowed_hardware=["H100x2"], allowed_engines=["vllm"])
    ranked = analytics.recommend_deployment(RecommendationRequest(**base))
    assert ranked["status"] == "success"
    assert ranked["metadata"]["general_quality_eligible_records"] == 5
    assert all(row["p99_itl_ms"] is None for row in ranked["data"])
    assert any("ITL" in warning for warning in ranked["warnings"])
    constrained = analytics.recommend_deployment(
        RecommendationRequest(**base, max_p99_itl_ms=10000))
    assert constrained["status"] == "insufficient_evidence"
    assert constrained["metadata"]["required_metric_excluded_records"] == 5
    assert constrained["metadata"]["required_metric_available_records"] == 0

    cost = analytics.estimate_deployment_cost(
        CostRequest(run_id="81de98fb753b", hourly_usd=4.89))
    assert cost["status"] == "success"
    assert any("memory" in warning.lower() for warning in cost["warnings"])


def test_cost_rate_precedence_uses_measured_hardware_without_chat_state(analytics):
    run_id = "23f0b13a6567"  # H100
    snapshot = analytics.estimate_deployment_cost(CostRequest(run_id=run_id))
    hardware_request = CostRequest(run_id=run_id, hardware_prices_usd={"H100": 6})
    hardware_first = analytics.estimate_deployment_cost(hardware_request)
    hardware_again = analytics.estimate_deployment_cost(hardware_request)
    run = analytics.estimate_deployment_cost(CostRequest(
        run_id=run_id, hardware_prices_usd={"H100": 6}, run_hourly_usd=7))
    assert snapshot["data"]["hourly_usd"] == 4.89
    assert snapshot["data"]["price_scope"] == "snapshot"
    assert hardware_first == hardware_again
    assert hardware_first["data"]["hourly_usd"] == 6
    assert hardware_first["data"]["price_scope"] == "hardware"
    assert run["data"]["hourly_usd"] == 7
    assert run["data"]["price_scope"] == "run"


def test_recommendation_run_price_precedes_hardware_price(analytics):
    result = analytics.recommend_deployment(RecommendationRequest(
        model="Llama-3.1-8B", profile="chat-medium", objective="min_hourly_cost",
        max_gpu_count=1, min_request_throughput=5, max_p99_ttft_ms=150,
        hourly_prices_usd={"H100": 6},
        run_hourly_prices_usd={"23f0b13a6567": 2}, limit=1,
    ))
    assert result["status"] == "success"
    assert result["data"][0]["run_id"] == "23f0b13a6567"
    assert result["data"][0]["hourly_usd"] == 2
    assert result["data"][0]["price_scope"] == "run"
