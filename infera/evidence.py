"""Structured evidence and deterministic numerical presentation for chat clients."""

from __future__ import annotations

import re


ANALYTICAL = {"recommend_deployment", "query_benchmarks", "estimate_deployment_cost"}
NUMERICAL_OR_SELECTION = re.compile(
    r"\d|\$|\b(?:A100|H100|GPU|winner|recommend|cheapest|fastest|rps|latency|throughput)\b", re.I
)


def evidence_from_observations(observations: list[dict]) -> list[dict]:
    items = []
    for item in observations:
        if item["tool_name"] not in ANALYTICAL:
            continue
        result = item["result"]
        data = result.get("data")
        usable = result.get("status") in {"success", "partial_coverage"}
        rows = (data if isinstance(data, list) else [data] if isinstance(data, dict) else []) if usable else []
        items.append({
            "tool_call_id": item["tool_call_id"], "tool_name": item["tool_name"],
            "status": result.get("status"),
            "applied_constraints": item["arguments"].get("request", {}),
            "rows": rows, "metadata": result.get("metadata", {}),
            "warnings": result.get("warnings", []),
            "assumptions": result.get("assumptions", []),
        })
    return items


def _number(value: float | None, unit: str) -> str:
    return "unavailable" if value is None else f"{value:,.2f} {unit}"


def render_authoritative(evidence: list[dict]) -> str:
    """Render the latest relevant analytical decisions without model-authored numbers."""
    relevant = [item for item in evidence if item["tool_name"] in ANALYTICAL]
    if not relevant:
        return ""
    parts = []
    for item in relevant[-2:]:
        tool, status = item["tool_name"], item["status"]
        if status not in {"success", "partial_coverage"}:
            parts.append(f"{tool}: {str(status).replace('_', ' ')}.")
            reason = item["metadata"].get("reason")
            if reason:
                parts.append(f"Reason: {reason}.")
            for warning in item["warnings"]:
                parts.append(f"Warning: {warning}")
            continue
        if tool == "recommend_deployment":
            parts.append(f"Measured recommendation: {status.replace('_', ' ')}.")
            constraints = {key: value for key, value in item["applied_constraints"].items()
                           if key not in {"hourly_prices_usd", "run_hourly_prices_usd", "limit"}}
            parts.append(f"Applied constraints: {constraints}.")
            for rank, row in enumerate(item["rows"], 1):
                price = (_number(row.get("hourly_usd"), "USD/hour") +
                         f" ({row.get('price_source') or 'missing'}, {row.get('price_scope') or 'unknown'} rate)")
                parts.append(
                    f"{rank}. Run {row['run_id']}: {row['model']} on {row['hardware']} with {row['engine']}; "
                    f"{_number(row.get('request_throughput'), 'requests/s')}; "
                    f"P99 TTFT {_number(row.get('p99_ttft_ms'), 'ms')}; "
                    f"P99 TPOT {_number(row.get('p99_tpot_ms'), 'ms')}; "
                    f"P99 ITL {_number(row.get('p99_itl_ms'), 'ms')}; "
                    f"P99 end-to-end {_number(row.get('p99_e2el_ms'), 'ms')}; {price}."
                )
            excluded = item["metadata"].get("quality_excluded_records", 0)
            if excluded:
                parts.append(f"Quality-excluded matching runs: {excluded}.")
        elif tool == "estimate_deployment_cost" and item["rows"]:
            row = item["rows"][0]
            parts.append(
                f"Cost estimate for run {row['run_id']} on {row['hardware']}: "
                f"{_number(row.get('hourly_usd'), 'USD/hour')}; "
                f"{_number(row.get('monthly_usd'), 'USD/month')}; "
                f"{_number(row.get('usd_per_1000_requests'), 'USD/1,000 requests')}; "
                f"{_number(row.get('usd_per_million_output_tokens'), 'USD/million output tokens')}; "
                f"source {row.get('price_source') or 'missing'} "
                f"({row.get('price_scope') or 'unknown'} rate)."
            )
        elif tool == "query_benchmarks":
            parts.append(f"Measured benchmark query: {status.replace('_', ' ')}.")
            for row in item["rows"][:5]:
                parts.append(
                    f"Run {row['run_id']}: {row['model']} on {row['hardware']}; "
                    f"throughput {_number(row.get('request_throughput'), 'requests/s')}; "
                    f"P99 TTFT {_number(row.get('p99_ttft_ms'), 'ms')}; "
                    f"P99 TPOT {_number(row.get('p99_tpot_ms'), 'ms')}; "
                    f"P99 ITL {_number(row.get('p99_itl_ms'), 'ms')}; "
                    f"P99 end-to-end {_number(row.get('p99_e2el_ms'), 'ms')}."
                )
        for warning in item["warnings"]:
            parts.append(f"Warning: {warning}")
        if tool == "estimate_deployment_cost":
            for assumption in item["assumptions"]:
                parts.append(f"Assumption: {assumption}")
    if parts:
        parts.append("These are recorded benchmark measurements or stated cost estimates, not guaranteed production capacity.")
    return "\n".join(parts)


def combine_explanation(authoritative: str, model_text: str) -> str:
    if not authoritative:
        return model_text
    if NUMERICAL_OR_SELECTION.search(model_text):
        return authoritative
    return authoritative + "\n\nExplanation: " + model_text
