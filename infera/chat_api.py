"""FastAPI wrapper for the existing model-driven MCP agent and the compiled web client."""

from __future__ import annotations

import asyncio
import json
import logging
import os
import time
import uuid
from dataclasses import dataclass, field
from pathlib import Path
from typing import Callable

from fastapi import FastAPI, HTTPException
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field

from .agent import Agent
from .conversation import AgentSession
from .mcp_gateway import MCPGateway
from .providers import make_provider, provider_configured, provider_description, validate_mode
from .scripted_provider import SCENARIO_DETAILS, SCENARIO_NAMES


logger = logging.getLogger("infera.chat")
DEFAULT_FRONTEND = Path(__file__).resolve().parents[1] / "frontend" / "dist"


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

    async def discard(self, session_id: str) -> None:
        """Release a session created for a request that was rejected before any turn ran."""
        async with self.lock:
            self.records.pop(session_id, None)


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


# Browser-facing evidence is an explicit allow-list of measured, derived and provenance fields.
PRICE_OVERRIDE_FIELDS = {"hourly_prices_usd", "run_hourly_prices_usd", "hourly_usd",
                         "run_hourly_usd", "hardware_prices_usd"}
ROW_FIELDS = {
    "get_catalog": ("profile", "raw_runs", "validated_runs"),
    "summarize_benchmarks": ("group", "count", "min", "median", "max"),
    "estimate_deployment_cost": (
        "run_id", "hardware", "measured_request_throughput", "measured_output_token_throughput",
        "hourly_usd", "monthly_usd", "usd_per_1000_requests", "usd_per_million_output_tokens",
        "price_source", "price_scope", "price_source_url", "price_observed_on",
        "provider_configuration", "operating_hours_per_month", "utilization"),
}
RUN_FIELDS = (
    "run_id", "model", "profile", "hardware", "engine", "tensor_parallelism", "concurrency",
    "num_requests", "request_throughput", "output_token_throughput", "p99_ttft_ms",
    "p99_tpot_ms", "p99_itl_ms", "p99_e2el_ms", "gpu_count", "hourly_usd", "price_source",
    "price_scope", "quality_warnings", "constraint_margins")
METADATA_FIELDS = (
    "dataset_version", "reason", "raw_matching_records", "quality_excluded_records",
    "general_quality_eligible_records", "required_metric_available_records",
    "required_metric_excluded_records", "performance_qualified_records",
    "priced_qualifying_records", "unpriced_qualifying_records", "returned_records",
    "matched_records", "missing_price_hardware", "offset", "quality_mode", "total_runs",
    "validated_runs", "partial_completion_flags", "zero_token_or_ttft_flags",
    "zero_itl_flags", "approximate_memory_flags", "metric_unavailable_records", "summarized_records",
    "group_count", "returned_groups")
DETAIL_FIELDS = ("invalid_fields", "run_id", "hardware")


def browser_evidence(evidence: list[dict]) -> list[dict]:
    items = []
    for item in evidence:
        fields = ROW_FIELDS.get(item["tool_name"], RUN_FIELDS)
        public = {
            "tool_call_id": item["tool_call_id"], "tool_name": item["tool_name"],
            "status": item["status"],
            "applied_constraints": {key: value for key, value in item["applied_constraints"].items()
                                    if key not in PRICE_OVERRIDE_FIELDS},
            "rows": [{key: row[key] for key in fields if key in row} for row in item["rows"]],
            "metadata": {key: item["metadata"][key] for key in METADATA_FIELDS if key in item["metadata"]},
            "warnings": list(item["warnings"]), "assumptions": list(item["assumptions"]),
        }
        if "catalog" in item:
            public["catalog"] = item["catalog"]
        if "summary" in item:
            public["summary"] = item["summary"]
        if isinstance(item.get("details"), dict):
            public["details"] = {key: item["details"][key] for key in DETAIL_FIELDS if key in item["details"]}
        items.append(public)
    return items


def diagnostics(events: list[dict]) -> list[dict]:
    """Technical details for an expandable panel: fixed labels and class names, never model text."""
    found = []
    for event in events:
        if event["category"] == "grounding_check":
            found.append({"kind": "grounding_check", "detail": "; ".join(event.get("unsupported_claims", []))})
        elif event["category"] == "failure":
            found.append({"kind": event.get("error_category", "failure"),
                          "detail": event.get("error_type", "")})
        elif event["category"] == "empty_completion_retry":
            found.append({"kind": "empty_completion_retry", "detail": "The model returned no text; retried once."})
        elif event["category"] == "provider_fallback":
            found.append({"kind": "provider_fallback", "detail": (
                f"{event.get('fallback_from')} -> {event.get('fallback_to')}: {event.get('fallback_reason')}")})
    unique = []
    for item in found:  # a correction attempt that repeats the same problem is reported once
        if item not in unique:
            unique.append(item)
    return unique


def active_analysis(session: AgentSession) -> dict | None:
    """The committed analytical state, so clients enable follow-ups only when valid."""
    if session.active_constraints is None:
        return None
    return {
        "constraints": {key: value for key, value in session.active_constraints.items()
                        if key not in PRICE_OVERRIDE_FIELDS},
        "selection": [{key: row.get(key) for key in ("run_id", "hardware", "engine")}
                      for row in session.active_selection],
    }


def log_turn(result) -> None:
    """Terminal trace of each MCP tool call and its result; no keys, prompts or reasoning."""
    outcomes = {item["tool_call_id"]: item["result"] for item in result.tool_results}
    short = result.request_id[:8]
    for event in result.events:
        if event["category"] == "tool":
            outcome = outcomes.get(event["tool_call_id"], {})
            data = outcome.get("data")
            runs = [row.get("run_id") for row in data if isinstance(row, dict)][:3] if isinstance(data, list) else []
            logger.info("request=%s tool=%s status=%s latency_ms=%s args=%s runs=%s", short,
                        event["tool_name"], event["tool_result_status"], event["tool_latency_ms"],
                        json.dumps(event["validated_arguments"], sort_keys=True), runs)
        elif event["category"] == "tool_error":
            logger.warning("request=%s tool=%s error=%s", short, event["tool_name"], event["error_category"])
        elif event["category"] == "model":
            logger.info("request=%s model iteration=%s latency_ms=%s finish=%s", short,
                        event["iteration"], event["provider_latency_ms"], event["finish_reason"])
        elif event["category"] in {"failure", "grounding_check"}:
            # Class names and fixed claim labels only; never exception messages or model text.
            logger.warning("request=%s %s=%s%s%s", short, event["category"], event.get("error_category"),
                           f" type={event['error_type']}" if event.get("error_type") else "",
                           f" claims={event['unsupported_claims']}" if event.get("unsupported_claims") else "")
        elif event["category"] == "provider_fallback":
            logger.warning("request=%s provider_fallback from=%s to=%s reason=%s", short,
                           event.get("fallback_from"), event.get("fallback_to"), event.get("fallback_reason"))
        elif event["category"] == "complete":
            logger.info("request=%s complete status=%s provider=%s total_ms=%s", short,
                        event["result_status"], event["provider_mode"], event["total_execution_ms"])


async def dataset_summary(url: str) -> dict:
    async with MCPGateway(url, timeout=3) as gateway:
        result = await gateway.call("get_catalog", {})
    data, metadata = result["data"], result["metadata"]
    return {
        "name": "AgentPerfBench trace_replay",
        "version": metadata.get("dataset_version"),
        "total_runs": metadata.get("total_runs"),
        "validated_runs": metadata.get("validated_runs"),
        "models": len(data.get("model", [])), "hardware": len(data.get("hardware", [])),
        "engines": len(data.get("engine", [])), "profiles": len(data.get("profile", [])),
    }


def create_app(*, provider_mode: str | None = None, mcp_url: str | None = None,
               store: SessionStore | None = None, frontend_dir: Path | None = None) -> FastAPI:
    mode = validate_mode(provider_mode or os.getenv("INFERA_PROVIDER", "sarvam"))
    url = mcp_url or os.getenv("INFERA_MCP_URL", "http://127.0.0.1:8001/mcp")
    sessions = store or SessionStore(
        ttl_seconds=float(os.getenv("INFERA_SESSION_TTL_SECONDS", "3600")),
        max_sessions=int(os.getenv("INFERA_MAX_SESSIONS", "500")),
    )
    app = FastAPI(title="Infera chat API", version="0.2.0")
    app.state.sessions = sessions
    app.state.dataset = None
    unconfigured = f"{provider_description(mode)['label']} credentials unavailable"

    @app.get("/api/health")
    async def health():
        return {"status": "ok", "provider_mode": mode}

    @app.get("/api/ready")
    async def ready():
        if not provider_configured(mode):
            raise HTTPException(status_code=503, detail=unconfigured)
        try:
            async with MCPGateway(url, timeout=3) as gateway:
                if not gateway.tools:
                    raise RuntimeError("No MCP tools discovered")
                tool_count = len(gateway.tools)
        except Exception:
            raise HTTPException(status_code=503, detail="MCP analytics unavailable") from None
        return {"status": "ready", "provider_mode": mode, "mcp_tools_available": True,
                "mcp_tool_count": tool_count}

    @app.get("/api/info")
    async def info():
        if app.state.dataset is None:
            try:
                app.state.dataset = await dataset_summary(url)
            except Exception:
                pass
        return {
            "provider": provider_description(mode),
            "scenarios": list(SCENARIO_DETAILS) if mode == "scripted" else [],
            "session_ttl_seconds": sessions.ttl_seconds,
            "dataset": app.state.dataset,
        }

    @app.post("/api/chat")
    async def chat(request: ChatRequest):
        if mode == "scripted" and request.scenario is not None and request.scenario not in SCENARIO_NAMES:
            raise HTTPException(status_code=422, detail="Unknown scripted scenario")
        if not provider_configured(mode):
            raise HTTPException(status_code=503, detail=unconfigured)
        try:
            session_id, record = await sessions.acquire(request.session_id)
        except KeyError:
            raise HTTPException(status_code=404, detail="Unknown or expired session") from None
        except OverflowError:
            raise HTTPException(status_code=503, detail="Session capacity reached") from None
        created = request.session_id is None
        async with record.lock:
            try:
                provider = make_provider(mode, request.scenario or "cheapest_single_gpu", record.session)
            except ValueError:
                if created:
                    await sessions.discard(session_id)
                raise HTTPException(status_code=409 if mode == "scripted" else 503,
                                    detail="Provider or scripted scenario unavailable") from None
            try:
                result = await Agent(provider, url).ask(request.question, record.session)
            finally:
                await provider.close()
            log_turn(result)
            answer = result.answer if result.status != "error" else "The request could not be completed."
            return {
                "status": result.status, "answer": answer, "explanation": result.explanation,
                "session_id": session_id,
                "request_id": result.request_id, "provider_mode": result.provider_mode,
                "evidence": browser_evidence(result.evidence),
                "tool_executions": safe_tool_summaries(result.events),
                "diagnostics": diagnostics(result.events),
                "fallback": result.fallback,
                "active_analysis": active_analysis(record.session),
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

    static = frontend_dir or Path(os.getenv("INFERA_FRONTEND_DIST", str(DEFAULT_FRONTEND)))
    if (static / "index.html").is_file():
        app.mount("/", StaticFiles(directory=static, html=True), name="frontend")

    return app


app = create_app()


def main():
    import uvicorn

    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s %(message)s")
    uvicorn.run("infera.chat_api:app", host=os.getenv("INFERA_CHAT_HOST", "0.0.0.0"),
                port=int(os.getenv("INFERA_CHAT_PORT", "8000")))


if __name__ == "__main__":
    main()
