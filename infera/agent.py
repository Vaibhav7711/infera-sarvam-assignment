"""Bounded model-driven MCP agent, independent of any chat interface."""

from __future__ import annotations

import asyncio
import json
import re
import time
import uuid
from dataclasses import dataclass, field
from typing import Any

from .mcp_gateway import MCPGateway, ToolArgumentError


SYSTEM = """You assist ML platform engineers using measured AgentPerfBench trace-replay data.
Use discovered tools for factual benchmark values, configuration ranking, and arithmetic.
Never invent a run, metric, GPU price, or P95 measurement. Preserve every user constraint.
Distinguish measured throughput from production guarantees and measured runs from estimated costs.
Disclose quality warnings, exclusions, and incomplete price coverage. Distinguish hourly,
monthly, and per-unit cost. Ask one clarification when a necessary model or profile is unknown.
You may answer greetings or ask clarification without a tool. Do not reveal private reasoning.
"""


@dataclass
class AgentResult:
    status: str
    answer: str
    request_id: str
    events: list[dict[str, Any]] = field(default_factory=list)
    tool_results: list[dict[str, Any]] = field(default_factory=list)


class AgentSession:
    def __init__(self):
        self.history: list[dict[str, str]] = []


class Agent:
    def __init__(self, provider, mcp_url: str, *, max_iterations: int = 6,
                 max_tool_calls: int = 10, tool_timeout: float = 15,
                 provider_timeout: float = 30, total_timeout: float = 120):
        self.provider = provider
        self.mcp_url = mcp_url
        self.max_iterations = max_iterations
        self.max_tool_calls = max_tool_calls
        self.tool_timeout = tool_timeout
        self.provider_timeout = provider_timeout
        self.total_timeout = total_timeout

    async def ask(self, question: str, session: AgentSession | None = None) -> AgentResult:
        session = session or AgentSession()
        request_id = uuid.uuid4().hex
        start = time.monotonic()
        events: list[dict[str, Any]] = []
        observations: list[dict[str, Any]] = []

        def event(category: str, iteration: int = 0, **details):
            events.append({"request_id": request_id, "category": category,
                           "iteration": iteration, "elapsed_ms": round((time.monotonic() - start) * 1000, 1),
                           **details})

        try:
            result = await asyncio.wait_for(
                self._run(question, session, event, observations, request_id), self.total_timeout
            )
        except asyncio.CancelledError:
            event("cancelled", error_category="cancelled")
            raise
        except asyncio.TimeoutError:
            event("failure", error_category="overall_timeout")
            result = AgentResult("timeout", "The request exceeded its time limit.", request_id)
        except Exception as exc:
            if time.monotonic() - start >= self.total_timeout:
                event("failure", error_category="overall_timeout")
                result = AgentResult("timeout", "The request exceeded its time limit.", request_id)
            else:
                event("failure", error_category="connection_or_provider",
                      error_type=type(exc).__name__)
                result = AgentResult("error", f"Agent request failed: {type(exc).__name__}", request_id)
        event("complete", total_execution_ms=round((time.monotonic() - start) * 1000, 1),
              result_status=result.status)
        result.events = events
        result.tool_results = observations
        return result

    async def _run(self, question, session, event, observations, request_id):
        async with MCPGateway(self.mcp_url, timeout=self.tool_timeout) as gateway:
            tools = [definition.provider_tool() for definition in gateway.tools.values()]
            messages: list[dict] = [{"role": "system", "content": SYSTEM},
                                    *session.history[-12:], {"role": "user", "content": question}]
            seen: set[tuple[str, str]] = set()
            tool_count = 0
            for iteration in range(1, self.max_iterations + 1):
                began = time.monotonic()
                try:
                    reply = await asyncio.wait_for(
                        self.provider.complete(messages, tools, timeout=self.provider_timeout),
                        self.provider_timeout,
                    )
                except asyncio.TimeoutError:
                    event("failure", iteration, error_category="provider_timeout",
                          provider_latency_ms=round((time.monotonic() - began) * 1000, 1))
                    return AgentResult("timeout", "The model provider timed out.", request_id)
                event("model", iteration, provider_latency_ms=round((time.monotonic() - began) * 1000, 1),
                      token_usage=reply.usage)
                if not reply.tool_calls:
                    answer = reply.content or "I could not produce an answer from the available evidence."
                    if not observations and re.search(r"\b\d+(?:\.\d+)?\s*(?:ms|rps|requests/s|USD|\$|tokens/s)\b", answer, re.I):
                        event("failure", iteration, error_category="ungrounded_numeric_answer")
                        return AgentResult("ungrounded_answer", "I need measured data before giving benchmark numbers.", request_id)
                    session.history.extend([{"role": "user", "content": question},
                                            {"role": "assistant", "content": answer}])
                    session.history = session.history[-12:]
                    return AgentResult("success", answer, request_id)

                messages.append({"role": "assistant", "content": reply.content,
                                 "tool_calls": [{"id": call.id, "type": "function",
                                                 "function": {"name": call.name, "arguments": call.arguments}}
                                                for call in reply.tool_calls]})
                if tool_count + len(reply.tool_calls) > self.max_tool_calls:
                    event("failure", iteration, error_category="tool_budget_exhausted")
                    return AgentResult("tool_budget_exhausted", "The tool call limit was reached.", request_id)
                for call in reply.tool_calls:
                    tool_count += 1
                    began = time.monotonic()
                    try:
                        args = json.loads(call.arguments)
                        definition = gateway.tools.get(call.name)
                        if definition is None:
                            raise ToolArgumentError(f"Unknown tool: {call.name}")
                        validated = definition.validate(args)
                        signature = (call.name, json.dumps(validated, sort_keys=True))
                        if signature in seen:
                            event("failure", iteration, tool_name=call.name, tool_call_id=call.id,
                                  error_category="repeated_call")
                            return AgentResult("repeated_call", "The model repeated an identical tool call.", request_id)
                        seen.add(signature)
                        result = await gateway.call(call.name, args)
                        observations.append({"tool_call_id": call.id, "tool_name": call.name,
                                             "arguments": validated, "result": result})
                        status = result.get("status", "unknown")
                        payload = json.dumps(result, default=str)
                        if len(payload) > 8000:
                            compact = dict(result)
                            if isinstance(compact.get("data"), list):
                                compact["data"] = compact["data"][:5]
                                compact["metadata"] = {**compact.get("metadata", {}),
                                                       "model_context_truncated": True}
                            payload = json.dumps(compact, default=str)[:8000]
                        event("tool", iteration, tool_name=call.name, tool_call_id=call.id,
                              validated_arguments=validated,
                              tool_latency_ms=round((time.monotonic() - began) * 1000, 1),
                              tool_result_status=status)
                    except (ValueError, ToolArgumentError) as exc:
                        payload = json.dumps({"error": "invalid_arguments", "message": str(exc)[:1000]})
                        event("tool_error", iteration, tool_name=call.name, tool_call_id=call.id,
                              tool_latency_ms=round((time.monotonic() - began) * 1000, 1),
                              tool_result_status="error", error_category="invalid_arguments")
                    except Exception as exc:
                        payload = json.dumps({"error": "mcp_execution", "message": str(exc)[:1000]})
                        event("tool_error", iteration, tool_name=call.name, tool_call_id=call.id,
                              tool_latency_ms=round((time.monotonic() - began) * 1000, 1),
                              tool_result_status="error", error_category="mcp_execution")
                    messages.append({"role": "tool", "tool_call_id": call.id, "content": payload})
            event("failure", self.max_iterations, error_category="iteration_exhausted")
            return AgentResult("iteration_exhausted", "The model did not finish within the iteration limit.", request_id)
