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
            "min_request_throughput": 5, "max_p99_ttft_ms": 200, "limit": 3,
        }, "recommend_1"),
        ModelReply(content="The shortlist uses measured benchmark data and should be validated for production.",
                   finish_reason="stop"),
    ],
    "summary": [
        _call("summarize_benchmarks", {
            "metric": "p99_ttft_ms", "model": "Llama-3.1-8B", "hardware": "H100", "group_by": "profile",
        }, "summary_1"),
        ModelReply(content="These are run-level P99 values; the dataset records no P95.", finish_reason="stop"),
    ],
    "revise_ttft": [
        _call("recommend_deployment", {
            "operation": "revise", "max_p99_ttft_ms": 150,
        }, "revise_1"),
        ModelReply(content="The updated shortlist retains the other active constraints.", finish_reason="stop"),
    ],
}
SCENARIO_NAMES = (*SCENARIOS, "cost")

# What each fixed scenario actually does, so a client never implies free-text interpretation.
SCENARIO_DETAILS = (
    {"name": "cheapest_single_gpu", "label": "Recommend deployment", "requires": None,
     "prompt": ("Recommend the lowest-cost single-GPU Llama-3.1-8B chat-medium deployment "
                "with at least 5 requests/s and P99 TTFT at most 200 ms.")},
    {"name": "revise_ttft", "label": "Tighten TTFT to 150 ms", "requires": "active_analysis",
     "prompt": "Tighten the P99 TTFT limit to 150 ms and keep the other active constraints."},
    {"name": "cost", "label": "Estimate monthly cost", "requires": "active_selection",
     "prompt": "Estimate the hourly and monthly cost of the selected run."},
    {"name": "summary", "label": "P99 TTFT summary", "requires": None,
     "prompt": "Summarize run-level P99 TTFT for Llama-3.1-8B on H100 across workload profiles."},
    {"name": "catalog", "label": "Coverage by profile", "requires": None,
     "prompt": "Summarize raw and validated benchmark coverage by workload profile."},
)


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
