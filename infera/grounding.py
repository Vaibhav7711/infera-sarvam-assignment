"""Bounded checks for common numeric claims against trusted tool observations."""

from __future__ import annotations

import re

from .evidence import STANDALONE_NUMBER, LIST_MARKER, SENTENCE


MEASURED = {"query_benchmarks", "recommend_deployment"}
METRIC_FIELDS = {
    "ms": ("p99_ttft_ms", "p99_tpot_ms", "p99_itl_ms", "p99_e2el_ms"),
    "rps": ("request_throughput",),
    "tokens/s": ("output_token_throughput",),
}
COST_FIELDS = {
    "hour": ("hourly_usd",),
    "month": ("monthly_usd",),
    "1000 requests": ("usd_per_1000_requests",),
    "million output tokens": ("usd_per_million_output_tokens",),
}
CURRENCY = re.compile(
    r"(?i)(?:\$|\bUSD\s*)\s*(\d[\d,]*(?:\.\d+)?)(?:\s*(?:/|per\s+)\s*"
    r"(hour|hr|month|mo|1,?000\s+requests|million\s+output\s+tokens)\b)?"
)
COST_CONTEXT = (("month", r"\bmonth|monthly\b"), ("hour", r"\bhour|hourly|/h\b"),
                ("1000 requests", r"1,?000 requests"), ("million output tokens", r"million (?:output )?tokens"))
UNITS = re.compile(
    r"(?i)\b(\d+(?:\.\d+)?)\s*(ms|milliseconds?|rps|requests?\s*(?:/|per\s+)\s*(?:s|sec|second)|"
    r"tokens?\s*(?:/|per\s+)\s*(?:s|sec|second))\b"
)
RUN_ID = re.compile(r"\b[a-f0-9]{12}\b", re.I)
CLARIFY = re.compile(r"\?\s*$|\b(?:do you mean|could you clarify|which metric|please clarify)\b", re.I)
CONSTRAINT = re.compile(r"\b(?:limit|constraint|at most|at least|minimum|maximum|below|under|within|threshold|"
                        r"requested|specified|required|requirement|previous|previously|tighten|tightened|"
                        r"no run meets|does not meet|fails)\b|[≤≥<>]", re.I)
POSITIVE_SELECTION = re.compile(r"\b(?:the winner is|i recommend|recommended configuration|best configuration|cheapest configuration)\b", re.I)


def _close(claim: float, measured: float) -> bool:
    return abs(claim - measured) <= max(0.1, abs(measured) * 0.035)


def _kind(unit: str) -> str:
    unit = unit.lower()
    if unit in {"ms", "millisecond", "milliseconds"}:
        return "ms"
    if unit == "rps" or unit.startswith("request"):
        return "rps"
    return "tokens/s"


def _number(text: str) -> float:
    return float(text.replace(",", ""))


def _cost_kind(unit: str) -> str:
    unit = unit.lower().replace(",", "")
    if unit in {"hour", "hr"}:
        return "hour"
    if unit in {"month", "mo"}:
        return "month"
    if "1000" in unit:
        return "1000 requests"
    return "million output tokens"


def measured_values(observations: list[dict]) -> tuple[dict[str, list[float]], set[str], bool]:
    values = {key: [] for key in (*METRIC_FIELDS, *COST_FIELDS,
                                  *(field for fields in METRIC_FIELDS.values() for field in fields))}
    run_ids: set[str] = set()
    has_positive_selection = False
    for observation in observations:
        tool, result = observation["tool_name"], observation["result"]
        if result.get("status") not in {"success", "partial_coverage"}:
            continue
        if tool == "summarize_benchmarks" and isinstance(result.get("data"), dict):
            # Summary statistics are tool-computed measurements of the named metric.
            data = result["data"]
            kind = "ms" if data.get("unit") == "ms" else "rps" if data.get("unit") == "requests/s" else "tokens/s"
            family = next((field for field in METRIC_FIELDS["ms"] if data.get("metric", "").split("_")[1:2]
                           and field.split("_")[1] == data["metric"].split("_")[1]), None)
            for stats in [data.get("overall") or {}, *data.get("groups", [])]:
                for key in ("min", "median", "max"):
                    if isinstance(stats.get(key), (int, float)):
                        values[kind].append(float(stats[key]))
                        if family:
                            values[family].append(float(stats[key]))
            continue
        if tool not in MEASURED | {"estimate_deployment_cost"}:
            continue
        if tool == "recommend_deployment" and result.get("data"):
            has_positive_selection = True
            # Margins against the user's limits are tool-computed values, not model inventions.
            for row in result["data"]:
                margins = row.get("constraint_margins") or {}
                for name, kinds in (("request_throughput_above_min", ("rps", "request_throughput")),
                                    ("p99_ttft_ms_below_max", ("ms", "p99_ttft_ms")),
                                    ("p99_e2el_ms_below_max", ("ms", "p99_e2el_ms"))):
                    if isinstance(margins.get(name), (int, float)):
                        for kind in kinds:
                            values[kind].append(float(margins[name]))
        data = result.get("data")
        rows = data if isinstance(data, list) else [data] if isinstance(data, dict) else []
        for row in rows:
            if row.get("run_id"):
                run_ids.add(row["run_id"].lower())
            if tool in MEASURED:
                for kind, fields in METRIC_FIELDS.items():
                    for field in fields:
                        if isinstance(row.get(field), (int, float)) and not isinstance(row[field], bool):
                            values[kind].append(float(row[field]))
                            values[field].append(float(row[field]))
                if isinstance(row.get("hourly_usd"), (int, float)):
                    values["hour"].append(float(row["hourly_usd"]))
            if tool == "estimate_deployment_cost":
                for kind, fields in COST_FIELDS.items():
                    values[kind].extend(float(row[field]) for field in fields
                                        if isinstance(row.get(field), (int, float)) and not isinstance(row[field], bool))
    return values, run_ids, has_positive_selection


def constraint_numbers(observations: list[dict], constraints: dict | None = None) -> set[float]:
    """Limits the analysis actually applied: validated tool arguments and committed constraints."""
    sources = [observation.get("arguments", {}).get("request", observation.get("arguments", {}))
               for observation in observations]
    sources.append(constraints or {})
    return {float(value) for source in sources for key, value in source.items()
            if (key.startswith(("min_", "max_")) or key == "concurrency")
            and isinstance(value, (int, float)) and not isinstance(value, bool)}


def _numeric_values(value) -> set[float]:
    if isinstance(value, bool):
        return set()
    if isinstance(value, (int, float)):
        return {float(value)}
    if isinstance(value, list):
        found = {float(len(value))}
        for item in value:
            found |= _numeric_values(item)
        return found
    if isinstance(value, dict):
        return set().union(*(_numeric_values(item) for item in value.values())) if value else set()
    return set()


def supported_counts(question: str, observations: list[dict], constraints: dict | None = None) -> set[float]:
    """Non-measurement numbers an answer may cite: the question's own numbers, applied limits,
    catalog counts and selection-funnel counts. Measurements are validated separately."""
    counts = {_number(match.group(0)) for match in STANDALONE_NUMBER.finditer(question)
              if match.group(0)[0].isdigit()}
    counts |= constraint_numbers(observations, constraints)
    for observation in observations:
        result = observation["result"]
        if observation["tool_name"] == "get_catalog" and isinstance(result.get("data"), dict):
            counts |= _numeric_values(result["data"])
        if observation["tool_name"] == "summarize_benchmarks" and isinstance(result.get("data"), dict):
            overall = result["data"].get("overall") or {}
            counts |= {float(overall[key]) for key in ("count", "models", "profiles", "hardware", "engines")
                       if isinstance(overall.get(key), int)}
            counts |= {float(group["count"]) for group in result["data"].get("groups", [])}
        counts |= {float(value) for value in (result.get("metadata") or {}).values()
                   if isinstance(value, int) and not isinstance(value, bool)}
    return counts


def _has_analytical_evidence(observations: list[dict]) -> bool:
    return any(observation["tool_name"] in MEASURED | {"estimate_deployment_cost", "summarize_benchmarks"}
               and observation["result"].get("status") in {"success", "partial_coverage"}
               for observation in observations)


def _unsupported_bare_numbers(answer: str, allowed: set[float]) -> bool:
    """Without analytical evidence, a factual sentence may only cite numbers the app can vouch for.
    Questions back to the user (clarifications) are exempt."""
    for line in answer.splitlines():
        body = LIST_MARKER.sub("", line)
        for sentence in SENTENCE.split(body):
            if not sentence.strip() or sentence.rstrip().endswith("?"):
                continue
            for match in STANDALONE_NUMBER.finditer(sentence):
                token = match.group(0)
                if token[0].isdigit() and _number(token) not in allowed:
                    return True
    return False


def unsupported_claims(answer: str, question: str, observations: list[dict],
                       constraints: dict | None = None) -> list[str]:
    values, run_ids, has_selection = measured_values(observations)
    problems: list[str] = []
    clarification = bool(CLARIFY.search(answer))
    user_numbers = {float(match.group(1)) for match in UNITS.finditer(question)}
    user_numbers.update(_number(match.group(1)) for match in CURRENCY.finditer(question))
    # Restating an applied limit is allowed only beside constraint wording (checked below).
    user_numbers.update(constraint_numbers(observations, constraints))
    all_costs = [value for kind in COST_FIELDS for value in values[kind]]
    for match in CURRENCY.finditer(answer):
        nearby = answer[max(0, match.start() - 30):match.end() + 30]
        number = _number(match.group(1))
        if match.group(2):
            kind = _cost_kind(match.group(2))
        else:
            kind = next((name for name, pattern in COST_CONTEXT if re.search(pattern, nearby, re.I)), None)
        candidates = values[kind] if kind else all_costs
        if not any(_close(number, value) for value in candidates):
            kind = kind or "cost"
            nearby = answer[max(0, match.start() - 30):match.end() + 20]
            user_budget = re.search(r"\b(?:your|stated|provided|specified|budget|limit|constraint)\b", nearby, re.I)
            if not (number in user_numbers and (clarification or user_budget)):
                problems.append(f"Unsupported {kind} price claim")
    for match in UNITS.finditer(answer):
        number, kind = float(match.group(1)), _kind(match.group(2))
        nearby = answer[max(0, match.start() - 40):match.end() + 15]
        metric = None
        if kind == "ms":
            if re.search(r"\b(?:ttft|first.token)\b", nearby, re.I):
                metric = "p99_ttft_ms"
            elif re.search(r"\b(?:tpot|time.per.output.token)\b", nearby, re.I):
                metric = "p99_tpot_ms"
            elif re.search(r"\b(?:itl|inter.token)\b", nearby, re.I):
                metric = "p99_itl_ms"
            elif re.search(r"\b(?:e2el|end.to.end|total.latency)\b", nearby, re.I):
                metric = "p99_e2el_ms"
        if any(_close(number, value) for value in values[metric or kind]):
            continue
        if number in user_numbers and (clarification or CONSTRAINT.search(nearby)):
            continue
        problems.append(f"Unsupported {kind} measurement claim")
    for run_id in RUN_ID.findall(answer):
        if run_id.lower() not in run_ids and run_id.lower() not in question.lower():
            problems.append(f"Unobserved run ID {run_id}")
    if POSITIVE_SELECTION.search(answer) and not has_selection:
        problems.append("Positive recommendation without a successful recommendation result")
    if not _has_analytical_evidence(observations) and _unsupported_bare_numbers(
            answer, supported_counts(question, observations, constraints)):
        problems.append("Unsupported numeric claim without analytical evidence")
    return list(dict.fromkeys(problems))


def grounded_fallback(observations: list[dict]) -> str:
    for observation in reversed(observations):
        result = observation["result"]
        status = result.get("status")
        if status in {"infeasible", "insufficient_evidence", "missing_data", "no_matching_records"}:
            reason = result.get("metadata", {}).get("reason")
            return f"The measured-data result is {status.replace('_', ' ')}" + (f" ({reason})." if reason else ".")
        if observation["tool_name"] == "recommend_deployment" and status in {"success", "partial_coverage"}:
            runs = result.get("data") or []
            if runs:
                return f"A measured candidate is run {runs[0]['run_id']}. Review its structured result and warnings before deployment."
    return "I cannot verify that claim from the available measured results."
