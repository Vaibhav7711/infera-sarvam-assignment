"""Primary-then-backup provider for one user turn.

A fresh FailoverProvider is built for every turn, so the primary (Sarvam) is always tried
first. If it fails with a provider-side failure, the backup (Groq) answers the same messages
and stays in charge for the rest of that turn. Messages already contain every completed tool
call and result, so nothing is replayed and the agent's analysis state is untouched.
Request errors (for example a 400) never trigger failover, and scripted mode is never used.
"""

from __future__ import annotations

import asyncio
import time

from .openai_compatible import ProviderFailure
from .provider import ModelReply


class FailoverProvider:
    def __init__(self, primary, backup, *, primary_unavailable: str | None = None,
                 primary_share: float = 0.55):
        if primary is None and backup is None:
            raise ValueError("No model provider is configured")
        self.primary = primary
        self.backup = backup
        # Leave part of each call's budget for the backup when the primary stalls.
        self.primary_share = primary_share
        self.active = primary if primary is not None else backup
        self.fallback: dict | None = None
        if primary is None:
            self._record(primary_unavailable or "missing_credentials")

    @property
    def mode(self) -> str:
        return self.active.mode

    def _record(self, reason: str):
        self.active = self.backup
        self.fallback = {"from": "sarvam", "to": self.backup.mode, "reason": reason}

    async def complete(self, messages: list[dict], tools: list[dict], *, timeout: float) -> ModelReply:
        started = time.monotonic()
        if self.active is self.primary and self.backup is not None:
            budget = timeout * self.primary_share
            try:
                return await asyncio.wait_for(self.primary.complete(messages, tools, timeout=budget), budget)
            except ProviderFailure as exc:
                self._record(exc.category)
            except asyncio.TimeoutError:
                self._record("timeout")
            remaining = max(1.0, timeout - (time.monotonic() - started))
            return await self.backup.complete(messages, tools, timeout=remaining)
        return await self.active.complete(messages, tools, timeout=timeout)

    async def close(self):
        for provider in (self.primary, self.backup):
            if provider is not None:
                await provider.close()
