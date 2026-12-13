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
