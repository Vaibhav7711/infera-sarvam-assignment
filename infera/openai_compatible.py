"""Shared OpenAI-compatible chat-completions adapter for live model providers."""

from __future__ import annotations

import asyncio
import os
import time

import httpx

from openai import (APIConnectionError, APIStatusError, APITimeoutError, AsyncOpenAI,
                    AuthenticationError, BadRequestError, InternalServerError, NotFoundError,
                    PermissionDeniedError, RateLimitError)

from .provider import ModelReply, ModelToolCall


class ProviderFailure(Exception):
    """A provider-side failure that another provider could serve: credentials, quota,
    rate limits, connectivity, timeouts, unavailable models and 5xx. Request errors such as
    a 400 are not provider failures and never trigger failover."""

    category = "provider_failure"


class ProviderUnreachable(ProviderFailure):
    """The provider could not be reached or did not answer, after one bounded retry."""

    category = "unreachable"


class ProviderRateLimited(ProviderFailure):
    """The provider refused the request because of a rate limit."""

    category = "rate_limited"

    def __init__(self, retry_after: float | None = None):
        super().__init__("Model provider rate limit reached")
        self.retry_after = retry_after


class ProviderAuthError(ProviderFailure):
    category = "authentication"


class ProviderQuotaExhausted(ProviderFailure):
    category = "quota_exhausted"


class ProviderModelUnavailable(ProviderFailure):
    category = "model_unavailable"


class ProviderServerError(ProviderFailure):
    category = "server_error"


def _retry_after(exc: RateLimitError) -> float | None:
    headers = getattr(getattr(exc, "response", None), "headers", None) or {}
    for name in ("retry-after", "x-ratelimit-reset-requests", "x-ratelimit-reset-tokens"):
        value = headers.get(name)
        if not value:
            continue
        try:
            return max(0.0, float(value))
        except ValueError:
            # Groq reset headers use durations such as "7.66s" or "2m59.56s".
            total, number = 0.0, ""
            for char in value:
                if char.isdigit() or char == ".":
                    number += char
                elif char in "hms" and number:
                    total += float(number) * {"h": 3600, "m": 60, "s": 1}[char]
                    number = ""
            if total:
                return total
    return None


def _is_tool_use_failure(exc: BadRequestError) -> bool:
    body = exc.body if isinstance(exc.body, dict) else {}
    error = body.get("error", body) if isinstance(body, dict) else {}
    return isinstance(error, dict) and error.get("code") == "tool_use_failed"


class OpenAICompatibleProvider:
    """One provider configuration; orchestration stays in the agent."""

    mode = "openai_compatible"
    label = "OpenAI-compatible"
    key_env = ""
    default_model = ""
    default_base_url = ""
    max_tokens = 2048
    extra_body: dict | None = None
    max_rate_limit_wait = 5.0

    def __init__(self, api_key: str | None = None, *, model: str | None = None,
                 base_url: str | None = None, http_client=None):
        key = api_key or os.getenv(self.key_env)
        if not key:
            raise ValueError(f"{self.key_env} is required for live model calls")
        # A 10 s connect budget tolerates slow networks; the agent's per-call deadline still bounds it.
        self.client = AsyncOpenAI(api_key=key, base_url=base_url or self.default_base_url,
                                  max_retries=0, http_client=http_client,
                                  timeout=httpx.Timeout(60.0, connect=10.0))
        self.model = model or self.default_model

    async def complete(self, messages: list[dict], tools: list[dict], *, timeout: float) -> ModelReply:
        deadline = time.monotonic() + timeout
        async with asyncio.timeout(timeout):
            for attempt in range(2):
                try:
                    response = await self.client.chat.completions.create(
                        model=self.model, messages=messages, tools=tools or None,
                        tool_choice="auto" if tools else None, max_tokens=self.max_tokens,
                        **({"extra_body": self.extra_body} if self.extra_body else {}),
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
                except RateLimitError as exc:
                    wait = _retry_after(exc)
                    remaining = deadline - time.monotonic()
                    if (attempt or wait is None or wait > self.max_rate_limit_wait
                            or wait >= remaining - 1):
                        raise ProviderRateLimited(wait) from None
                    await asyncio.sleep(wait)
                except BadRequestError as exc:
                    # A malformed model-generated tool call is stochastic; one retry is bounded.
                    if attempt or not _is_tool_use_failure(exc):
                        raise
                except (APITimeoutError, APIConnectionError) as exc:
                    if attempt:
                        raise ProviderUnreachable(type(exc).__name__) from None
                    await asyncio.sleep(min(0.5, timeout / 10))
                except InternalServerError:
                    if attempt:
                        raise ProviderServerError("InternalServerError") from None
                    await asyncio.sleep(min(0.5, timeout / 10))
                except (AuthenticationError, PermissionDeniedError) as exc:
                    raise ProviderAuthError(type(exc).__name__) from None
                except NotFoundError:
                    raise ProviderModelUnavailable("NotFoundError") from None
                except APIStatusError as exc:
                    if exc.status_code == 402:  # e.g. Sarvam "No credits available"
                        raise ProviderQuotaExhausted("402") from None
                    if exc.status_code >= 500:
                        raise ProviderServerError(str(exc.status_code)) from None
                    raise

    async def close(self):
        await self.client.close()
