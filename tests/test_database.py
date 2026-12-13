from pathlib import Path

import pytest

from infera.database import DEFAULT_SOURCE, SOURCE_SHA256, initialize_database


def test_import_is_idempotent_and_quality_flags_are_auditable(analytics):
    repository = analytics.repository
    counts = repository.one(
        """
        SELECT COUNT(*) AS total,
            SUM(CAST(partial_completion_inferred AS INTEGER)) AS partial,
            SUM(CAST(zero_token_or_ttft_metric AS INTEGER)) AS zero_token,
            SUM(CAST(zero_itl_metric AS INTEGER)) AS zero_itl,
            SUM(CAST(COALESCE(approximate_weight_memory_exceeds_vram, false) AS INTEGER))
                AS memory_warning
        FROM benchmark_quality
        """
    )
    assert counts == {
        "total": 2932,
        "partial": 724,
        "zero_token": 36,
        "zero_itl": 59,
        "memory_warning": 113,
    }
    assert repository.one("SELECT COUNT(*) AS count FROM benchmarks_validated")["count"] == 2060

    initialize_database(repository.database_path)
    assert repository.one("SELECT COUNT(*) AS count FROM benchmarks_raw")["count"] == 2932


def test_source_integrity_and_changed_source_rejection(tmp_path: Path):
    import hashlib

    assert hashlib.sha256(DEFAULT_SOURCE.read_bytes()).hexdigest() == SOURCE_SHA256
    database_path = tmp_path / "benchmarks.duckdb"
    initialize_database(database_path)
    other_source = tmp_path / "other.parquet"
    other_source.write_bytes(b"different source")
    with pytest.raises(ValueError, match="different dataset"):
        initialize_database(database_path, other_source)


def test_pricing_snapshot_is_loaded_with_provenance(analytics):
    prices = analytics.repository.fetch(
        """SELECT hardware, hourly_usd, provider, provider_configuration,
            gpu_count, currency, source_url, checked_on
        FROM gpu_pricing ORDER BY hardware"""
    )
    assert [(row["hardware"], row["hourly_usd"]) for row in prices] == [
        ("A100-40GB", 1.99), ("H100", 4.89)
    ]
    assert all(row["provider"] == "Lambda Cloud" for row in prices)
    assert all(row["gpu_count"] == 1 and row["currency"] == "USD" for row in prices)
    assert all(row["source_url"] == "https://lambda.com/pricing" for row in prices)


def test_seven_workload_profiles_have_no_validated_runs(analytics):
    rows = analytics.repository.fetch(
        """SELECT raw.profile, COUNT(*) AS raw_runs,
            COUNT(validated.run_id) AS validated_runs
        FROM benchmarks_raw AS raw
        LEFT JOIN benchmarks_validated AS validated ON raw.run_id = validated.run_id
        GROUP BY raw.profile HAVING validated_runs = 0"""
    )
    assert {row["profile"] for row in rows} == {
        "swebench-multiturn-short", "swebench-multiturn-medium",
        "terminalbench-multiturn-short", "terminalbench-multiturn-medium",
        "osworld-multiturn-short", "osworld-multiturn-medium",
        "osworld-multiturn-long",
    }
