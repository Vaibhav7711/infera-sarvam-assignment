"""MCP connection, dynamic discovery, schema adaptation, and tool execution."""

from __future__ import annotations

import asyncio
import copy
from dataclasses import dataclass

import httpx2
from jsonschema import Draft202012Validator
from mcp.client import Client
from mcp.client.streamable_http import streamable_http_client


class ToolArgumentError(ValueError):
    pass


APP_CONTROLLED_FIELDS = {
    "recommend_deployment": "hourly_prices_usd",
    "estimate_deployment_cost": "hourly_usd",
}


def _inline_refs(value, definitions):
    if isinstance(value, list):
        return [_inline_refs(item, definitions) for item in value]
    if not isinstance(value, dict):
        return value
    if "$ref" in value:
        ref = value["$ref"]
        if not ref.startswith("#/$defs/"):
            raise ValueError(f"Unsupported schema reference: {ref}")
        name = ref.removeprefix("#/$defs/")
        return {**_inline_refs(definitions[name], definitions),
                **{key: _inline_refs(item, definitions) for key, item in value.items() if key != "$ref"}}
    return {key: _inline_refs(item, definitions) for key, item in value.items() if key != "$defs"}


@dataclass
class ToolDefinition:
    name: str
    description: str
    mcp_schema: dict
    provider_schema: dict
    flattened: bool

    @classmethod
    def from_mcp(cls, tool):
        original = copy.deepcopy(tool.input_schema)
        schema = _inline_refs(original, original.get("$defs", {}))
        flattened = set(schema.get("properties", {})) == {"request"} and schema.get("required") == ["request"]
        if flattened:
            schema = schema["properties"]["request"]
        provider_schema = copy.deepcopy(schema)
        controlled = APP_CONTROLLED_FIELDS.get(tool.name)
        if controlled:
            provider_schema.get("properties", {}).pop(controlled, None)
            provider_schema["required"] = [name for name in provider_schema.get("required", []) if name != controlled]
        Draft202012Validator.check_schema(original)
        Draft202012Validator.check_schema(provider_schema)
        return cls(tool.name, tool.description or "", original, provider_schema, flattened)

    def provider_tool(self):
        return {"type": "function", "function": {
            "name": self.name, "description": self.description,
            "parameters": self.provider_schema,
        }}

    def validate(self, arguments, trusted_overrides: dict | None = None):
        if not isinstance(arguments, dict):
            raise ToolArgumentError("Tool arguments must be a JSON object")
        errors = list(Draft202012Validator(self.provider_schema).iter_errors(arguments))
        if errors:
            raise ToolArgumentError("; ".join(error.message for error in errors[:3]))
        completed = {**arguments, **(trusted_overrides or {})}
        mcp_arguments = {"request": completed} if self.flattened else completed
        errors = list(Draft202012Validator(self.mcp_schema).iter_errors(mcp_arguments))
        if errors:
            raise ToolArgumentError("; ".join(error.message for error in errors[:3]))
        return mcp_arguments


class MCPGateway:
    def __init__(self, url: str, *, timeout: float = 15):
        self.url = url
        self.timeout = timeout
        self.client = None
        self.tools: dict[str, ToolDefinition] = {}
        self._http = None

    async def __aenter__(self):
        self._http = httpx2.AsyncClient(trust_env=False)
        await self._http.__aenter__()
        transport = streamable_http_client(self.url, http_client=self._http)
        try:
            self.client = await asyncio.wait_for(Client(transport).__aenter__(), self.timeout)
            await self.refresh()
            return self
        except BaseException:
            if self.client:
                await self.client.__aexit__(None, None, None)
            if self._http:
                await self._http.__aexit__(None, None, None)
            raise

    async def __aexit__(self, exc_type, exc, tb):
        try:
            if self.client:
                await self.client.__aexit__(exc_type, exc, tb)
        finally:
            if self._http:
                await self._http.__aexit__(None, None, None)
            self.tools = {}

    async def refresh(self):
        discovered = {}
        cursor = None
        seen_cursors = set()
        while True:
            page = await asyncio.wait_for(self.client.list_tools(cursor=cursor), self.timeout)
            for tool in page.tools:
                discovered[tool.name] = ToolDefinition.from_mcp(tool)
            cursor = page.next_cursor
            if not cursor:
                break
            if cursor in seen_cursors:
                raise RuntimeError("MCP discovery returned a repeated cursor")
            seen_cursors.add(cursor)
        self.tools = discovered

    async def call(self, name: str, arguments: dict, trusted_overrides: dict | None = None):
        definition = self.tools.get(name)
        if definition is None:
            raise ToolArgumentError(f"Unknown tool: {name}")
        mcp_arguments = definition.validate(arguments, trusted_overrides)
        result = await asyncio.wait_for(
            self.client.call_tool(name, mcp_arguments, read_timeout_seconds=self.timeout), self.timeout
        )
        if result.is_error:
            message = "\n".join(getattr(item, "text", str(item)) for item in result.content)
            raise RuntimeError(f"MCP tool error: {message[:1000]}")
        if result.structured_content is None:
            raise RuntimeError("MCP tool returned no structured content")
        return result.structured_content
