"""Strict tool argument boundary for SDK-generated outer argument models."""

from __future__ import annotations

from collections.abc import Mapping
from typing import Any

from mcp.server.context import CallNext, HandlerResult, ServerRequestContext
from mcp.server.mcpserver import MCPServer
from mcp.types import CallToolResult, ListToolsResult, TextContent


class StrictToolArguments:
    def __init__(self, server: MCPServer):
        self.server = server

    async def __call__(
        self, context: ServerRequestContext[Any, Any], call_next: CallNext
    ) -> HandlerResult:
        if context.method == "tools/call" and isinstance(context.params, Mapping):
            name = context.params.get("name")
            arguments = context.params.get("arguments") or {}
            tool = next(
                (item for item in await self.server.list_tools() if item.name == name), None
            )
            if tool and isinstance(arguments, Mapping):
                unexpected = set(arguments) - set(tool.input_schema.get("properties", {}))
                if unexpected:
                    names = ", ".join(sorted(str(item) for item in unexpected))
                    return CallToolResult(
                        content=[TextContent(type="text", text=f"Unknown top-level argument(s): {names}")],
                        is_error=True,
                    )

        result = await call_next(context)
        if context.method == "tools/list":
            if isinstance(result, ListToolsResult):
                for tool in result.tools:
                    tool.input_schema["additionalProperties"] = False
            elif isinstance(result, dict):
                for tool in result.get("tools", []):
                    tool["inputSchema"]["additionalProperties"] = False
        return result
