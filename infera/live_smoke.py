"""Optional credited smoke: require a genuine Sarvam-selected MCP tool call."""

import asyncio
import json
import os
import sys

from .agent import Agent
from .sarvam_provider import SarvamProvider


async def main():
    if not os.getenv("SARVAM_API_KEY"):
        print("SARVAM_API_KEY is required", file=sys.stderr)
        return 2
    provider = SarvamProvider()
    try:
        result = await Agent(
            provider, os.getenv("INFERA_MCP_URL", "http://127.0.0.1:8001/mcp")
        ).ask("For Llama-3.1-8B on chat-medium, recommend one measured deployment with P99 end-to-end latency below 3000 ms. State its run ID and caveats.")
        print(json.dumps({"status": result.status, "answer": result.answer,
                          "tool_events": [event for event in result.events if event["category"] == "tool"]},
                         indent=2))
        return 0 if result.status == "success" and result.tool_results else 1
    finally:
        await provider.close()


if __name__ == "__main__":
    raise SystemExit(asyncio.run(main()))
