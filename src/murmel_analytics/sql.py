"""Small helpers for queries against the warehouse (DuckDB) or a snapshot (SQLite)."""

from __future__ import annotations

from typing import Any, Protocol


class _Executes(Protocol):
    def execute(self, sql: str, parameters: Any = ..., /) -> Any: ...


def one(con: _Executes, sql: str, params: Any = None) -> tuple[Any, ...]:
    """The single row of a query that always returns one (an aggregate). Raises if it returns none."""
    row = con.execute(sql, params if params is not None else []).fetchone()
    if row is None:
        raise RuntimeError(f"expected a row from: {' '.join(sql.split())[:100]}")
    return tuple(row)
