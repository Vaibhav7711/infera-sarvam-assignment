"""Structured evidence and deterministic numerical presentation for chat clients."""

from __future__ import annotations

import re


ANALYTICAL = {"recommend_deployment", "query_benchmarks", "estimate_deployment_cost", "summarize_benchmarks"}
EVIDENCE_TOOLS = ANALYTICAL | {"get_catalog"}
CATALOG_LISTS = ("model", "hardware", "engine", "profile", "concurrency")
NUMERICAL_OR_SELECTION = re.compile(
    r"\d|\$|\b(?:A100|H100|GPU|winner|recommend|cheapest|fastest|rps|latency|throughput)\b", re.I
)
# Sentence-level claims that structured evidence already states: standalone numbers, money,
# percentages and rankings. Digits inside identifiers (Llama-3.1-8B, H100, P95) are not claims.
# Models such as gpt-oss write identifiers with Unicode hyphens (U+2010-U+2015, e.g. Llama‑3.1‑8B).
HYPHENS = "\\-\u2010-\u2015"
STANDALONE_NUMBER = re.compile(rf"[$€£%]|(?<![\w.{HYPHENS}])\d[\d,]*(?:\.\d+)?(?![\w{HYPHENS}])")
RANKING = re.compile(r"\b(?:winners?|recommend\w*|cheapest|fastest|slowest|best|worst|lowest|highest|"
                     r"top|optimal|ideal|rank\w*)\b", re.I)
MEASUREMENT = re.compile(
    r"[$€£%]|\d[\d,]*(?:\.\d+)?\s*(?:ms\b|milliseconds?|s\b|sec\b|seconds?|rps\b|req/s|"
    r"requests?\s*(?:/|per)|tokens?\s*(?:/|per)|usd\b|gpus?\b)", re.I)
LIST_MARKER = re.compile(r"^\s*(?:\d+[.)]|[-*\u2022])\s+")
SENTENCE = re.compile(r"(?<=[.!?])\s+")


def evidence_from_observations(observations: list[dict]) -> list[dict]:
    items = []
    for item in observations:
        if item["tool_name"] not in EVIDENCE_TOOLS:
            continue
        result = item["result"]
        data = result.get("data")
        usable = result.get("status") in {"success", "partial_coverage"}
        evidence = {
            "tool_call_id": item["tool_call_id"], "tool_name": item["tool_name"],
            "status": result.get("status"),
            "applied_constraints": item["arguments"].get("request", item["arguments"]),
            "rows": [], "metadata": result.get("metadata", {}),
            "warnings": result.get("warnings", []),
            "assumptions": result.get("assumptions", []),
        }
        if item["tool_name"] == "get_catalog":
            # Group summary: one row per workload profile with raw and validated run counts.
            if usable and isinstance(data, dict):
                evidence["rows"] = list(data.get("profile_coverage", []))
                evidence["catalog"] = {name: list(data.get(name, [])) for name in (*CATALOG_LISTS, "metrics")}
            elif not usable and isinstance(data, dict):
                evidence["details"] = data
        elif item["tool_name"] == "summarize_benchmarks" and usable and isinstance(data, dict):
            # Rows are the per-group statistics; the overall summary covers every matching run.
            evidence["rows"] = list(data.get("groups", []))
            evidence["summary"] = {key: data.get(key) for key in ("metric", "unit", "statistic", "group_by", "overall")}
        elif usable:
            evidence["rows"] = data if isinstance(data, list) else [data] if isinstance(data, dict) else []
        elif isinstance(data, dict):
            # Domain outcomes such as invalid_input carry diagnostic details, never runs.
            evidence["details"] = data
        items.append(evidence)
    return items


def _number(value: float | None, unit: str) -> str:
    return "unavailable" if value is None else f"{value:,.2f} {unit}"


def _render_catalog(item: dict) -> str:
    if item["status"] != "success":
        return f"get_catalog: {str(item['status']).replace('_', ' ')}."
    metadata, catalog = item["metadata"], item.get("catalog", {})
    scope = f" for {item['applied_constraints']['model']}" if item["applied_constraints"].get("model") else ""
    parts = [
        f"Catalog{scope}: {metadata.get('total_runs', 0):,} recorded runs, "
        f"{metadata.get('validated_runs', 0):,} pass the recommendation quality policy.",
        f"Models ({len(catalog.get('model', []))}): {', '.join(map(str, catalog.get('model', [])))}.",
        f"Hardware ({len(catalog.get('hardware', []))}): {', '.join(map(str, catalog.get('hardware', [])))}.",
        f"Engines: {', '.join(map(str, catalog.get('engine', [])))}; "
        f"concurrency levels: {', '.join(map(str, catalog.get('concurrency', [])))}.",
        "Runs by workload profile (raw / validated):",
    ]
    parts.extend(f"- {row['profile']}: {row['raw_runs']:,} / {row['validated_runs']:,}" for row in item["rows"])
    return "\n".join(parts)


def render_authoritative(evidence: list[dict]) -> str:
    """Render the latest relevant analytical decisions without model-authored numbers."""
    relevant = [item for item in evidence if item["tool_name"] in ANALYTICAL]
    if not relevant:
        catalogs = [item for item in evidence if item["tool_name"] == "get_catalog"]
        return _render_catalog(catalogs[-1]) if catalogs else ""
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
        elif tool == "summarize_benchmarks":
            summary = item.get("summary") or {}
            overall, unit = summary.get("overall") or {}, summary.get("unit", "")
            scope = ", ".join(f"{key} {value}" for key, value in item["applied_constraints"].items()
                              if key in {"model", "profile", "hardware", "engine", "concurrency"} and value is not None)
            parts.append(
                f"Summary of run-level {summary.get('metric')} across {overall.get('count', 0):,} measured runs"
                + (f" ({scope})" if scope else "")
                + f" in {overall.get('profiles', 0)} workload profiles: minimum {_number(overall.get('min'), unit)}, "
                f"median {_number(overall.get('median'), unit)}, maximum {_number(overall.get('max'), unit)}.")
            for row in item["rows"][:10]:
                parts.append(f"- {summary.get('group_by')} {row['group']}: {row['count']} runs, "
                             f"min {_number(row.get('min'), unit)}, median {_number(row.get('median'), unit)}, "
                             f"max {_number(row.get('max'), unit)}")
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


def _claims(sentence: str, supported: set[float] | None = None) -> bool:
    """True when a sentence states a measurement, price, ranking or an unsupported count."""
    body = LIST_MARKER.sub("", sentence)
    if MEASUREMENT.search(body) or RANKING.search(body):
        return True
    for match in STANDALONE_NUMBER.finditer(body):
        token = match.group(0)
        if token[0].isdigit() and float(token.replace(",", "")) not in (supported or set()):
            return True
    return False


def safe_explanation(authoritative: str, model_text: str,
                     supported: set[float] | None = None) -> str | None:
    """Model prose a client may show beside structured evidence, or None when nothing is left.

    Sentences restating measurements, prices or rankings are dropped because the evidence
    renders them deterministically. Dataset limitations ("P95 is not recorded; P99 is"),
    clarifications and counts the evidence supports ("17 workload profiles") survive."""
    if not authoritative:
        return model_text
    kept: list[str] = []
    in_code = False
    for line in model_text.splitlines():
        if line.lstrip().startswith("```"):
            in_code = not in_code  # code blocks echo raw tool output; drop them whole
            continue
        if in_code or line.lstrip().startswith("|"):
            continue  # markdown tables duplicate the evidence cards
        marker = LIST_MARKER.match(line)
        prefix = marker.group(0) if marker else ""
        parts = [part for part in SENTENCE.split(line[len(prefix):])
                 if part.strip() and not _claims(part, supported)]
        if parts:
            kept.append(prefix + " ".join(parts))
        elif not line.strip() and kept and kept[-1]:
            kept.append("")
    text = "\n".join(kept).strip()
    return text or None


def combine_explanation(authoritative: str, model_text: str, supported: set[float] | None = None) -> str:
    if not authoritative:
        return model_text
    explanation = safe_explanation(authoritative, model_text, supported)
    if explanation is None:
        return authoritative
    return authoritative + "\n\nExplanation: " + explanation
