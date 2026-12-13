"""FastAPI wrapper for the existing model-driven MCP agent."""

from __future__ import annotations

import asyncio
import os
import time
import uuid
from dataclasses import dataclass, field
from typing import Callable

from fastapi import FastAPI, HTTPException
from pydantic import BaseModel, Field

from .agent import Agent
from .chat_cli import make_provider
from .conversation import AgentSession
from .mcp_gateway import MCPGateway
from .scripted_provider import SCENARIO_NAMES


@dataclass
class SessionRecord:
    session: AgentSession = field(default_factory=AgentSession)
    lock: asyncio.Lock = field(default_factory=asyncio.Lock)
    expires_at: float = 0


class SessionStore:
    def __init__(self, *, ttl_seconds: float = 3600, max_sessions: int = 500,
                 clock: Callable[[], float] = time.monotonic):
        self.ttl_seconds = ttl_seconds
        self.max_sessions = max_sessions
        self.clock = clock
        self.records: dict[str, SessionRecord] = {}
        self.lock = asyncio.Lock()

    async def acquire(self, session_id: str | None = None) -> tuple[str, SessionRecord]:
        async with self.lock:
            now = self.clock()
            for key, record in list(self.records.items()):
                if record.expires_at <= now and not record.lock.locked():
                    del self.records[key]
            if session_id is not None:
                record = self.records.get(session_id)
                if record is None:
                    raise KeyError("Unknown or expired session")
            else:
                if len(self.records) >= self.max_sessions:
                    raise OverflowError("Session capacity reached")
                session_id = uuid.uuid4().hex
                record = SessionRecord()
                self.records[session_id] = record
            record.expires_at = now + self.ttl_seconds
            return session_id, record


class ChatRequest(BaseModel):
    question: str = Field(min_length=1, max_length=4000)
    session_id: str | None = Field(default=None, min_length=32, max_length=32)
    scenario: str | None = None


class ResetRequest(BaseModel):
    session_id: str = Field(min_length=32, max_length=32)


def safe_tool_summaries(events: list[dict]) -> list[dict]:
    return [{key: event[key] for key in (
        "iteration", "tool_name", "tool_call_id", "tool_latency_ms",
        "tool_result_status", "error_category") if key in event}
        for event in events if event["category"] in {"tool", "tool_error"}]


def create_app(*, provider_mode: str | None = None, mcp_url: str | None = None,
               store: SessionStore | None = None) -> FastAPI:
    mode = provider_mode or os.getenv("INFERA_PROVIDER", "sarvam")
    if mode not in {"sarvam", "scripted"}:
        raise ValueError("INFERA_PROVIDER must be sarvam or scripted")
    url = mcp_url or os.getenv("INFERA_MCP_URL", "http://127.0.0.1:8001/mcp")
    sessions = store or SessionStore(
        ttl_seconds=float(os.getenv("INFERA_SESSION_TTL_SECONDS", "3600")),
        max_sessions=int(os.getenv("INFERA_MAX_SESSIONS", "500")),
    )
    app = FastAPI(title="Infera chat API", version="0.1.0")
    app.state.sessions = sessions

    @app.get("/api/health")
    async def health():
        return {"status": "ok", "provider_mode": mode}

    @app.get("/api/ready")
    async def ready():
        if mode == "sarvam" and not os.getenv("SARVAM_API_KEY"):
            raise HTTPException(status_code=503, detail="Sarvam credentials unavailable")
        try:
            async with MCPGateway(url, timeout=3) as gateway:
                if not gateway.tools:
                    raise RuntimeError("No MCP tools discovered")
        except Exception:
            raise HTTPException(status_code=503, detail="MCP analytics unavailable") from None
        return {"status": "ready", "provider_mode": mode, "mcp_tools_available": True}

    @app.post("/api/chat")
    async def chat(request: ChatRequest):
        if mode == "scripted" and request.scenario is not None and request.scenario not in SCENARIO_NAMES:
            raise HTTPException(status_code=422, detail="Unknown scripted scenario")
        try:
            session_id, record = await sessions.acquire(request.session_id)
        except KeyError:
            raise HTTPException(status_code=404, detail="Unknown or expired session") from None
        except OverflowError:
            raise HTTPException(status_code=503, detail="Session capacity reached") from None
        async with record.lock:
            try:
                provider = make_provider(mode, request.scenario or "cheapest_single_gpu", record.session)
            except ValueError:
                raise HTTPException(status_code=409 if mode == "scripted" else 503,
                                    detail="Provider or scripted scenario unavailable") from None
            try:
                result = await Agent(provider, url).ask(request.question, record.session)
            finally:
                await provider.close()
            answer = result.answer if result.status != "error" else "The request could not be completed."
            return {
                "status": result.status, "answer": answer, "session_id": session_id,
                "request_id": result.request_id, "provider_mode": result.provider_mode,
                "evidence": result.evidence,
                "tool_executions": safe_tool_summaries(result.events),
            }

    @app.post("/api/session/reset")
    async def reset(request: ResetRequest):
        try:
            session_id, record = await sessions.acquire(request.session_id)
        except KeyError:
            raise HTTPException(status_code=404, detail="Unknown or expired session") from None
        async with record.lock:
            record.session.reset()
        return {"status": "reset", "session_id": session_id}

    return app


app = create_app()


def main():
    import uvicorn

    uvicorn.run("infera.chat_api:app", host=os.getenv("INFERA_CHAT_HOST", "0.0.0.0"),
                port=int(os.getenv("INFERA_CHAT_PORT", "8000")))


if __name__ == "__main__":
    main()
