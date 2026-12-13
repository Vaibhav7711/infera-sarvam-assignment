"""Produce valid, bounded JSON for the model while retaining full tool results."""

from __future__ import annotations

import json


RUN_KEYS = ("run_id", "model", "profile", "hardware", "engine", "concurrency",
            "request_throughput", "p99_ttft_ms", "p99_tpot_ms", "p99_itl_ms",
            "p99_e2el_ms", "hourly_usd", "monthly_usd", "price_source", "price_scope",
            "usd_per_1000_requests", "usd_per_million_output_tokens",
            "quality_warnings", "constraint_margins")
META_KEYS = ("reason", "raw_matching_records", "quality_excluded_records",
             "general_quality_eligible_records", "required_metric_available_records",
             "required_metric_excluded_records", "performance_qualified_records",
             "priced_qualifying_records", "unpriced_qualifying_records",
             "returned_records", "matched_records", "missing_price_hardware")


def compact_observation(result: dict, *, max_chars: int = 8000) -> str:
    full = json.dumps(result, default=str)
    if len(full) <= max_chars:
        return full
    data = result.get("data")
    if isinstance(data, list):
        rows = data[:3]
        compact_data = [{key: row[key] for key in RUN_KEYS if key in row} for row in rows]
    elif isinstance(data, dict):
        if "run_id" in data:
            compact_data = {key: data[key] for key in RUN_KEYS if key in data}
        else:
            compact_data = {key: value[:30] if isinstance(value, list) else value
                            for key, value in data.items() if key != "profile_coverage"}
            if "profile_coverage" in data:
                compact_data["profile_coverage"] = data["profile_coverage"][:20]
    else:
        compact_data = data
    metadata = result.get("metadata", {})
    compact = {
        "status": result.get("status"),
        "data": compact_data,
        "metadata": {key: metadata[key] for key in META_KEYS if key in metadata},
        "warnings": result.get("warnings", []),
        "model_context_truncated": True,
        "original_data_count": len(data) if isinstance(data, list) else None,
    }
    encoded = json.dumps(compact, default=str)
    if len(encoded) <= max_chars:
        return encoded
    # A pathological large row or warning still needs valid JSON.
    compact["data"] = [{"run_id": row.get("run_id")} for row in data[:3]] if isinstance(data, list) else None
    compact["warnings"] = [str(item)[:300] for item in compact["warnings"][:8]]
    encoded = json.dumps(compact, default=str)
    if len(encoded) <= max_chars:
        return encoded
    compact["metadata"] = {key: value for key, value in compact["metadata"].items()
                           if key in {"reason", "returned_records", "matched_records"}}
    return json.dumps(compact, default=str)
