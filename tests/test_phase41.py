"""Phase 4.1: summarize_benchmarks, grounding without evidence, preserved explanations."""

import asyncio

import httpx
import pytest

from infera import chat_api
from infera.agent import AgentSession
from infera.chat_api import create_app
from infera.evidence import safe_explanation
from infera.models import BenchmarkSummaryRequest
from infera.provider import ModelReply
from test_agent import ScriptedProvider, call, run
from test_mcp_protocol import mcp_url
from test_phase4 import ApiProvider, client_for

H100_P99_TTFT = {"metric": "p99_ttft_ms", "model": "Llama-3.1-8B", "hardware": "H100"}


def test_summary_covers_all_matching_runs_with_known_statistics(analytics):
    result = analytics.summarize_benchmarks(BenchmarkSummaryRequest(**H100_P99_TTFT, group_by="profile", limit=3))
    overall = result["data"]["overall"]
    assert result["status"] == "success"
    assert (overall["count"], overall["profiles"]) == (101, 10)
    assert round(overall["min"], 2) == 28.22
    assert round(overall["median"], 2) == 180.31
    assert round(overall["max"], 2) == 22616.30
    # Group pagination never changes the overall statistics.
    assert result["metadata"]["group_count"] == 10 and result["metadata"]["returned_groups"] == 3
    everything = analytics.summarize_benchmarks(BenchmarkSummaryRequest(**H100_P99_TTFT, group_by="profile", limit=50))
    assert sum(group["count"] for group in everything["data"]["groups"]) == 101
    assert everything["data"]["overall"] == overall
    assert any("not request-level percentiles" in text for text in result["assumptions"])
    assert result["metadata"]["quality_excluded_records"] == 63


def test_summary_excludes_unmeasured_values_and_rejects_unknown_input(analytics):
    itl = analytics.summarize_benchmarks(BenchmarkSummaryRequest(metric="p99_itl_ms", model="Llama-3.1-8B"))
    assert itl["data"]["overall"]["min"] > 0
    assert itl["metadata"]["summarized_records"] + itl["metadata"]["metric_unavailable_records"] == \
        itl["metadata"]["matched_records"]
    assert analytics.summarize_benchmarks(
        BenchmarkSummaryRequest(metric="p99_ttft_ms", model="Llama-4-Scout"))["status"] == "invalid_input"
    with pytest.raises(ValueError):
        BenchmarkSummaryRequest(metric="p95_ttft_ms")
    with pytest.raises(ValueError):
        BenchmarkSummaryRequest(metric="p99_ttft_ms", group_by="model_family")


def test_p95_question_then_ok_produces_the_p99_summary(mcp_url):
    session = AgentSession()
    first = run(ScriptedProvider([ModelReply(content=(
        "The dataset does not record P95 TTFT. It records run-level P99, P90, median and mean TTFT. "
        "Would you like a P99 TTFT summary for Llama-3.1-8B on H100?"))]),
        mcp_url, question="What is the P95 TTFT for Llama-3.1-8B on H100?", session=session)
    assert first.status == "success" and first.evidence == []
    assert "does not record P95" in first.explanation

    provider = ScriptedProvider([
        ModelReply(tool_calls=[call("summarize_benchmarks", {**H100_P99_TTFT, "group_by": "profile"})]),
        ModelReply(content=("P95 is not recorded, so this summarizes run-level P99 TTFT instead. "
                            "Latency varies widely across the 10 workload profiles.")),
    ])
    second = run(provider, mcp_url, question="ok", session=session)
    assert second.status == "success"
    # The model saw the previous exchange, so "ok" is answerable.
    assert any("P95" in (message.get("content") or "") for message in provider.requests[0][0])
    summary = second.evidence[0]["summary"]["overall"]
    assert (summary["count"], summary["profiles"]) == (101, 10)
    assert round(summary["median"], 2) == 180.31
    assert second.explanation == ("P95 is not recorded, so this summarizes run-level P99 TTFT instead. "
                                  "Latency varies widely across the 10 workload profiles.")
    assert "across 101 measured runs" in second.answer and "median 180.31 ms" in second.answer


def test_unsupported_cost_without_evidence_is_never_shown(mcp_url):
    invented = ModelReply(content="The monthly cost is $9,999.")
    provider = ScriptedProvider([invented, invented])
    result = run(provider, mcp_url, question="What does an H100 cost per month?")
    assert result.status == "grounding_fallback"
    assert "9,999" not in result.answer and result.explanation is None
    assert "Unsupported month price claim" in provider.requests[1][0][-1]["content"]


def test_numbers_without_evidence_need_support_but_clarifications_pass(mcp_url):
    clarification = run(ScriptedProvider([ModelReply(
        content="Which hardware do you mean for the 5 requests/s target: H100 or A100-40GB?")]),
        mcp_url, question="Find a deployment that handles 5 requests/s")
    assert clarification.status == "success"
    invented = ModelReply(content="Llama-3.1-8B typically reaches 42 requests per second on H100.")
    result = run(ScriptedProvider([invented, invented]), mcp_url, question="How fast is Llama-3.1-8B?")
    assert result.status == "grounding_fallback" and "42" not in result.answer
    bare = ModelReply(content="The dataset contains 9000 runs.")
    assert run(ScriptedProvider([bare, bare]), mcp_url, question="How big is the dataset?").status == \
        "grounding_fallback"


def test_explanations_keep_supported_counts_and_limitations():
    text = ("The catalog has 17 workload profiles and 9 models.\n"
            "There are 42 profiles in total.\n"
            "P95 is not recorded; P99 is available for every run.")
    assert safe_explanation("authoritative", text, {17.0, 9.0}) == (
        "The catalog has 17 workload profiles and 9 models.\n"
        "P95 is not recorded; P99 is available for every run.")
    assert safe_explanation("authoritative", "Median P99 TTFT is 180 ms.", {180.0}) is None


def test_grounding_fallback_reports_diagnostics_not_model_text(mcp_url, monkeypatch):
    invented = ModelReply(content="The monthly cost is $9,999.")
    monkeypatch.setattr(chat_api, "make_provider", lambda *args: ApiProvider([invented, invented]))

    async def check():
        async with client_for(create_app(provider_mode="scripted", mcp_url=mcp_url)) as client:
            body = (await client.post("/api/chat", json={"question": "H100 monthly cost?"})).json()
        assert body["status"] == "grounding_fallback"
        checks = [item for item in body["diagnostics"] if item["kind"] == "grounding_check"]
        assert checks and all("Unsupported month price claim" in item["detail"] for item in checks)
        assert "9,999" not in str(body)
    asyncio.run(check())
