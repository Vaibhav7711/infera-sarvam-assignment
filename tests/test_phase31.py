"""Phase 3.1 state, pricing, evidence, and offline provider regressions."""

import asyncio
import os
import subprocess
import sys

import pytest

from infera.agent import Agent, AgentSession
from infera.chat_cli import make_provider
from infera.mcp_gateway import MCPGateway, ToolArgumentError
from infera.provider import ModelReply
from infera.scripted_provider import ScriptedProvider as DevelopmentProvider
from test_agent import ScriptedProvider, call, run
from test_mcp_protocol import mcp_url


BASE = {"model": "Llama-3.1-8B", "profile": "chat-medium",
        "objective": "min_hourly_cost", "max_gpu_count": 1,
        "min_request_throughput": 5, "max_p99_ttft_ms": 200, "limit": 1}


def test_operation_schema_resolves_revisions_and_rejects_conflicts(mcp_url):
    async def check():
        async with MCPGateway(mcp_url) as gateway:
            definition = gateway.tools["recommend_deployment"]
            assert definition.validate({"operation": "new", **BASE})["request"]["min_request_throughput"] == 5
            revised = definition.validate({"operation": "revise", "max_p99_ttft_ms": 150},
                                          active_constraints=BASE)["request"]
            assert revised["max_p99_ttft_ms"] == 150
            assert revised["min_request_throughput"] == 5
            removed = definition.validate({"operation": "revise", "remove": ["min_request_throughput"]},
                                          active_constraints=BASE)["request"]
            assert "min_request_throughput" not in removed
            for proposed, active in [
                ({"operation": "revise", "max_p99_ttft_ms": 150}, None),
                ({"operation": "new", "model": "Llama-3.1-8B", "profile": "chat-medium",
                  "remove": ["min_request_throughput"]}, BASE),
                ({"operation": "revise", "max_p99_ttft_ms": 150,
                  "remove": ["max_p99_ttft_ms"]}, BASE),
                ({"operation": "revise", "model": "gpt-oss-20b"}, BASE),
                ({"operation": "revise", "max_p99_ttft_ms": None}, BASE),
            ]:
                with pytest.raises(ToolArgumentError):
                    definition.validate(proposed, active_constraints=active)
    asyncio.run(check())


def test_infeasible_revision_clears_active_selection_but_keeps_constraints(mcp_url):
    session = AgentSession()
    initial = ScriptedProvider([
        ModelReply(tool_calls=[call("recommend_deployment", {"operation": "new", **BASE})]),
        ModelReply(content="Measured shortlist available."),
    ])
    assert run(initial, mcp_url, session=session).status == "success"
    assert session.active_selection[0]["run_id"] == "89d871970999"
    impossible = ScriptedProvider([
        ModelReply(tool_calls=[call("recommend_deployment", {
            "operation": "revise", "min_request_throughput": 1000})]),
        ModelReply(content="No measured run meets the updated constraint."),
    ])
    result = run(impossible, mcp_url, session=session)
    assert result.status == "success"
    assert result.evidence[0]["status"] == "infeasible"
    assert session.active_selection == []
    assert session.active_constraints["min_request_throughput"] == 1000
    assert session.active_constraints["max_p99_ttft_ms"] == 200
    assert session.recommendation_history[-1]["status"] == "infeasible"


def test_provider_failure_preserves_committed_decision(mcp_url):
    session = AgentSession()
    run(ScriptedProvider([
        ModelReply(tool_calls=[call("recommend_deployment", {"operation": "new", **BASE})]),
        ModelReply(content="Measured shortlist available."),
    ]), mcp_url, session=session)
    prior_selection = [row["run_id"] for row in session.active_selection]
    prior_history = list(session.recommendation_history)
    failing = ScriptedProvider([
        ModelReply(tool_calls=[call("recommend_deployment", {
            "operation": "revise", "max_p99_ttft_ms": 150})]),
        RuntimeError("provider unavailable"),
    ])
    result = run(failing, mcp_url, session=session)
    assert result.status == "error"
    assert session.active_constraints["max_p99_ttft_ms"] == 200
    assert [row["run_id"] for row in session.active_selection] == prior_selection
    assert session.recommendation_history == prior_history


def test_authoritative_answer_prevents_cross_row_hardware_attribution(mcp_url):
    provider = ScriptedProvider([
        ModelReply(tool_calls=[call("recommend_deployment", {
            "operation": "new", **{**BASE, "max_p99_ttft_ms": 150}})]),
        ModelReply(content="A100 delivers 10.45 rps and is the winner."),
    ])
    result = run(provider, mcp_url)
    assert result.status == "success"
    assert result.evidence[0]["rows"][0]["hardware"] == "H100"
    assert result.evidence[0]["rows"][0]["run_id"] == "23f0b13a6567"
    assert "H100" in result.answer
    assert "A100" not in result.answer
    assert result.evidence[0]["tool_call_id"] == "call_1"
    assert result.evidence[0]["applied_constraints"]["min_request_throughput"] == 5


def test_hardware_price_applies_on_first_direct_cost_call(mcp_url):
    session = AgentSession()
    session.set_hardware_price("H100", 6)
    provider = ScriptedProvider([
        ModelReply(tool_calls=[call("estimate_deployment_cost", {"run_id": "23f0b13a6567"})]),
        ModelReply(content="This estimate uses an explicitly supplied rate."),
    ])
    first = run(provider, mcp_url, session=session)
    assert first.status == "success"
    assert first.evidence[0]["rows"][0]["hourly_usd"] == 6
    assert first.evidence[0]["rows"][0]["price_scope"] == "hardware"
    second = run(ScriptedProvider([
        ModelReply(tool_calls=[call("estimate_deployment_cost", {"run_id": "23f0b13a6567"})]),
        ModelReply(content="This is another estimate."),
    ]), mcp_url, session=session)
    assert second.evidence[0]["rows"][0]["hourly_usd"] == 6
    assert first.evidence[0]["rows"][0]["monthly_usd"] == second.evidence[0]["rows"][0]["monthly_usd"]


def test_development_provider_uses_real_mcp_and_never_falls_back(monkeypatch, mcp_url):
    monkeypatch.delenv("SARVAM_API_KEY", raising=False)
    with pytest.raises(ValueError, match="SARVAM_API_KEY"):
        make_provider("sarvam", "cheapest_single_gpu")
    provider = make_provider("scripted", "cheapest_single_gpu")
    assert isinstance(provider, DevelopmentProvider)
    result = run(provider, mcp_url, question="Execute the selected offline scenario")
    assert result.status == "success"
    assert result.provider_mode == "scripted"
    assert result.answer.startswith("[SCRIPTED DEVELOPMENT MODE]")
    assert result.evidence[0]["rows"][0]["run_id"] == "89d871970999"
    assert result.events[-1]["provider_mode"] == "scripted"


def test_new_analysis_and_sessions_are_independent(mcp_url):
    first, second = AgentSession(), AgentSession()
    run(ScriptedProvider([
        ModelReply(tool_calls=[call("recommend_deployment", {"operation": "new", **BASE})]),
        ModelReply(content="First analysis complete."),
    ]), mcp_url, session=first)
    independent = run(ScriptedProvider([
        ModelReply(tool_calls=[call("recommend_deployment", {
            "operation": "new", "model": "Llama-3.1-8B", "profile": "chat-medium", "limit": 1})]),
        ModelReply(content="Independent analysis complete."),
    ]), mcp_url, session=first)
    assert independent.status == "success"
    assert "min_request_throughput" not in first.active_constraints
    assert first.active_constraints["objective"] == "max_throughput"
    assert len(first.recommendation_history) == 2
    assert second.active_constraints is None
    first.reset()
    assert first.active_constraints is None
    assert first.recommendation_history == []


def test_recommendation_history_is_bounded():
    session = AgentSession()
    for index in range(8):
        draft = session.stage()
        draft.record_recommendation({"model": "Llama-3.1-8B", "profile": "chat-medium",
                                     "max_p99_ttft_ms": 100 + index},
                                    {"status": "infeasible", "data": []})
        session.commit(draft)
    assert len(session.recommendation_history) == 5
    assert session.active_constraints["max_p99_ttft_ms"] == 107
    assert session.active_selection == []


def test_scripted_cli_runs_new_then_revision_over_real_mcp(mcp_url):
    env = os.environ.copy()
    env.pop("SARVAM_API_KEY", None)
    env["INFERA_PROVIDER"] = "scripted"
    env["INFERA_MCP_URL"] = mcp_url
    process = subprocess.run(
        [sys.executable, "-m", "infera.chat_cli", "--scenario", "cheapest_single_gpu"],
        input="first turn\n/scenario revise_ttft\nsecond turn\nexit\n",
        capture_output=True, text=True, env=env, timeout=30,
    )
    assert process.returncode == 0, process.stderr
    assert "Provider mode: scripted" in process.stdout
    assert process.stdout.count("[SCRIPTED DEVELOPMENT MODE]") == 2
    assert "89d871970999" in process.stdout
    assert "23f0b13a6567" in process.stdout
