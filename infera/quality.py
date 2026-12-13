"""One interpretation of benchmark quality flags across analytical tools."""

from typing import Any


def run_warnings(run: dict[str, Any]) -> list[str]:
    warnings = []
    if run.get("partial_completion_inferred"):
        warnings.append("This run implies fewer completed requests than requested.")
    if run.get("zero_token_or_ttft_metric"):
        warnings.append("Token throughput or TTFT is zero and may be unavailable.")
    if run.get("zero_tpot_metric"):
        warnings.append("TPOT is zero and may be unavailable.")
    if run.get("zero_itl_metric"):
        warnings.append("P99 ITL was not measured; zero in the source is unavailable data.")
    if run.get("approximate_weight_memory_exceeds_vram"):
        warnings.append("Approximate BF16 weight size exceeds listed GPU memory; offloading is unknown.")
    return warnings


def public_run(run: dict[str, Any]) -> dict[str, Any]:
    """Keep source flags while preventing missing ITL from looking like zero latency."""
    result = dict(run)
    if result.get("zero_itl_metric"):
        result["p99_itl_ms"] = None
    result["quality_warnings"] = run_warnings(run)
    return result


def combined_warnings(runs: list[dict[str, Any]]) -> list[str]:
    return list(dict.fromkeys(warning for run in runs for warning in run_warnings(run)))
