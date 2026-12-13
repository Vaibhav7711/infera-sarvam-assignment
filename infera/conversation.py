"""Application-owned analytical state; language interpretation stays with the model."""

from __future__ import annotations

import copy
import re
from dataclasses import dataclass, field
from math import isfinite


HISTORY_LIMIT = 5


@dataclass
class DecisionDraft:
    constraints: dict | None
    selection: list[dict]
    recommendation: dict | None = None

    def record_recommendation(self, arguments: dict, result: dict):
        if result.get("status") == "invalid_input":
            return
        self.constraints = {key: copy.deepcopy(value) for key, value in arguments.items()
                            if key not in {"hourly_prices_usd", "run_hourly_prices_usd"}}
        self.constraints.setdefault("objective", "max_throughput")
        self.constraints.setdefault("limit", 3)
        self.selection = (copy.deepcopy(result.get("data") or [])
                          if result.get("status") in {"success", "partial_coverage"} else [])
        self.recommendation = {
            "constraints": copy.deepcopy(self.constraints),
            "status": result.get("status"),
            "run_ids": [run["run_id"] for run in self.selection],
        }


@dataclass
class AgentSession:
    history: list[dict[str, str]] = field(default_factory=list)
    active_constraints: dict | None = None
    active_selection: list[dict] = field(default_factory=list)
    recommendation_history: list[dict] = field(default_factory=list)
    hardware_prices: dict[str, float] = field(default_factory=dict)
    run_prices: dict[str, float] = field(default_factory=dict)

    def reset(self):
        self.history.clear()
        self.active_constraints = None
        self.active_selection.clear()
        self.recommendation_history.clear()
        self.hardware_prices.clear()
        self.run_prices.clear()

    def stage(self) -> DecisionDraft:
        return DecisionDraft(copy.deepcopy(self.active_constraints), copy.deepcopy(self.active_selection))

    def commit(self, draft: DecisionDraft):
        if draft.recommendation is None:
            return
        self.active_constraints = copy.deepcopy(draft.constraints)
        self.active_selection = copy.deepcopy(draft.selection)
        self.recommendation_history = [*self.recommendation_history, draft.recommendation][-HISTORY_LIMIT:]

    def context(self) -> str | None:
        if not self.active_constraints and not self.active_selection and not self.hardware_prices and not self.run_prices:
            return None
        selected = [{"run_id": row["run_id"], "hardware": row.get("hardware")}
                    for row in self.active_selection[:5]]
        return (f"Committed analytical state: active constraints={self.active_constraints}; "
                f"active selection={selected}; explicit hardware rates USD/hour={self.hardware_prices}; "
                f"explicit run rates USD/hour={self.run_prices}. "
                "For a follow-up, use recommend_deployment with operation='revise' and explicit fields or remove. "
                "For an independent analysis, use operation='new'.")

    def set_hardware_price(self, hardware: str, hourly_usd: float):
        if (not re.fullmatch(r"[A-Za-z0-9._+-]+", hardware)
                or not isinstance(hourly_usd, (int, float)) or isinstance(hourly_usd, bool)
                or not isfinite(hourly_usd) or hourly_usd <= 0):
            raise ValueError("Hardware and a positive finite hourly USD price are required")
        self.hardware_prices[hardware] = float(hourly_usd)

    def set_run_price(self, run_id: str, hourly_usd: float):
        if (not re.fullmatch(r"[a-f0-9]{12}", run_id, re.I)
                or not isinstance(hourly_usd, (int, float)) or isinstance(hourly_usd, bool)
                or not isfinite(hourly_usd) or hourly_usd <= 0):
            raise ValueError("Run ID and a positive finite hourly USD price are required")
        self.run_prices[run_id.lower()] = float(hourly_usd)

    def trusted_overrides(self, tool_name: str, arguments: dict) -> dict:
        if tool_name == "recommend_deployment":
            return {"hourly_prices_usd": dict(self.hardware_prices),
                    "run_hourly_prices_usd": dict(self.run_prices)}
        if tool_name == "estimate_deployment_cost":
            run_id = arguments.get("run_id", "").lower()
            return {"hardware_prices_usd": dict(self.hardware_prices),
                    **({"run_hourly_usd": self.run_prices[run_id]} if run_id in self.run_prices else {})}
        return {}
