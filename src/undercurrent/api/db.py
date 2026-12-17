"""Read-only access to the DuckDB warehouse for the API.

What: opens data/warehouse.duckdb once with read_only=True and hands each request its own
cursor. Why: the API only ever reads, so read-only mode makes it impossible for a bug in an
endpoint to damage the warehouse, and lets the build script replace the file safely.
A cursor per request is DuckDB's documented way to share one database across threads
(FastAPI runs plain `def` endpoints in a thread pool).
"""

from __future__ import annotations

from collections.abc import Iterator

import duckdb
from fastapi import Request

from undercurrent import config


def open_warehouse() -> duckdb.DuckDBPyConnection:
    path = config.warehouse_path()
    if not path.exists():
        raise RuntimeError(f"{path} not found. Run `uv run undercurrent build-warehouse` first.")
    return duckdb.connect(str(path), read_only=True)


def get_db(request: Request) -> Iterator[duckdb.DuckDBPyConnection]:
    cur = request.app.state.con.cursor()
    try:
        yield cur
    finally:
        cur.close()


def rows(cur: duckdb.DuckDBPyConnection, sql: str, params: list | None = None) -> list[dict]:
    """Run a query and return a list of dicts (column name -> value)."""
    res = cur.execute(sql, params or [])
    names = [d[0] for d in res.description]
    return [dict(zip(names, r, strict=True)) for r in res.fetchall()]
