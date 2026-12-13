"""Failure scenarios from independent Phase 3 review, using the real MCP server."""

import asyncio
import json

import pytest

from infera.agent import Agent, AgentSession, AgentResult
from infera.grounding import unsupported_claims
from infera.live_smoke import evaluate_live_result
from infera.observation import compact_observation
from infera.sarvam_provider import ModelReply
from test_agent import ScriptedProvider, call, run
from test_mcp_protocol import mcp_url


def test_fabricated_price_without_tool_is_rejected(mcp_url):
    result = run(ScriptedProvider([ModelReply(content="It costs $9999/month.")]), mcp_url,
                 max_corrections=0)
    assert result.status == "grounding_fallback"
    assert "$9999" not in result.answer


def test_catalog_does_not_support_latency_claim(mcp_url):
    provider = ScriptedProvider([
        ModelReply(tool_calls=[call("get_catalog", {})]),
        ModelReply(content="P99 latency is 999 ms."),
        ModelReply(content="The catalog does not establish a latency figure."),
    ])
    result = run(provider, mcp_url)
    assert result.status == "success"
    assert "999" not in result.answer
    assert any(event["category"] == "grounding_check" for event in result.events)


def test_infeasible_cannot_support_positive_performance(mcp_url):
    provider = ScriptedProvider([
        ModelReply(tool_calls=[call("recommend_deployment", {
            "operation": "new",
            "model": "Llama-3.1-8B", "profile": "chat-medium",
            "min_request_throughput": 1000})]),
        ModelReply(content="The winner is H100 at 1001 rps."),
    ])
    result = run(provider, mcp_url, max_corrections=0)
    assert result.tool_results[0]["result"]["status"] == "infeasible"
    assert result.status == "grounding_fallback"
    assert "1001" not in result.answer


def test_user_constraint_clarification_is_accepted(mcp_url):
    answer = "Does your 150 ms constraint mean TTFT or total latency?"
    result = run(ScriptedProvider([ModelReply(content=answer)]), mcp_url,
                 question="I need latency below 150 ms")
    assert result.status == "success"
    assert result.answer == answer
    assert unsupported_claims("No measured run meets the requested 1000 rps minimum.",
                              "Minimum 1000 rps", []) == []
    assert unsupported_claims("Your $9999/month budget is a user constraint.",
                              "My budget is $9999/month", []) == []
    assert unsupported_claims("It costs $9999/month.",
                              "My budget is $9999/month", [])


def test_measured_rounded_claim_and_unknown_run_id(mcp_url):
    provider = ScriptedProvider([
        ModelReply(tool_calls=[call("recommend_deployment", {
            "operation": "new",
            "model": "Llama-3.1-8B", "profile": "chat-medium", "objective": "min_hourly_cost",
            "max_gpu_count": 1, "min_request_throughput": 5, "max_p99_ttft_ms": 200,
            "limit": 1})]),
        ModelReply(content="I recommend run 89d871970999 at about 5.65 rps."),
    ])
    result = run(provider, mcp_url)
    assert result.status == "success"
    assert result.tool_results[0]["result"]["data"][0]["run_id"] == "89d871970999"
    assert unsupported_claims("Run abcdef123456 is fastest.", "Find a run", result.tool_results)
    e2el = result.tool_results[0]["result"]["data"][0]["p99_e2el_ms"]
    assert unsupported_claims(f"P99 TTFT is {e2el} ms.", "Find a run", result.tool_results)


@pytest.mark.parametrize("tool,args", [
    ("recommend_deployment", {"operation": "new", "model": "Llama-3.1-8B", "profile": "chat-medium",
                              "hourly_prices_usd": {"H100": 0.01}}),
    ("estimate_deployment_cost", {"run_id": "f6c530ee5005", "hourly_usd": 0.01}),
])
def test_model_cannot_supply_price_override(mcp_url, tool, args):
    provider = ScriptedProvider([
        ModelReply(tool_calls=[call(tool, args)]),
        ModelReply(content="I need an explicit user price override."),
    ])
    result = run(provider, mcp_url)
    assert result.status == "success"
    assert result.tool_results == []
    assert any(event.get("error_category") == "invalid_arguments" for event in result.events)
    supplied = next(item for item in provider.requests[0][1] if item["function"]["name"] == tool)
    assert "hourly_usd" not in supplied["function"]["parameters"]["properties"]
    assert "hourly_prices_usd" not in supplied["function"]["parameters"]["properties"]


def test_application_owned_prices_are_injected(mcp_url):
    session = AgentSession()
    session.set_hardware_price("H100", 6.0)
    session.set_run_price("f6c530ee5005", 7.0)
    provider = ScriptedProvider([
        ModelReply(tool_calls=[call("recommend_deployment", {
            "operation": "new",
            "model": "Llama-3.1-8B", "profile": "chat-medium", "objective": "min_hourly_cost",
            "allowed_hardware": ["H100"], "limit": 1})]),
        ModelReply(tool_calls=[call("estimate_deployment_cost", {"run_id": "f6c530ee5005"}, "cost")]),
        ModelReply(content="The supplied rates were applied."),
    ])
    result = run(provider, mcp_url, session=session)
    assert result.status == "success"
    assert result.tool_results[0]["arguments"]["request"]["hourly_prices_usd"] == {"H100": 6.0}
    assert result.tool_results[1]["arguments"]["request"]["run_hourly_usd"] == 7.0
    assert result.tool_results[1]["result"]["data"]["price_source"] == "user supplied"


def test_hourly_budget_question_is_not_a_supplier_override(mcp_url):
    provider = ScriptedProvider([ModelReply(content="Is the $6/hour figure a customer budget?")])
    result = run(provider, mcp_url, question="My budget is $6/hour; what can I run?")
    assert result.status == "success"
    assert provider.requests


def test_structured_follow_up_preserves_and_removes_constraints(mcp_url):
    session = AgentSession()
    first = ScriptedProvider([
        ModelReply(tool_calls=[call("recommend_deployment", {
            "operation": "new", "model": "Llama-3.1-8B", "profile": "chat-medium",
            "objective": "min_hourly_cost", "max_gpu_count": 1,
            "min_request_throughput": 5, "max_p99_ttft_ms": 200, "limit": 1})]),
        ModelReply(content="Run 89d871970999 has about 5.65 rps."),
    ])
    question = ("Find the cheapest single GPU for Llama-3.1-8B, chat-medium, "
                "minimum 5 requests/sec, P99 TTFT at most 200 ms.")
    initial = run(first, mcp_url, question=question, session=session)
    assert initial.status == "success", initial.events
    assert initial.tool_results[0]["result"]["data"][0]["run_id"] == "89d871970999"
    follow = ScriptedProvider([
        ModelReply(tool_calls=[call("recommend_deployment", {
            "operation": "revise", "max_p99_ttft_ms": 150})]),
        ModelReply(content="Run 23f0b13a6567 measures about 10.45 rps."),
    ])
    changed = run(follow, mcp_url, question="Change only the TTFT limit to 150 ms.", session=session)
    assert changed.status == "success", (changed.events, changed.tool_results)
    args = changed.tool_results[0]["arguments"]["request"]
    assert args["min_request_throughput"] == 5
    assert args["max_p99_ttft_ms"] == 150
    assert args["max_gpu_count"] == 1
    assert args["objective"] == "min_hourly_cost"
    assert changed.tool_results[0]["result"]["data"][0]["run_id"] == "23f0b13a6567"
    remove = ScriptedProvider([
        ModelReply(tool_calls=[call("recommend_deployment", {
            "operation": "revise", "remove": ["min_request_throughput"]})]),
        ModelReply(content="Run 24642b357a8b is now eligible at about 4.64 rps."),
    ])
    removed = run(remove, mcp_url, question="Remove the minimum throughput constraint.", session=session)
    assert removed.status == "success"
    assert "min_request_throughput" not in removed.tool_results[0]["arguments"]["request"]
    assert removed.tool_results[0]["result"]["data"][0]["run_id"] == "24642b357a8b"
    new = ScriptedProvider([
        ModelReply(tool_calls=[call("recommend_deployment", {
            "operation": "new", "model": "Llama-3.1-8B", "profile": "chat-medium", "limit": 1})]),
        ModelReply(content="New search complete."),
    ])
    fresh = run(new, mcp_url, question="Run an independent analysis without prior limits.", session=session)
    assert fresh.status == "success"
    assert "max_p99_ttft_ms" not in fresh.tool_results[0]["arguments"]["request"]


def test_different_model_does_not_inherit_prior_constraints(mcp_url):
    session = AgentSession(active_constraints={"model": "Llama-3.1-8B", "profile": "chat-medium",
                                           "min_request_throughput": 5, "max_p99_ttft_ms": 150})
    provider = ScriptedProvider([
        ModelReply(tool_calls=[call("recommend_deployment", {
            "operation": "new", "model": "gpt-oss-20b", "profile": "coding-singleturn", "limit": 1})]),
        ModelReply(content="The new model has a measured candidate."),
    ])
    result = run(provider, mcp_url, question="For gpt-oss-20b coding-singleturn, recommend a run.", session=session)
    assert result.status == "success"
    args = result.tool_results[0]["arguments"]["request"]
    assert "min_request_throughput" not in args
    assert "max_p99_ttft_ms" not in args


def test_sessions_keep_state_and_prices_isolated():
    first, second = AgentSession(), AgentSession()
    first.set_hardware_price("H100", 7.0)
    first.active_constraints = {"model": "Llama-3.1-8B", "profile": "chat-medium",
                            "min_request_throughput": 5}
    assert second.hardware_prices == {}
    assert second.active_constraints is None
    first.reset()
    assert first.hardware_prices == {}
    assert first.active_constraints is None


def test_transient_tool_failure_allows_one_identical_retry(mcp_url, monkeypatch):
    from infera.mcp_gateway import MCPGateway
    original = MCPGateway.call
    attempts = 0

    async def flaky(self, name, arguments, trusted_overrides=None, active_constraints=None):
        nonlocal attempts
        attempts += 1
        if attempts == 1:
            raise TimeoutError("temporary MCP timeout")
        return await original(self, name, arguments, trusted_overrides, active_constraints)

    monkeypatch.setattr(MCPGateway, "call", flaky)
    provider = ScriptedProvider([
        ModelReply(tool_calls=[call("get_catalog", {}, "first")]),
        ModelReply(tool_calls=[call("get_catalog", {}, "retry")]),
        ModelReply(content="The catalog is available."),
    ])
    result = run(provider, mcp_url)
    assert result.status == "success"
    assert attempts == 2
    assert any(event.get("error_category") == "mcp_execution" for event in result.events)
    assert result.tool_results[0]["tool_call_id"] == "retry"


@pytest.mark.parametrize("reason,status", [
    ("length", "truncated_generation"),
    ("content_filter", "unexpected_termination"),
])
def test_provider_termination_is_not_success(mcp_url, reason, status):
    provider = ScriptedProvider([ModelReply(content="The winner is", finish_reason=reason)])
    assert run(provider, mcp_url).status == status
    empty = ModelReply(content="", finish_reason="stop")
    assert run(ScriptedProvider([empty, empty]), mcp_url).status == "empty_completion"
    partial_call = ModelReply(tool_calls=[call("get_catalog", {})], finish_reason="length")
    result = run(ScriptedProvider([partial_call]), mcp_url)
    assert result.status == "truncated_generation"
    assert result.tool_results == []


def test_safe_compaction_retains_valid_json_and_full_result():
    result = {"status": "success", "data": [
        {"run_id": f"{i:012x}", "model": "Llama-3.1-8B", "profile": "chat-medium",
         "request_throughput": 5.65, "huge": "x" * 10000} for i in range(30)],
        "warnings": ["Quality warning"],
        "metadata": {"returned_records": 30, "quality_excluded_records": 2, "reason": None}}
    compact = json.loads(compact_observation(result))
    assert compact["status"] == "success"
    assert compact["metadata"]["returned_records"] == 30
    assert compact["metadata"]["quality_excluded_records"] == 2
    assert compact["data"][0]["run_id"] == "000000000000"
    assert compact["model_context_truncated"] is True
    assert len(result["data"]) == 30


def test_live_smoke_rejects_catalog_only_and_wrong_answer():
    catalog = AgentResult("success", "Done with catalog and benchmarks.", "id",
                          tool_results=[{"tool_name": "get_catalog", "arguments": {},
                                         "result": {"status": "success", "data": {}}}])
    assert evaluate_live_result(catalog)
    relevant = {"tool_name": "recommend_deployment",
                "arguments": {"request": {"model": "Llama-3.1-8B", "profile": "chat-medium"}},
                "result": {"status": "success", "data": [{"run_id": "f6c530ee5005",
                    "model": "Llama-3.1-8B", "profile": "chat-medium", "p99_e2el_ms": 2500}]}}
    missing_id = AgentResult("success", "The benchmark satisfies the requested limit.", "id",
                             tool_results=[relevant])
    assert evaluate_live_result(missing_id)
    no_caveat = AgentResult("success", "Run f6c530ee5005 satisfies the requested limit.", "id",
                            tool_results=[relevant])
    assert evaluate_live_result(no_caveat)
    wrong_model = {**relevant, "arguments": {"request": {"model": "gpt-oss-20b", "profile": "chat-medium"}}}
    assert evaluate_live_result(AgentResult("success", "Measured run f6c530ee5005 is a benchmark result, not a production guarantee.",
                                            "id", tool_results=[wrong_model]))
    valid = AgentResult("success", "Measured run f6c530ee5005 satisfies the latency limit; benchmark throughput is not a production guarantee.",
                        "id", tool_results=[relevant])
    assert evaluate_live_result(valid) == []
