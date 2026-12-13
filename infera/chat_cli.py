"""Terminal chat with explicit Sarvam or offline scripted provider mode."""

import argparse
import asyncio
import json
import os

from .agent import Agent, AgentSession
from .sarvam_provider import SarvamProvider
from .scripted_provider import SCENARIO_NAMES, ScriptedProvider


def make_provider(mode: str, scenario: str, session: AgentSession | None = None):
    if mode == "sarvam":
        return SarvamProvider()
    if mode == "scripted":
        return ScriptedProvider.scenario(scenario, session)
    raise ValueError("INFERA_PROVIDER must be sarvam or scripted")


async def chat(url: str, show_events: bool, mode: str, scenario: str):
    session = AgentSession()
    provider = make_provider(mode, scenario, session) if mode == "sarvam" else None
    print(f"Provider mode: {mode}" + (f"; scripted scenario: {scenario}" if mode == "scripted" else ""))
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
            if question == "/reset":
                session.reset()
                print("Conversation and pricing state reset.")
                continue
            if question.startswith("/scenario ") and mode == "scripted":
                scenario = question.split(maxsplit=1)[1]
                if scenario not in SCENARIO_NAMES:
                    print("Choose a scenario: " + ", ".join(SCENARIO_NAMES))
                    continue
                print(f"Scripted scenario: {scenario}")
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
            if mode == "scripted":
                try:
                    provider = ScriptedProvider.scenario(scenario, session)
                except ValueError as exc:
                    print(f"Scripted scenario unavailable: {exc}")
                    continue
            result = await Agent(provider, url).ask(question, session)
            print(f"Infera> {result.answer}")
            if show_events:
                print(json.dumps(result.events, indent=2, default=str))
    finally:
        if provider:
            await provider.close()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--mcp-url", default=os.getenv("INFERA_MCP_URL", "http://127.0.0.1:8001/mcp"))
    parser.add_argument("--events", action="store_true")
    parser.add_argument("--scenario", choices=sorted(SCENARIO_NAMES), default="cheapest_single_gpu")
    options = parser.parse_args()
    asyncio.run(chat(options.mcp_url, options.events, os.getenv("INFERA_PROVIDER", "sarvam"), options.scenario))


if __name__ == "__main__":
    main()
