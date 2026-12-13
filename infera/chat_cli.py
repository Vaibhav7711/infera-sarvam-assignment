"""Minimal terminal chat using the live Sarvam model and MCP server."""

import argparse
import asyncio
import json
import os

from .agent import Agent, AgentSession
from .sarvam_provider import SarvamProvider


async def chat(url: str, show_events: bool):
    provider = SarvamProvider()
    agent = Agent(provider, url)
    session = AgentSession()
    try:
        while True:
            try:
                question = input("You> ").strip()
            except EOFError:
                break
            if question.lower() in {"exit", "quit"}:
                break
            if not question:
                continue
            if question.startswith("/price ") or question.startswith("/run-price "):
                parts = question.split()
                if len(parts) != 3:
                    print("Use /price HARDWARE USD_PER_HOUR or /run-price RUN_ID USD_PER_HOUR")
                    continue
                try:
                    rate = float(parts[2])
                    if parts[0] == "/price":
                        session.set_hardware_price(parts[1], rate)
                    else:
                        session.set_run_price(parts[1], rate)
                except ValueError as exc:
                    print(f"Invalid price: {exc}")
                    continue
                print(f"Recorded explicit override: {parts[1]} = ${rate:g}/hour")
                continue
            result = await agent.ask(question, session)
            print(f"Infera> {result.answer}")
            if show_events:
                print(json.dumps(result.events, indent=2, default=str))
    finally:
        await provider.close()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--mcp-url", default=os.getenv("INFERA_MCP_URL", "http://127.0.0.1:8001/mcp"))
    parser.add_argument("--events", action="store_true")
    options = parser.parse_args()
    asyncio.run(chat(options.mcp_url, options.events))


if __name__ == "__main__":
    main()
