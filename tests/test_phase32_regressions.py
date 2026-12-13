"""Independent review regressions before the HTTP service is added."""

import asyncio
import json

from infera.agent import AgentSession
from infera.evidence import evidence_from_observations, render_authoritative
from infera.mcp_gateway import MCPGateway
from infera.scripted_provider import ScriptedProvider as DevelopmentProvider
from infera.provider import ModelReply
from test_agent import ScriptedProvider, call, run
from test_mcp_protocol import mcp_url


def test_invalid_input_dictionary_does_not_render_as_a_benchmark_row():
    observations = [{"tool_call_id": "bad", "tool_name": "recommend_deployment",
                     "arguments": {"request": {"model": "unknown", "profile": "chat-medium"}},
                     "result": {"status": "invalid_input", "data": {"invalid_fields": {"model": "unknown"}},
                                "metadata": {"reason": "unknown_categorical_value"}, "warnings": []}}]
    evidence = evidence_from_observations(observations)
    assert evidence[0]["rows"] == []
    assert "invalid input" in render_authoritative(evidence)


def test_invalid_input_then_successful_retry_renders_safely(mcp_url):
    provider = ScriptedProvider([
        ModelReply(tool_calls=[call("recommend_deployment", {
            "operation": "new", "model": "bad-model", "profile": "chat-medium"}, "bad")]),
        ModelReply(tool_calls=[call("recommend_deployment", {
            "operation": "new", "model": "Llama-3.1-8B", "profile": "chat-medium", "limit": 1}, "good")]),
        ModelReply(content="The valid result is based on measured data."),
    ])
    result = run(provider, mcp_url)
    assert result.status == "success"
    assert [item["status"] for item in result.evidence] == ["invalid_input", "success"]
    assert result.evidence[0]["rows"] == []
    assert result.evidence[1]["rows"][0]["run_id"] in result.answer


def test_lowest_ttft_query_renders_the_actual_latency(mcp_url):
    provider = ScriptedProvider([
        ModelReply(tool_calls=[call("query_benchmarks", {
            "sort_by": "p99_ttft_ms", "descending": False, "limit": 1})]),
        ModelReply(content="This row is a measured benchmark result."),
    ])
    result = run(provider, mcp_url, question="Which validated run has the lowest P99 TTFT?")
    assert result.status == "success"
    row = result.evidence[0]["rows"][0]
    assert f"P99 TTFT {row['p99_ttft_ms']:,.2f} ms" in result.answer
    assert f"throughput {row['request_throughput']:,.2f} requests/s" in result.answer


def test_scripted_cost_uses_active_selection_and_revision_requires_state(mcp_url):
    try:
        DevelopmentProvider.scenario("revise_ttft", AgentSession())
    except ValueError as exc:
        assert "active recommendation" in str(exc)
    else:
        raise AssertionError("revision without state was accepted")
    session = AgentSession()
    run(DevelopmentProvider.scenario("cheapest_single_gpu", session), mcp_url, session=session)
    run(DevelopmentProvider.scenario("revise_ttft", session), mcp_url, session=session)
    selected = session.active_selection[0]["run_id"]
    assert selected == "23f0b13a6567"
    provider = DevelopmentProvider.scenario("cost", session)
    result = run(provider, mcp_url, session=session)
    assert result.status == "success"
    assert result.evidence[0]["rows"][0]["run_id"] == selected
    assert result.evidence[0]["applied_constraints"]["run_id"] == selected


def test_unresolved_cost_timeout_prevents_staged_recommendation_commit(mcp_url, monkeypatch):
    original = MCPGateway.call

    async def fail_cost(self, name, arguments, trusted_overrides=None, active_constraints=None):
        if name == "estimate_deployment_cost":
            raise TimeoutError("simulated MCP timeout")
        return await original(self, name, arguments, trusted_overrides, active_constraints)

    monkeypatch.setattr(MCPGateway, "call", fail_cost)
    session = AgentSession(active_constraints={"model": "Llama-3.1-8B", "profile": "chat-medium",
                                               "max_p99_ttft_ms": 200},
                           active_selection=[{"run_id": "89d871970999", "hardware": "A100-40GB"}])
    provider = ScriptedProvider([
        ModelReply(tool_calls=[call("recommend_deployment", {
            "operation": "revise", "max_p99_ttft_ms": 150})]),
        ModelReply(tool_calls=[call("estimate_deployment_cost", {"run_id": "23f0b13a6567"}, "cost")]),
        ModelReply(content="Done."),
    ])
    result = run(provider, mcp_url, session=session)
    assert result.status == "partial_failure"
    assert "previous committed selection" in result.answer
    assert session.active_constraints["max_p99_ttft_ms"] == 200
    assert session.active_selection[0]["run_id"] == "89d871970999"
    assert any(event.get("error_category") == "mcp_execution" for event in result.events)
