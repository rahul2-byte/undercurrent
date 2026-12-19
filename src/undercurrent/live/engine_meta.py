"""What the live engine is told about a market: focus (yes, no, unknown yet), end time, question.

What: one small interface, `lookup(ids) -> {id: MarketMeta}`. The engine asks when it first meets
a market, and again every minute while the answer is "unknown yet". The chain follower supplies
it on the live chain, where a market's question can arrive after its first trades;
`WarehouseProvider` supplies it for replays.

Why this way: on a live chain the engine cannot assume it knows a market, so not knowing is a
state of its own, not a default. Short-horizon and price-feed markets are "no" and are not
analysed; the short-horizon rule is the warehouse's (`warehouse.build`), written once. The
warehouse has two modes because it knows more than a live system would: `chain` (the default for
anything that claims to be live-like) hides end dates, which come from a later snapshot of the
market table; `warehouse` shows them, only to compare with the batch job. Questions and the focus
flag come from that same later snapshot in both modes, which a replay cannot undo.
"""

from __future__ import annotations

from typing import NamedTuple, Protocol

import duckdb
import pyarrow as pa

from undercurrent.warehouse.build import is_short_horizon

MODES = ("chain", "warehouse")


class MarketMeta(NamedTuple):
    focus: bool | None = None  # None: unknown yet
    end_ts: int | None = None
    question: str | None = None


UNKNOWN = MarketMeta()


def meta_of(question: str | None, end_ts: int | None = None) -> MarketMeta:
    """For a source that has only the question text: no question yet means unknown yet."""
    if question is None:
        return MarketMeta(end_ts=end_ts)
    return MarketMeta(not is_short_horizon(question), end_ts, question)


class MarketProvider(Protocol):
    def lookup(self, ids: list[str]) -> dict[str, MarketMeta]:
        """What is known now about each id. A missing id means unknown yet."""


class WarehouseProvider:
    """The warehouse's market table. A market it does not have stays unknown."""

    def __init__(self, con: duckdb.DuckDBPyConnection, mode: str = "chain") -> None:
        if mode not in MODES:
            raise ValueError(f"metadata mode must be one of {MODES}, not {mode!r}")
        self.con, self.mode = con, mode

    def lookup(self, ids: list[str]) -> dict[str, MarketMeta]:
        end = "epoch(m.end_date)::BIGINT" if self.mode == "warehouse" else "NULL"
        self.con.register("wanted", pa.table({"id": pa.array(ids, pa.string())}))
        rows = self.con.execute(
            f"SELECT m.id, m.is_focus, {end}, m.question FROM markets m "
            "SEMI JOIN wanted w ON w.id = m.id").fetchall()
        self.con.unregister("wanted")
        out = {i: MarketMeta(bool(f), e, q) for i, f, e, q in rows}
        return {i: out.get(i, UNKNOWN) for i in ids}
