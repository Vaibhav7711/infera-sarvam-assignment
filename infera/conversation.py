"""Application-owned chat state and conservative constraint updates."""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from math import isfinite


FIELD_TERMS = {
    "max_p99_ttft_ms": r"\b(?:ttft|first.token)\b",
    "max_p99_tpot_ms": r"\b(?:tpot|time.per.output.token)\b",
    "max_p99_itl_ms": r"\b(?:itl|inter.token)\b",
    "max_p99_e2el_ms": r"\b(?:end.to.end|total.latency|e2el)\b",
    "min_request_throughput": r"\b(?:throughput|rps|requests?\s*(?:/|per)\s*(?:s|sec|second))\b",
    "max_gpu_count": r"\b(?:single.gpu|gpu.count|number.of.gpus)\b",
    "objective": r"\b(?:cheapest|cost|fastest|objective|maximize throughput)\b",
    "allowed_hardware": r"\b(?:hardware|a100|h100)\b",
    "allowed_engines": r"\b(?:engine|vllm|sglang)\b",
    "concurrency": r"\bconcurren(?:cy|t)\b",
}
RESET = re.compile(r"\b(?:new question|new task|start over|reset|unrelated|separately)\b", re.I)
FOLLOW_UP = re.compile(r"\b(?:change|update|only|instead|now|same|what about|make|remove|drop|without)\b", re.I)
REMOVE = re.compile(r"\b(?:remove|drop|without|ignore|clear|no longer)\b", re.I)


def _number_near(text: str, term: str, *, latency: bool) -> float | None:
    match = re.search(term, text, re.I)
    if not match:
        return None
    after = re.sub(r"\bP(?:95|99)\b", "", text[match.end():match.end() + 65].split(",", 1)[0], flags=re.I)
    before = re.sub(r"\bP(?:95|99)\b", "", text[max(0, match.start() - 35):match.start()], flags=re.I)
    parts = ((before, True), (after, False)) if re.search(r"\b(?:rps|requests?\s*(?:/|per))", match.group(), re.I) else ((after, False), (before, True))
    for part, is_before in parts:
        matches = list(re.finditer(r"(\d+(?:\.\d+)?)\s*(ms|milliseconds?|seconds?|secs?|s|rps|requests?\s*(?:/|per)\s*(?:s|sec|second))?\b", part, re.I))
        found = matches[-1] if is_before and matches else matches[0] if matches else None
        if found:
            value = float(found.group(1))
            unit = (found.group(2) or "").lower()
            return value * 1000 if latency and unit in {"s", "sec", "secs", "second", "seconds"} else value
    return None


def _removes_field(text: str, term: str) -> bool:
    match = re.search(term, text, re.I)
    if not match:
        return False
    preceding_clause = re.split(r"\b(?:and|then|but)\b|[,;]", text[:match.start()], flags=re.I)[-1]
    return bool(REMOVE.search(preceding_clause[-35:]))


@dataclass
class AgentSession:
    history: list[dict[str, str]] = field(default_factory=list)
    recommendation: dict | None = None
    selected_runs: list[str] = field(default_factory=list)
    run_hardware: dict[str, str] = field(default_factory=dict)
    hardware_prices: dict[str, float] = field(default_factory=dict)
    run_prices: dict[str, float] = field(default_factory=dict)

    def set_hardware_price(self, hardware: str, hourly_usd: float):
        """Call only from an explicit, application-validated user action."""
        if (not re.fullmatch(r"[A-Za-z0-9._+-]+", hardware)
                or not isinstance(hourly_usd, (int, float)) or isinstance(hourly_usd, bool)
                or not isfinite(hourly_usd) or hourly_usd <= 0):
            raise ValueError("Hardware and a positive finite hourly USD price are required")
        self.hardware_prices[hardware] = hourly_usd

    def set_run_price(self, run_id: str, hourly_usd: float):
        if (not re.fullmatch(r"[a-f0-9]{12}", run_id, re.I)
                or not isinstance(hourly_usd, (int, float)) or isinstance(hourly_usd, bool)
                or not isfinite(hourly_usd) or hourly_usd <= 0):
            raise ValueError("Run ID and a positive finite hourly USD price are required")
        self.run_prices[run_id] = hourly_usd

    def begin_turn(self, question: str):
        if RESET.search(question):
            self.recommendation = None
            self.selected_runs.clear()
            self.run_hardware.clear()
            self.hardware_prices.clear()
            self.run_prices.clear()
            self.history.clear()

    def unconfirmed_hourly_rate(self, question: str) -> bool:
        rates = re.findall(r"(?:\$|\bUSD\s*)(\d+(?:\.\d+)?)\s*(?:/|per\s*)(?:h|hr|hour)\b",
                           question, re.I)
        for rate_text in rates:
            rate = float(rate_text)
            hardware_match = any(name.lower() in question.lower() and value == rate
                                 for name, value in self.hardware_prices.items())
            run_match = any(name.lower() in question.lower() and value == rate
                            for name, value in self.run_prices.items())
            if not hardware_match and not run_match:
                return True
        return False

    def context(self) -> str | None:
        if not self.recommendation and not self.selected_runs and not self.hardware_prices and not self.run_prices:
            return None
        recent_runs = {run_id: self.run_hardware.get(run_id) for run_id in self.selected_runs[-5:]}
        return (f"Verified conversation state: recommendation constraints={self.recommendation}; "
                f"selected run/hardware configurations={recent_runs}; "
                f"explicit hardware prices USD/hour={self.hardware_prices}; "
                f"explicit run prices USD/hour={self.run_prices}. "
                "Follow-up constraints are enforced by the application; choose tools normally.")

    def recommendation_arguments(self, proposed: dict, question: str) -> dict:
        args = dict(proposed)
        previous = self.recommendation
        same_scope = previous and args.get("model") == previous.get("model") and args.get("profile") == previous.get("profile")
        if same_scope and FOLLOW_UP.search(question) and not RESET.search(question):
            for field_name, old_value in previous.items():
                if field_name in {"model", "profile", "limit"}:
                    continue
                mentioned = re.search(FIELD_TERMS.get(field_name, r"a^"), question, re.I)
                if not mentioned:
                    args[field_name] = old_value
                elif _removes_field(question, FIELD_TERMS.get(field_name, r"a^")):
                    args.pop(field_name, None)
            # A short follow-up may omit the changed value in model arguments.
        for field_name in ("max_p99_ttft_ms", "max_p99_tpot_ms", "max_p99_itl_ms",
                           "max_p99_e2el_ms", "min_request_throughput"):
            term = FIELD_TERMS[field_name]
            if re.search(term, question, re.I):
                if _removes_field(question, term):
                    args.pop(field_name, None)
                else:
                    value = _number_near(question, term, latency=field_name != "min_request_throughput")
                    if value is not None:
                        args[field_name] = value
        if re.search(r"\bsingle.gpu\b", question, re.I):
            args["max_gpu_count"] = 1
        if re.search(r"\bcheapest\b", question, re.I):
            args["objective"] = "min_hourly_cost"
        return args

    def trusted_overrides(self, tool_name: str, args: dict) -> dict:
        if tool_name == "recommend_deployment" and self.hardware_prices:
            return {"hourly_prices_usd": dict(self.hardware_prices)}
        if tool_name == "estimate_deployment_cost":
            run_id = args.get("run_id")
            if run_id in self.run_prices:
                return {"hourly_usd": self.run_prices[run_id]}
            hardware = self.run_hardware.get(run_id)
            if hardware in self.hardware_prices:
                return {"hourly_usd": self.hardware_prices[hardware]}
        return {}

    def record(self, tool_name: str, arguments: dict, result: dict):
        if tool_name == "recommend_deployment" and result.get("status") not in {"invalid_input", "no_matching_records"}:
            self.recommendation = {key: value for key, value in arguments.get("request", {}).items()
                                   if key != "hourly_prices_usd"}
        if result.get("status") in {"success", "partial_coverage"}:
            data = result.get("data")
            runs = data if isinstance(data, list) else [data] if isinstance(data, dict) else []
            for run in runs:
                run_id, hardware = run.get("run_id"), run.get("hardware")
                if run_id:
                    if run_id not in self.selected_runs:
                        self.selected_runs.append(run_id)
                    if hardware:
                        self.run_hardware[run_id] = hardware
