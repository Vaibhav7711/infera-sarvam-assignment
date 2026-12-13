"""Read-only database access for the analytical domain."""

from __future__ import annotations

from pathlib import Path
from typing import Any

import duckdb


class BenchmarkRepository:
    def __init__(self, database_path: Path):
        self.database_path = Path(database_path)

    def fetch(self, statement: str, parameters: list[Any] | None = None) -> list[dict[str, Any]]:
        with duckdb.connect(str(self.database_path), read_only=True) as connection:
            result = connection.execute(statement, parameters or [])
            names = [column[0] for column in result.description]
            return [dict(zip(names, row, strict=True)) for row in result.fetchall()]

    def one(self, statement: str, parameters: list[Any] | None = None) -> dict[str, Any]:
        return self.fetch(statement, parameters)[0]
