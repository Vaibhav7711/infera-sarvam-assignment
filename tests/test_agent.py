"""Scripted model responses against the actual MCP HTTP server and DuckDB."""

import asyncio
import json

import pytest

from infera.agent import Agent, AgentSession
from infera.mcp_gateway import MCPGateway, ToolArgumentError
from infera.sarvam_provider import ModelReply, ModelToolCall
from test_mcp_protocol import mcp_url


class ScriptedProvider:
    def __init__(self, replies):
        self.replies = iter(replies)
        self.requests = []

    async def complete(self, messages, tools, *, timeout):
        self.requests.append((list(messages), tools))
        response = next(self.replies)
        if isinstance(response, Exception):
            raise response
        return response


def call(name, arguments, id="call_1"):
    return ModelToolCall(id, name, json.dumps(arguments) if not isinstance(arguments, str) else arguments)


def run(provider, url, question="Find benchmarks", session=None, **settings):
    return asyncio.run(Agent(provider, url, **settings).ask(question, session))


def test_discovery_schema_and_strict_execution(mcp_url, monkeypatch):
    monkeypatch.setenv("HTTP_PROXY", "http://127.0.0.1:1")
    monkeypatch.setenv("ALL_PROXY", "http://127.0.0.1:1")
    monkeypatch.setenv("NO_PROXY", "")
    async def check():
        async with MCPGateway(mcp_url) as gateway:
            definition = gateway.tools["recommend_deployment"]
            assert definition.flattened
            assert "request" not in definition.provider_schema["properties"]
            assert definition.provider_schema["required"] == ["operation"]
            assert definition.provider_schema["properties"]["operation"]["enum"] == ["new", "revise"]
            assert definition.provider_schema["additionalProperties"] is False
            assert definition.provider_schema["properties"]["limit"]["maximum"] == 10
            assert definition.validate({"operation": "new", "model": "Llama-3.1-8B", "profile": "chat-medium"}) == {
                "request": {"model": "Llama-3.1-8B", "profile": "chat-medium"}}
            with pytest.raises(ToolArgumentError):
                definition.validate({"request": {"model": "Llama-3.1-8B", "profile": "chat-medium"},
                                     "allowed_hardware": ["H100"]})
            with pytest.raises(ToolArgumentError):
                definition.validate({"operation": "new", "model": "Llama-3.1-8B", "profile": "chat-medium", "limit": 999})
    asyncio.run(check())


def test_single_tool_and_id_association(mcp_url):
    provider = ScriptedProvider([
        ModelReply(tool_calls=[call("get_catalog", {"model": "Llama-3.1-8B"}, "id_a")]),
        ModelReply(content="Catalog found."),
    ])
    result = run(provider, mcp_url)
    assert result.status == "success"
    assert result.tool_results[0]["result"]["status"] == "success"
    assert provider.requests[1][0][-1]["tool_call_id"] == "id_a"
    assert provider.requests[1][0][-2]["tool_calls"][0]["id"] == "id_a"
    assert all(tool["function"]["parameters"] for tool in provider.requests[0][1])


def test_multiple_sequential_and_same_response_calls(mcp_url):
    provider = ScriptedProvider([
        ModelReply(tool_calls=[call("get_catalog", {}, "a")]),
        ModelReply(tool_calls=[call("query_benchmarks", {"model": "Llama-3.1-8B", "limit": 1}, "b")]),
        ModelReply(tool_calls=[call("estimate_deployment_cost", {"run_id": "f6c530ee5005"}, "c"),
                                    call("get_catalog", {"model": "gpt-oss-20b"}, "d")]),
        ModelReply(content="Done."),
    ])
    result = run(provider, mcp_url)
    assert result.status == "success"
    assert [row["tool_call_id"] for row in result.tool_results] == ["a", "b", "c", "d"]
    sent = provider.requests[-1][0]
    assert [row["tool_call_id"] for row in sent if row["role"] == "tool"] == ["a", "b", "c", "d"]


def test_recommendation_then_cost(mcp_url):
    provider = ScriptedProvider([
        ModelReply(tool_calls=[call("recommend_deployment", {
            "operation": "new",
            "model": "Llama-3.1-8B", "profile": "chat-medium", "concurrency": 1,
            "max_p99_e2el_ms": 3000, "max_gpu_count": 2, "limit": 1,
        })]),
        ModelReply(tool_calls=[call("estimate_deployment_cost", {"run_id": "f6c530ee5005"}, "cost")]),
        ModelReply(content="Measured candidate and estimated cost."),
    ])
    result = run(provider, mcp_url)
    assert result.status == "success"
    assert result.tool_results[0]["result"]["data"][0]["run_id"] == "f6c530ee5005"
    assert result.tool_results[1]["result"]["data"]["run_id"] == "f6c530ee5005"


@pytest.mark.parametrize("arguments,error", [
    ({"model": "Llama-3.1-8B"}, "invalid_arguments"),
    ({"model": "Llama-3.1-8B", "profile": "chat-medium", "limit": 999}, "invalid_arguments"),
    ({"request": {"model": "Llama-3.1-8B", "profile": "chat-medium"},
      "allowed_hardware": ["H100"]}, "invalid_arguments"),
])
def test_bad_arguments_can_be_repaired(mcp_url, arguments, error):
    provider = ScriptedProvider([
        ModelReply(tool_calls=[call("recommend_deployment", arguments)]),
        ModelReply(content="Please clarify the benchmark constraints."),
    ])
    result = run(provider, mcp_url)
    assert result.status == "success"
    assert result.tool_results == []
    assert json.loads(provider.requests[1][0][-1]["content"])["error"] == error


def test_unknown_tool_and_malformed_json(mcp_url):
    for selected in [call("made_up", {}), call("get_catalog", "{broken")]:
        provider = ScriptedProvider([ModelReply(tool_calls=[selected]), ModelReply(content="I need to retry.")])
        result = run(provider, mcp_url)
        assert result.status == "success"
        assert any(e["error_category"] == "invalid_arguments" for e in result.events if e["category"] == "tool_error")


def test_repeated_call_and_budgets(mcp_url):
    repeated = ScriptedProvider([
        ModelReply(tool_calls=[call("get_catalog", {}, "a")]),
        ModelReply(tool_calls=[call("get_catalog", {}, "b")]),
    ])
    assert run(repeated, mcp_url).status == "repeated_call"
    exhausted = ScriptedProvider([ModelReply(tool_calls=[call("get_catalog", {})])])
    assert run(exhausted, mcp_url, max_tool_calls=0).status == "tool_budget_exhausted"
    iteration = ScriptedProvider([ModelReply(tool_calls=[call("get_catalog", {})])])
    assert run(iteration, mcp_url, max_iterations=1).status == "iteration_exhausted"


def test_timeout_and_connection_failure(mcp_url):
    class Slow:
        async def complete(self, messages, tools, *, timeout):
            await asyncio.sleep(0.5)
    slow = run(Slow(), mcp_url, provider_timeout=0.01)
    assert slow.status == "timeout", slow.events
    assert run(Slow(), mcp_url, provider_timeout=2, total_timeout=0.1).status == "timeout"
    assert run(ScriptedProvider([]), "http://127.0.0.1:1/mcp", tool_timeout=0.2).status == "error"


def test_domain_statuses_and_follow_up(mcp_url):
    session = AgentSession()
    first = ScriptedProvider([
        ModelReply(tool_calls=[call("recommend_deployment", {
            "operation": "new",
            "model": "Llama-3.1-8B", "profile": "chat-medium", "min_request_throughput": 1000})]),
        ModelReply(content="No measured run satisfies that limit."),
    ])
    result = run(first, mcp_url, session=session)
    assert result.tool_results[0]["result"]["status"] == "infeasible"
    second = ScriptedProvider([
        ModelReply(tool_calls=[call("recommend_deployment", {
            "operation": "new",
            "model": "gpt-oss-20b", "profile": "coding-singleturn", "allowed_hardware": ["H100x2"],
            "allowed_engines": ["vllm"], "max_p99_itl_ms": 10000})]),
        ModelReply(content="ITL evidence is unavailable."),
    ])
    result = run(second, mcp_url, question="Now constrain P99 ITL to 10 seconds", session=session)
    assert result.tool_results[0]["result"]["status"] == "insufficient_evidence"
    assert any(row["content"] == "Find benchmarks" for row in second.requests[0][0] if row["role"] == "user")
    assert result.tool_results[0]["arguments"]["request"]["max_p99_itl_ms"] == 10000
