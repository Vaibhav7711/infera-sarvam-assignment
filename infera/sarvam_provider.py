"""OpenAI-compatible Sarvam Token Factory adapter."""

from __future__ import annotations

import asyncio
import os
from dataclasses import dataclass, field

from openai import AsyncOpenAI, APITimeoutError, APIConnectionError, RateLimitError, InternalServerError


MODEL = "deepseekv4.1-flash-1017"
BASE_URL = "https://api.sarvam.ai/v2"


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


class SarvamProvider:
    def __init__(self, api_key: str | None = None, *, model: str = MODEL, base_url: str = BASE_URL,
                 http_client=None):
        key = api_key or os.getenv("SARVAM_API_KEY")
        if not key:
            raise ValueError("SARVAM_API_KEY is required for live model calls")
        self.client = AsyncOpenAI(api_key=key, base_url=base_url, max_retries=0,
                                  http_client=http_client)
        self.model = model

    async def complete(self, messages: list[dict], tools: list[dict], *, timeout: float) -> ModelReply:
        async with asyncio.timeout(timeout):
            for attempt in range(2):
                try:
                    response = await self.client.chat.completions.create(
                        model=self.model, messages=messages, tools=tools or None,
                        tool_choice="auto" if tools else None, max_tokens=2048,
                    )
                    if not response.choices:
                        return ModelReply(finish_reason="empty")
                    choice = response.choices[0]
                    message = choice.message
                    return ModelReply(
                        content=message.content,
                        tool_calls=[ModelToolCall(id=call.id, name=call.function.name,
                                                  arguments=call.function.arguments)
                                    for call in (message.tool_calls or [])],
                        usage=response.usage.model_dump() if response.usage else None,
                        finish_reason=choice.finish_reason,
                    )
                except (APITimeoutError, APIConnectionError, RateLimitError, InternalServerError):
                    if attempt:
                        raise
                    await asyncio.sleep(min(0.5, timeout / 10))

    async def close(self):
        await self.client.close()
