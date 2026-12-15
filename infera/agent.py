"""Bounded model-driven MCP agent, independent of any chat interface."""

from __future__ import annotations

import asyncio
import json
import time
import uuid
from dataclasses import dataclass, field
from typing import Any

from .mcp_gateway import MCPGateway, ToolArgumentError
from .conversation import AgentSession
from .evidence import (combine_explanation, evidence_from_observations, render_authoritative,
                       safe_explanation)
from .grounding import grounded_fallback, supported_counts, unsupported_claims
from .observation import compact_observation
from .openai_compatible import ProviderFailure, ProviderRateLimited, ProviderUnreachable


SYSTEM = """You assist ML platform engineers using measured AgentPerfBench trace-replay data.
Use discovered tools for factual benchmark values, configuration ranking, and arithmetic.
Never invent a run, metric, GPU price, or P95 measurement. Preserve every user constraint.
Distinguish measured throughput from production guarantees and measured runs from estimated costs.
Disclose quality warnings, exclusions, and incomplete price coverage. Distinguish hourly,
monthly, and per-unit cost. Ask one clarification when a necessary model or profile is unknown.
For recommendations choose operation='new' for an independent analysis or 'revise' for a
follow-up. On revise, omitted fields inherit existing constraints; use remove for explicit
deletion. User price overrides are application controlled and unavailable in model arguments.
Budget limits are distinct from supplier rates. You may answer greetings or ask clarification without a tool.
Choose tools by the decision asked: general performance questions (typical or range of latency or
throughput, comparisons across profiles, hardware, engines or concurrency) -> summarize_benchmarks;
individual run lookups or top-N run lists -> query_benchmarks; constrained deployment decisions ->
recommend_deployment; cost of a known run -> estimate_deployment_cost. Never answer a general
latency question with an arbitrary list of runs. The dataset records per-run P99, P90, median and
mean latencies but no P95; say so and offer the closest recorded statistic. Lead your final answer
with one or two plain sentences that answer the question; tables are rendered from tool results.
Use get_catalog for dataset coverage or run counts by workload profile. Before asking a clarification
about models, hardware or profiles, mention only values the catalog returned; never invent identifiers.
When the user changes constraints of the active analysis, call recommend_deployment with
operation='revise'; an infeasible result is a valid answer, not a reason to switch tools.
Do not reveal private reasoning.
"""


def failure_types(exc: BaseException) -> str:
    """Leaf exception classes (and HTTP status when present), never messages."""
    if isinstance(exc, BaseExceptionGroup):
        return "/".join(dict.fromkeys(failure_types(item) for item in exc.exceptions))
    status = getattr(exc, "status_code", None)
    return type(exc).__name__ + (f"({status})" if isinstance(status, int) else "")


@dataclass
class AgentResult:
    status: str
    answer: str
    request_id: str
    events: list[dict[str, Any]] = field(default_factory=list)
    tool_results: list[dict[str, Any]] = field(default_factory=list)
    evidence: list[dict[str, Any]] = field(default_factory=list)
    provider_mode: str = "unknown"
    # Model prose safe to display beside structured evidence; None when withheld or absent.
    explanation: str | None = None
    # Set when the primary provider failed and the backup answered: {"from", "to", "reason"}.
    fallback: dict | None = None


class Agent:
    def __init__(self, provider, mcp_url: str, *, max_iterations: int = 6,
                 max_tool_calls: int = 10, tool_timeout: float = 15,
                 provider_timeout: float = 50, total_timeout: float = 150,
                 max_corrections: int = 1):
        self.provider = provider
        self.mcp_url = mcp_url
        self.max_iterations = max_iterations
        self.max_tool_calls = max_tool_calls
        self.tool_timeout = tool_timeout
        self.provider_timeout = provider_timeout
        self.total_timeout = total_timeout
        self.max_corrections = max_corrections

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
                discovered = any(item["category"] in {"discovery", "model"} for item in events)
                event("failure", error_category="provider_failure" if discovered else "mcp_connection",
                      error_type=failure_types(exc))
                result = AgentResult("error", f"Agent request failed: {type(exc).__name__}", request_id)
        fallback = getattr(self.provider, "fallback", None)
        if fallback:
            event("provider_fallback", **{f"fallback_{key}": value for key, value in fallback.items()})
        event("complete", total_execution_ms=round((time.monotonic() - start) * 1000, 1),
              result_status=result.status, provider_mode=getattr(self.provider, "mode", "test"))
        result.events = events
        result.tool_results = observations
        result.evidence = evidence_from_observations(observations)
        result.provider_mode = getattr(self.provider, "mode", "test")
        result.fallback = dict(fallback) if fallback else None
        if result.provider_mode == "scripted":
            result.answer = "[SCRIPTED DEVELOPMENT MODE]\n" + result.answer
        return result

    async def _run(self, question, session, event, observations, request_id):
        draft = session.stage()
        async with MCPGateway(self.mcp_url, timeout=self.tool_timeout) as gateway:
            tools = [definition.provider_tool() for definition in gateway.tools.values()]
            event("discovery", tool_count=len(tools))
            messages: list[dict] = [{"role": "system", "content": SYSTEM},
                                    *([{"role": "system", "content": session.context()}] if session.context() else []),
                                    *session.history[-12:], {"role": "user", "content": question}]
            seen: set[tuple[str, str]] = set()
            unresolved_failures: set[tuple[str, str]] = set()
            tool_count = 0
            corrections = 0
            empty_retries = 0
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
                except ProviderUnreachable as exc:
                    event("failure", iteration, error_category="provider_unreachable", error_type=str(exc),
                          provider_latency_ms=round((time.monotonic() - began) * 1000, 1))
                    return AgentResult("provider_unreachable", "The model provider could not be reached. "
                                       "No analysis state was changed; check connectivity and retry.", request_id)
                except ProviderRateLimited as exc:
                    wait = f" Retry in about {round(exc.retry_after)} seconds." if exc.retry_after else " Retry shortly."
                    event("failure", iteration, error_category="rate_limited",
                          provider_latency_ms=round((time.monotonic() - began) * 1000, 1))
                    return AgentResult("rate_limited", "The model provider is rate limiting requests. "
                                       "No analysis state was changed." + wait, request_id)
                except ProviderFailure as exc:
                    event("failure", iteration, error_category="provider_unavailable", error_type=exc.category,
                          provider_latency_ms=round((time.monotonic() - began) * 1000, 1))
                    return AgentResult("provider_unavailable", "The model service is unavailable right now. "
                                       "No analysis state was changed; retry shortly.", request_id)
                event("model", iteration, provider_latency_ms=round((time.monotonic() - began) * 1000, 1),
                      token_usage=reply.usage, finish_reason=reply.finish_reason)
                if reply.finish_reason == "length":
                    event("failure", iteration, error_category="truncated_generation")
                    return AgentResult("truncated_generation", "The model response was truncated. Please retry.", request_id)
                if reply.tool_calls and reply.finish_reason not in {None, "tool_calls"}:
                    event("failure", iteration, error_category="incomplete_tool_calls")
                    return AgentResult("incomplete_tool_calls", "The model did not finish its tool call.", request_id)
                if not reply.tool_calls and reply.finish_reason not in {None, "stop"}:
                    event("failure", iteration, error_category="unexpected_termination")
                    return AgentResult("unexpected_termination", "The model stopped unexpectedly.", request_id)
                if not reply.tool_calls:
                    if unresolved_failures:
                        event("failure", iteration, error_category="unresolved_mcp_execution")
                        return AgentResult(
                            "partial_failure",
                            "A benchmark tool failed before the analytical decision completed. "
                            "The previous committed selection remains active; retry the request.",
                            request_id,
                        )
                    if not reply.content or not reply.content.strip():
                        # Some models occasionally end a turn with no text; retry once within budget.
                        if empty_retries < 1 and iteration < self.max_iterations:
                            empty_retries += 1
                            event("empty_completion_retry", iteration)
                            continue
                        event("failure", iteration, error_category="empty_completion")
                        return AgentResult("empty_completion", "The model returned an empty answer.", request_id)
                    answer = reply.content.strip()
                    unsupported = unsupported_claims(answer, question, observations, draft.constraints)
                    if unsupported:
                        event("grounding_check", iteration, error_category="unsupported_claim",
                              unsupported_claims=unsupported)
                        if corrections < self.max_corrections and iteration < self.max_iterations:
                            corrections += 1
                            messages.append({"role": "assistant", "content": answer})
                            messages.append({"role": "user", "content":
                                "Revise your answer using only measured tool evidence. "
                                "Unsupported claims: " + "; ".join(unsupported) + ". "
                                "You may ask for clarification or state the evidence limit. "
                                "Do not invent metrics, prices, run IDs, or a positive recommendation."})
                            continue
                        fallback = render_authoritative(evidence_from_observations(observations)) or grounded_fallback(observations)
                        session.commit(draft)
                        session.history.extend([{"role": "user", "content": question},
                                                {"role": "assistant", "content": fallback}])
                        session.history = session.history[-12:]
                        return AgentResult("grounding_fallback", fallback, request_id)
                    authoritative = render_authoritative(evidence_from_observations(observations))
                    supported = supported_counts(question, observations, draft.constraints)
                    explanation = safe_explanation(authoritative, answer, supported)
                    answer = combine_explanation(authoritative, answer, supported)
                    session.commit(draft)
                    session.history.extend([{"role": "user", "content": question},
                                            {"role": "assistant", "content": answer}])
                    session.history = session.history[-12:]
                    return AgentResult("success", answer, request_id, explanation=explanation)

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
                    signature = None
                    try:
                        args = json.loads(call.arguments)
                        definition = gateway.tools.get(call.name)
                        if definition is None:
                            raise ToolArgumentError(f"Unknown tool: {call.name}")
                        overrides = session.trusted_overrides(call.name, args) if isinstance(args, dict) else {}
                        validated = definition.validate(args, overrides, draft.constraints)
                        signature = (call.name, json.dumps(validated, sort_keys=True))
                        if signature in seen:
                            event("failure", iteration, tool_name=call.name, tool_call_id=call.id,
                                  error_category="repeated_call")
                            return AgentResult("repeated_call", "The model repeated an identical tool call.", request_id)
                        result = await gateway.call(call.name, args, overrides, draft.constraints)
                        seen.add(signature)
                        unresolved_failures.discard(signature)
                        if call.name == "recommend_deployment":
                            draft.record_recommendation(validated["request"], result)
                        observations.append({"tool_call_id": call.id, "tool_name": call.name,
                                             "arguments": validated, "result": result})
                        status = result.get("status", "unknown")
                        payload = compact_observation(result)
                        event("tool", iteration, tool_name=call.name, tool_call_id=call.id,
                              validated_arguments=validated,
                              tool_latency_ms=round((time.monotonic() - began) * 1000, 1),
                              tool_result_status=status)
                    except (ValueError, ToolArgumentError):
                        payload = json.dumps({"error": "invalid_arguments",
                                              "message": "Tool arguments were rejected; check the tool schema."})
                        event("tool_error", iteration, tool_name=call.name, tool_call_id=call.id,
                              tool_latency_ms=round((time.monotonic() - began) * 1000, 1),
                              tool_result_status="error", error_category="invalid_arguments")
                    except Exception:
                        if signature is not None:
                            unresolved_failures.add(signature)
                        payload = json.dumps({"error": "mcp_execution",
                                              "message": "The analytical tool failed; retry if appropriate."})
                        event("tool_error", iteration, tool_name=call.name, tool_call_id=call.id,
                              tool_latency_ms=round((time.monotonic() - began) * 1000, 1),
                              tool_result_status="error", error_category="mcp_execution")
                    messages.append({"role": "tool", "tool_call_id": call.id, "content": payload})
            event("failure", self.max_iterations, error_category="iteration_exhausted")
            return AgentResult("iteration_exhausted", "The model did not finish within the iteration limit.", request_id)
