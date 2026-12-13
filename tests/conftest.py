from pathlib import Path

import duckdb
import pytest

from infera.analytics import BenchmarkAnalytics
from infera.database import DEFAULT_SOURCE, initialize_database
from infera.repository import BenchmarkRepository


@pytest.fixture
def analytics(tmp_path: Path) -> BenchmarkAnalytics:
    database_path = tmp_path / "benchmarks.duckdb"
    initialize_database(database_path)
    return BenchmarkAnalytics(BenchmarkRepository(database_path))


@pytest.fixture
def four_run_analytics(tmp_path: Path) -> BenchmarkAnalytics:
    """A small, known input with an answer that changes at a 3-second limit."""
    source_path = tmp_path / "four_runs.parquet"
    with duckdb.connect(":memory:") as connection:
        connection.execute(
            """
            CREATE TABLE four_runs AS SELECT * FROM read_parquet(?)
            WHERE run_id IN (
                'bd35d64c0c49', '27bb1403ca16',
                'f9fab82f00c5', 'f6c530ee5005'
            )
            """,
            [str(DEFAULT_SOURCE)],
        )
        assert connection.execute("SELECT COUNT(*) FROM four_runs").fetchone()[0] == 4
        connection.execute("COPY four_runs TO ? (FORMAT PARQUET)", [str(source_path)])
    database_path = tmp_path / "four_runs.duckdb"
    initialize_database(database_path, source_path)
    return BenchmarkAnalytics(BenchmarkRepository(database_path))
