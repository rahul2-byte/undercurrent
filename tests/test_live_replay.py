"""The warehouse replay source: whole blocks in chain order, the same batches after a restart."""

from __future__ import annotations

import numpy as np
import pyarrow as pa
import pytest
from conftest import _trade, _write
from test_live_engine import S, synthetic_trades, write_warehouse

from undercurrent.live.replay import WarehouseReplay
from undercurrent.live.types import TRADE_SCHEMA


@pytest.fixture
def replay(data_dir):
    write_warehouse(data_dir, synthetic_trades())
    src = WarehouseReplay(S, S + 3600, blocks_per_batch=7)
    yield src
    src.close()


def test_batches_cover_every_block_once(replay):
    batches = list(replay.batches())
    assert batches[0].from_block == replay.first_block
    assert batches[-1].to_block == replay.last_block
    for a, b in zip(batches, batches[1:], strict=False):
        assert b.from_block == a.to_block + 1  # no gap, no overlap
        assert b.to_ts >= a.to_ts
    for b in batches:
        assert b.trades.schema.equals(TRADE_SCHEMA)
        blocks = b.trades.column("block_number").to_numpy()
        logs = b.trades.column("log_index").to_numpy()
        assert np.all((blocks >= b.from_block) & (blocks <= b.to_block))
        assert np.all(np.lexsort((logs, blocks)) == np.arange(len(blocks)))
    ts = pa.concat_tables([b.trades for b in batches]).column("timestamp").to_numpy()
    assert ts.min() >= S and ts.max() < S + 3600


def test_restart_gives_the_same_batches(replay):
    full = [(b.from_block, b.to_block, b.to_ts, b.trades.num_rows) for b in replay.batches()]
    cut = len(full) // 2
    again = [(b.from_block, b.to_block, b.to_ts, b.trades.num_rows)
             for b in replay.batches(full[cut][0])]
    assert again == full[cut:]


def test_speed_paces_to_event_time(data_dir, monkeypatch):
    write_warehouse(data_dir, synthetic_trades())
    slept: list[float] = []
    clock = [100.0]
    monkeypatch.setattr("undercurrent.live.replay.time.monotonic", lambda: clock[0])

    def sleep(s):
        slept.append(s)
        clock[0] += s

    monkeypatch.setattr("undercurrent.live.replay.time.sleep", sleep)
    src = WarehouseReplay(S, S + 3600, speed=60)
    batches = list(src.batches())
    src.close()
    span = batches[-1].to_ts - batches[0].to_ts
    assert sum(slept) == pytest.approx(span / 60, rel=1e-6)
    assert src.lag(batches[-1].to_ts) == pytest.approx(0.0, abs=1e-6)


def test_empty_range_is_refused(data_dir):
    _write(data_dir / "raw" / "markets.parquet", [])
    write_warehouse(data_dir, [_trade(S + 10, "quiet", "0x1", "0x2", "token1", 0.5, 1.0, 2.0)])
    with pytest.raises(RuntimeError):
        WarehouseReplay(S + 1000, S + 2000)


def test_the_replay_ends_where_the_data_ends(data_dir):
    """A later end would close open predictions without a single trade to judge them by."""
    trades = synthetic_trades()
    write_warehouse(data_dir, trades)
    src = WarehouseReplay(S, S + 30 * 86_400)
    newest = max(b.to_ts for b in src.batches())
    assert src.end_ts == newest + 1
    src.close()
    early = WarehouseReplay(S, S + 3600)
    assert early.end_ts <= S + 3600
    early.close()
