"""The small provider contract used by the MCP orchestrator."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Protocol


@dataclass
class ModelToolCall:
    id: str
    name: str
    arguments: str


@dataclass
class ModelReply:
    content: str | None = None
    tool_calls: list[ModelToolCall] = field(default_factory=list)
    usage: dict | None = None
    finish_reason: str | None = None


class ModelProvider(Protocol):
    mode: str

    async def complete(self, messages: list[dict], tools: list[dict], *, timeout: float) -> ModelReply: ...

    async def close(self) -> None: ...
