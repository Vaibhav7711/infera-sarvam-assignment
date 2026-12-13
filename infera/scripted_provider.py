"""Explicit offline scenarios; tool outputs always come from the live MCP server."""

from __future__ import annotations

import json

from .provider import ModelReply, ModelToolCall
from .conversation import AgentSession


def _call(name: str, arguments: dict, call_id: str) -> ModelReply:
    return ModelReply(
        tool_calls=[ModelToolCall(call_id, name, json.dumps(arguments))],
        finish_reason="tool_calls",
    )


SCENARIOS = {
    "catalog": [
        _call("get_catalog", {}, "catalog_1"),
        ModelReply(content="The catalog shows the available benchmark scope.", finish_reason="stop"),
    ],
    "cheapest_single_gpu": [
        _call("recommend_deployment", {
            "operation": "new", "model": "Llama-3.1-8B", "profile": "chat-medium",
            "objective": "min_hourly_cost", "max_gpu_count": 1,
            "min_request_throughput": 5, "max_p99_ttft_ms": 200, "limit": 1,
        }, "recommend_1"),
        ModelReply(content="The shortlist uses measured benchmark data and should be validated for production.",
                   finish_reason="stop"),
    ],
    "revise_ttft": [
        _call("recommend_deployment", {
            "operation": "revise", "max_p99_ttft_ms": 150,
        }, "revise_1"),
        ModelReply(content="The updated shortlist retains the other active constraints.", finish_reason="stop"),
    ],
}
SCENARIO_NAMES = (*SCENARIOS, "cost")


class ScriptedProvider:
    mode = "scripted"

    def __init__(self, replies: list[ModelReply]):
        self._replies = iter(replies)

    @classmethod
    def scenario(cls, name: str, session: AgentSession | None = None) -> "ScriptedProvider":
        if name not in SCENARIO_NAMES:
            raise ValueError(f"Unknown scripted scenario {name!r}; choose from {', '.join(SCENARIO_NAMES)}")
        if name == "revise_ttft" and (session is None or session.active_constraints is None):
            raise ValueError("revise_ttft requires an active recommendation; run cheapest_single_gpu first")
        if name == "cost":
            if session is None or not session.active_selection:
                raise ValueError("cost requires an active selected run; run a recommendation first")
            run_id = session.active_selection[0]["run_id"]
            return cls([
                _call("estimate_deployment_cost", {"run_id": run_id}, "cost_1"),
                ModelReply(content="This is a benchmark-based estimate rather than a production invoice.",
                           finish_reason="stop"),
            ])
        return cls(SCENARIOS[name])

    async def complete(self, messages: list[dict], tools: list[dict], *, timeout: float) -> ModelReply:
        try:
            return next(self._replies)
        except StopIteration as exc:
            raise RuntimeError("Scripted scenario has no remaining model replies") from exc

    async def close(self) -> None:
        pass
