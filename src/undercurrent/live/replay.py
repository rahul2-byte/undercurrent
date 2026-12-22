"""Replay the warehouse as if it were live: the `TradeSource` named "replay".

What: yields every fill of a time range as batches of a few blocks, in chain order, optionally
paced at a multiple of real time (1x or 60x for a demo; as fast as possible by default).

Why this way: the engine must not know where its trades come from, so a replay has to look like
the chain follower: whole blocks, never overlapping, never skipping. Batches are cut on a fixed
block grid (block // k), so a run that is restarted in the middle sees exactly the same batches
as an uninterrupted one. The warehouse is read about one hour at a time, which keeps memory flat
however long the range is.

One difference from the chain: the warehouse has no block table, so the time of a batch's last
block is the newest trade time seen so far.
"""

from __future__ import annotations

import time
from collections.abc import Iterator
from pathlib import Path

import duckdb
import numpy as np
import pyarrow as pa

from undercurrent import config
from undercurrent.live.types import TRADE_SCHEMA, TradeBatch

BLOCKS_PER_BATCH = 5
CHUNK_BLOCKS = 2000  # blocks per warehouse query (about 50 minutes of the chain)


def _connect(path: Path, memory: str) -> duckdb.DuckDBPyConnection:
    con = duckdb.connect()
    con.execute(f"ATTACH '{path}' AS w (READ_ONLY)")
    con.execute("USE w")
    con.execute(f"SET memory_limit = '{memory}'")
    con.execute("SET threads = 2")  # each thread holds its own read buffers
    con.execute("SET enable_external_file_cache = false")  # read once, keep nothing
    return con


class WarehouseReplay:
    name = "replay"

    def __init__(
        self, start_ts: int, end_ts: int, *, blocks_per_batch: int = BLOCKS_PER_BATCH,
        speed: float | None = None, warehouse: Path | None = None, memory: str = "256MB",
    ) -> None:
        path = warehouse or config.warehouse_path()
        if not path.exists():
            raise RuntimeError(f"{path} not found. Run `uv run undercurrent build-warehouse`.")
        if end_ts <= start_ts:
            raise ValueError("the replay end must be after its start")
        self.start_ts, self.end_ts = int(start_ts), int(end_ts)
        self.k = int(blocks_per_batch)
        self.speed = speed
        self._open = lambda: _connect(path, memory)
        with self._open() as con:  # this scan fills the buffers; closing it gives them back
            first, last, newest = con.execute(
                "SELECT min(block_number) FILTER (WHERE timestamp >= ?), "
                "max(block_number) FILTER (WHERE timestamp < ?), max(timestamp) "
                "FROM trades_by_market", [self.start_ts, self.end_ts]).fetchall()[0]
        self.con = self._open()
        if first is None or last is None or last < first:
            raise RuntimeError("the warehouse has no trades in this time range")
        self.first_block, self.last_block = int(first), int(last)
        # Past the newest trade nothing is known. Letting the clock run on would close open
        # predictions as "did not happen" only because the data ended.
        self.end_ts = min(self.end_ts, int(newest) + 1)
        self._wall0: tuple[float, int] | None = None

    def _chunk(self, a: int, b: int) -> pa.Table:
        cols = ", ".join(TRADE_SCHEMA.names)
        t = self.con.sql(
            f"SELECT {cols} FROM trades WHERE block_number BETWEEN {a} AND {b} "
            "ORDER BY block_number, log_index").to_arrow_table()
        return t.cast(TRADE_SCHEMA).combine_chunks()

    def batches(self, start_block: int | None = None) -> Iterator[TradeBatch]:
        a = self.first_block if start_block is None else max(int(start_block), self.first_block)
        to_ts = self.con.execute(
            "SELECT coalesce(max(timestamp), ?) FROM trades_by_market "
            "WHERE block_number BETWEEN ? AND ?",
            [self.start_ts, a - 100, a - 1]).fetchall()[0][0]
        self._wall0 = None
        while a <= self.last_block:
            # chunks end on the batch grid, so they never change where a batch is cut
            b = min((a + CHUNK_BLOCKS) // self.k * self.k - 1, self.last_block)
            b = max(b, a)
            table = self._chunk(a, b)
            blocks = table.column("block_number").to_numpy()
            ts = table.column("timestamp").to_numpy()
            lo = a
            while lo <= b:
                hi = min((lo // self.k + 1) * self.k - 1, b)
                i, j = np.searchsorted(blocks, [lo, hi + 1])
                if j > i:
                    to_ts = max(int(to_ts), int(ts[i:j].max()))
                self._pace(int(to_ts))
                yield TradeBatch(table.slice(int(i), int(j - i)), lo, hi, int(to_ts))
                lo = hi + 1
            a = b + 1

    def _pace(self, to_ts: int) -> None:
        if not self.speed:
            return
        if self._wall0 is None:
            self._wall0 = (time.monotonic(), to_ts)
            return
        wall, first = self._wall0
        wait = wall + (to_ts - first) / self.speed - time.monotonic()
        if wait > 0:
            time.sleep(wait)

    def lag(self, to_ts: int) -> float:
        """Seconds the consumer is behind the paced schedule (0 when not paced)."""
        if not self.speed or self._wall0 is None:
            return 0.0
        wall, first = self._wall0
        return max(0.0, time.monotonic() - (wall + (to_ts - first) / self.speed))

    def close(self) -> None:
        self.con.close()
