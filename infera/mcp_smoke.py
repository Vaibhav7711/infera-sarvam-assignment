"""Inspect MCP discovery and invoke one tool over Streamable HTTP."""

from __future__ import annotations

import argparse
import asyncio
import json
import sys

from mcp.client import Client


async def inspect_server(url: str, tool_name: str | None, arguments: dict) -> None:
    error = None
    async with Client(url) as client:
        print(f"Protocol: {client.protocol_version}")
        print(f"Server: {client.server_info.name if client.server_info else 'unknown'}")
        print(f"Tools capability: {client.server_capabilities.tools is not None}")
        tools = (await client.list_tools()).tools
        for tool in tools:
            print(f"\n{tool.name}: {tool.description}")
            print(json.dumps(tool.input_schema, indent=2))
        if tool_name:
            print(f"\nCalling {tool_name}")
            result = await client.call_tool(tool_name, arguments)
            if result.is_error:
                message = "\n".join(getattr(item, "text", str(item)) for item in result.content)
                error = f"{tool_name} failed: {message}"
            else:
                print(json.dumps(result.structured_content, indent=2, default=str))
    if error:
        raise RuntimeError(error)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--url", default="http://127.0.0.1:8001/mcp")
    parser.add_argument("--tool", help="Tool to call after discovery")
    parser.add_argument("--args", default="{}", help="JSON object of tool arguments")
    options = parser.parse_args()
    arguments = json.loads(options.args)
    if not isinstance(arguments, dict):
        parser.error("--args must contain a JSON object")
    try:
        asyncio.run(inspect_server(options.url, options.tool, arguments))
    except Exception as exc:
        print(f"MCP smoke error: {exc}", file=sys.stderr)
        raise SystemExit(1) from exc


if __name__ == "__main__":
    main()
