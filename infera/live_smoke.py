"""Optional credited smoke: require a genuine model-selected MCP tool call (Sarvam or Groq)."""

import asyncio
import json
import os
import re
import sys

from .agent import Agent
from .providers import LIVE_PROVIDERS


QUESTION = ("For Llama-3.1-8B on chat-medium, recommend one measured deployment "
            "with P99 end-to-end latency below 3000 ms. State its run ID and caveats.")


def evaluate_live_result(result) -> list[str]:
    problems = []
    if result.status != "success":
        problems.append(f"agent status is {result.status}")
    answer = result.answer.strip()
    if len(answer) < 25 or re.search(r"\b(?:is|the|winner|and)\s*$|\.\.\.\s*$", answer, re.I):
        problems.append("final answer appears incomplete")
    if not re.search(r"\b(?:benchmark|measured|production|warning|quality|price|estimate|validation)\b", answer, re.I):
        problems.append("final answer omits a measurement or deployment caveat")
    qualifying_ids = set()
    for item in result.tool_results:
        if item["tool_name"] not in {"recommend_deployment", "query_benchmarks"}:
            continue
        tool_result = item["result"]
        if tool_result.get("status") not in {"success", "partial_coverage"}:
            continue
        request = item["arguments"].get("request", {})
        if request.get("model") != "Llama-3.1-8B" or request.get("profile") != "chat-medium":
            continue
        for run in tool_result.get("data") or []:
            if (run.get("model") == "Llama-3.1-8B" and run.get("profile") == "chat-medium"
                    and isinstance(run.get("p99_e2el_ms"), (int, float))
                    and 0 < run["p99_e2el_ms"] < 3000 and run.get("run_id")):
                qualifying_ids.add(run["run_id"])
    if not qualifying_ids:
        problems.append("no qualifying measured benchmark from a relevant analytical operation")
    elif not any(run_id in answer for run_id in qualifying_ids):
        problems.append("answer does not cite a qualifying observed run ID")
    return problems


async def main():
    mode = os.getenv("INFERA_PROVIDER", "sarvam")
    if mode not in LIVE_PROVIDERS:
        print("INFERA_PROVIDER must be sarvam or groq for the live smoke", file=sys.stderr)
        return 2
    provider_class = LIVE_PROVIDERS[mode]
    if not os.getenv(provider_class.key_env):
        print(f"{provider_class.key_env} is required", file=sys.stderr)
        return 2
    provider = provider_class()
    try:
        result = await Agent(
            provider, os.getenv("INFERA_MCP_URL", "http://127.0.0.1:8001/mcp")
        ).ask(QUESTION)
        problems = evaluate_live_result(result)
        print(json.dumps({"status": result.status, "answer": result.answer,
                          "tool_events": [event for event in result.events if event["category"] == "tool"],
                          "evaluation_errors": problems},
                         indent=2))
        return 0 if not problems else 1
    finally:
        await provider.close()


if __name__ == "__main__":
    raise SystemExit(asyncio.run(main()))
