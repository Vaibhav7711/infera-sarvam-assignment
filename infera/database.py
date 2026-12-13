"""Idempotent import of the bundled benchmark snapshot into DuckDB."""

from __future__ import annotations

import hashlib
import csv
from pathlib import Path

import duckdb


DEFAULT_SOURCE = Path(__file__).resolve().parents[1] / "data" / "trace_replay_summary.parquet"
PRICING_SNAPSHOT = Path(__file__).resolve().parents[1] / "data" / "gpu_pricing_snapshot.csv"
SOURCE_SHA256 = "568efbdae473a830ba792317fb09cfba0ea4f667db67b93d28e72637a5c71d1e"
DATASET_VERSION = "AgentPerfBench 1.0 / 722f2b9d8a6acd222811f4e210a96865f774f6ee"
GPU_MEMORY_GB = {"2080Ti": 11, "3090": 24, "A100-40GB": 40, "H100": 80}
BF16_MODEL_PARAMETERS_BILLIONS = {
    "Llama-3.1-8B": 8,
    "Llama-3.1-70B": 70,
    "Llama-3.3-70B": 70,
    "Qwen2.5-72B": 72,
    "Qwen3.5-9B": 9,
    "Qwen3.5-27B": 27,
    "Mixtral-8x7B": 46.7,
}


def initialize_database(database_path: Path, source_path: Path = DEFAULT_SOURCE) -> None:
    """Import once and reject a different source for an existing database."""
    database_path = Path(database_path)
    source_path = Path(source_path)
    source_digest = hashlib.sha256(source_path.read_bytes()).hexdigest()
    if source_path.resolve() == DEFAULT_SOURCE.resolve() and source_digest != SOURCE_SHA256:
        raise ValueError("Bundled benchmark file does not match its recorded SHA-256")

    database_path.parent.mkdir(parents=True, exist_ok=True)
    connection = duckdb.connect(str(database_path))
    try:
        connection.execute("BEGIN TRANSACTION")
        connection.execute(
            "CREATE TABLE IF NOT EXISTS dataset_metadata (key VARCHAR PRIMARY KEY, value VARCHAR NOT NULL)"
        )
        previous = connection.execute(
            "SELECT value FROM dataset_metadata WHERE key = 'source_sha256'"
        ).fetchone()
        if previous and previous[0] != source_digest:
            raise ValueError("Existing database was initialized from a different dataset file")

        connection.execute(
            "CREATE TABLE IF NOT EXISTS benchmarks_raw AS SELECT * FROM read_parquet(?)",
            [str(source_path)],
        )
        connection.execute(
            "CREATE UNIQUE INDEX IF NOT EXISTS benchmarks_run_id ON benchmarks_raw (run_id)"
        )
        connection.execute(
            "INSERT INTO dataset_metadata VALUES ('source_sha256', ?) ON CONFLICT DO NOTHING",
            [source_digest],
        )
        connection.execute(
            "INSERT INTO dataset_metadata VALUES ('dataset_version', ?) ON CONFLICT DO NOTHING",
            [DATASET_VERSION],
        )
        connection.execute(
            """
            CREATE TABLE IF NOT EXISTS gpu_pricing (
                hardware VARCHAR PRIMARY KEY,
                hourly_usd DOUBLE NOT NULL CHECK (hourly_usd > 0),
                source VARCHAR NOT NULL,
                checked_on DATE NOT NULL,
                provider VARCHAR,
                provider_configuration VARCHAR,
                gpu_count INTEGER,
                currency VARCHAR,
                source_url VARCHAR
            )
            """
        )
        for name, column_type in (
            ("provider", "VARCHAR"), ("provider_configuration", "VARCHAR"),
            ("gpu_count", "INTEGER"), ("currency", "VARCHAR"),
            ("source_url", "VARCHAR"),
        ):
            connection.execute(f"ALTER TABLE gpu_pricing ADD COLUMN IF NOT EXISTS {name} {column_type}")
        with PRICING_SNAPSHOT.open(newline="") as pricing_file:
            for price in csv.DictReader(pricing_file):
                connection.execute(
                    """INSERT INTO gpu_pricing (
                        hardware, hourly_usd, source, checked_on, provider,
                        provider_configuration, gpu_count, currency, source_url
                    ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?) ON CONFLICT DO NOTHING""",
                    [
                        price["hardware"], float(price["hourly_usd"]),
                        price["provider"], price["observed_on"],
                        price["provider"], price["provider_configuration"],
                        int(price["gpu_count"]), price["currency"], price["source_url"],
                    ],
                )
        connection.execute(
            """CREATE TABLE IF NOT EXISTS hardware_specs (
                hardware VARCHAR PRIMARY KEY,
                gpu_count INTEGER NOT NULL,
                total_vram_gb DOUBLE NOT NULL
            )"""
        )
        for hardware, in connection.execute("SELECT DISTINCT hardware FROM benchmarks_raw").fetchall():
            base, separator, count_text = hardware.rpartition("x")
            gpu_count = int(count_text) if separator and count_text.isdigit() else 1
            gpu_name = base if gpu_count > 1 else hardware
            if gpu_name in GPU_MEMORY_GB:
                connection.execute(
                    "INSERT INTO hardware_specs VALUES (?, ?, ?) ON CONFLICT DO NOTHING",
                    [hardware, gpu_count, GPU_MEMORY_GB[gpu_name] * gpu_count],
                )
        connection.execute(
            """CREATE TABLE IF NOT EXISTS model_specs (
                model VARCHAR PRIMARY KEY,
                approximate_parameters_billions DOUBLE NOT NULL,
                approximate_bf16_weight_gb DOUBLE NOT NULL
            )"""
        )
        for model, parameters in BF16_MODEL_PARAMETERS_BILLIONS.items():
            connection.execute(
                "INSERT INTO model_specs VALUES (?, ?, ?) ON CONFLICT DO NOTHING",
                [model, parameters, parameters * 2],
            )
        connection.execute(
            """
            CREATE OR REPLACE VIEW benchmark_quality AS
            SELECT
                raw.*,
                request_throughput * duration_s / num_requests AS inferred_completion_fraction,
                (request_throughput * duration_s / num_requests < 0.999)
                    AS partial_completion_inferred,
                (input_token_throughput <= 0 OR output_token_throughput <= 0
                    OR total_token_throughput <= 0 OR mean_ttft_ms <= 0
                    OR median_ttft_ms <= 0 OR p90_ttft_ms <= 0 OR p99_ttft_ms <= 0)
                    AS zero_token_or_ttft_metric,
                (mean_tpot_ms <= 0 OR median_tpot_ms <= 0
                    OR p90_tpot_ms <= 0 OR p99_tpot_ms <= 0)
                    AS zero_tpot_metric,
                (mean_itl_ms <= 0 OR median_itl_ms <= 0
                    OR p90_itl_ms <= 0 OR p99_itl_ms <= 0)
                    AS zero_itl_metric,
                (model_specs.approximate_bf16_weight_gb > hardware_specs.total_vram_gb)
                    AS approximate_weight_memory_exceeds_vram
            FROM benchmarks_raw AS raw
            LEFT JOIN model_specs ON raw.model = model_specs.model
            LEFT JOIN hardware_specs ON raw.hardware = hardware_specs.hardware
            """
        )
        connection.execute(
            """
            CREATE OR REPLACE VIEW benchmarks_validated AS
            SELECT * FROM benchmark_quality
            WHERE NOT partial_completion_inferred
              AND NOT zero_token_or_ttft_metric
              AND NOT zero_tpot_metric
              AND NOT COALESCE(approximate_weight_memory_exceeds_vram, false)
              AND request_throughput > 0
              AND p99_e2el_ms > 0
            """
        )
        connection.execute("COMMIT")
    except Exception:
        connection.execute("ROLLBACK")
        raise
    finally:
        connection.close()
