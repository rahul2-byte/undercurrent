"""The live runner with a fake chain: a new run, resume, interrupt, catch-up, the lock and the
disk guard. The warehouse is synthetic; nothing touches the network or the real data directory."""

from __future__ import annotations

import json
import pickle
import sqlite3

import joblib
import pyarrow as pa
import pytest
from test_live_engine import END, HOUR, FakeModels, S, synthetic_trades, write_warehouse

from undercurrent import config
from undercurrent.live import runner
from undercurrent.live.engine import Engine
from undercurrent.live.engine_meta import MarketMeta
from undercurrent.live.types import TRADE_SCHEMA, TradeBatch

QUESTIONS = {"up": "Will it rise?", "back": "Will it rain?", "wash": "Who wins?",
             "btc": "Bitcoin Up or Down - 5 minutes"}


def chain_rows() -> list[dict]:
    """The fake chain's fills: the synthetic trades with the warehouse view's extra column."""
    out = []
    for r in synthetic_trades():
        yes = r["price"] if r["nonusdc_side"] == "token1" else 1 - r["price"]
        out.append({**{k: r[k] for k in TRADE_SCHEMA.names if k in r}, "yes_price": yes})
    return sorted(out, key=lambda r: (r["block_number"], r["log_index"]))


class FakeSource:
    """Looks like `PolygonSource` to the runner. Blocks are two seconds long."""

    name = "polygon"
    ROWS = chain_rows()

    def __init__(self, stop, *, head=S + HOUR, last=END - 1, per_batch=30, stop_after=None):
        self.stop, self.per_batch, self.stop_after = stop, per_batch, stop_after
        self.first_head, self.last = head // 2, last // 2
        self.confirmed = self.first_head
        self.client = self.resolver = self
        self.started_at = None
        self.late_gaps = []

    def head(self):
        return self.first_head

    def confirmed_head(self):
        return self.first_head

    def block_timestamp(self, n):
        return n * 2

    def lookup(self, ids):
        return {i: (not i.startswith("btc"), None, QUESTIONS.get(i)) for i in ids}

    def batches(self, start_block=None):
        self.started_at, sent, a = start_block, 0, start_block
        self.confirmed = self.last
        while a <= self.last and not self.stop.is_set():
            b = min((a // self.per_batch + 1) * self.per_batch - 1, self.last)
            rows = [r for r in self.ROWS if a <= r["block_number"] <= b]
            yield TradeBatch(pa.Table.from_pylist(rows, schema=TRADE_SCHEMA), a, b, b * 2 + 1)
            a, sent = b + 1, sent + 1
            if self.stop_after and sent >= self.stop_after:
                self.stop.set()


@pytest.fixture
def chain(data_dir):
    """A warehouse that ends at the replay start; the fake chain has everything, also later."""
    write_warehouse(data_dir, [t for t in synthetic_trades() if t["timestamp"] < S])
    path = config.models_dir() / "trade_models.joblib"
    path.parent.mkdir(parents=True, exist_ok=True)
    joblib.dump(FakeModels(), path)
    return data_dir


def run(name="live", log=None, quick=False, **source):
    made = []

    def factory(stop):
        made.append(FakeSource(stop, **source))
        return made[-1]

    lines = log if log is not None else []
    summary = runner.run_live(name, source_factory=factory, min_free_gb=0, status_every_s=0,
                              log=lines.append, quick=quick)
    return summary, made[0]


def alerts(name="live"):
    con = sqlite3.connect(config.live_dir() / name / "live.db")
    rows = con.execute("SELECT id, type, status, payload FROM alerts ORDER BY id").fetchall()
    con.close()
    return rows


def test_provider_wraps_the_resolver():
    class Resolver:
        def lookup(self, ids):
            return {"1": (True, 5, "q"), "c:x": (None, None, None)}

    got = runner.LiveProvider(Resolver()).lookup(["1", "c:x"])
    assert got["1"] == MarketMeta(True, 5, "q") and got["c:x"].focus is None


def test_quick_start_saves_and_resumes(chain):
    lines: list[str] = []
    summary, source = run(log=lines, quick=True, last=S + 8 * HOUR)
    directory = config.live_dir() / "live"
    meta = runner.read_meta(directory)
    head = (S + HOUR) // 2
    assert meta["mode"] == "quick" and meta["start_block"] == head == source.started_at
    assert meta["full_history_ts"] == meta["start_ts"] + runner.FULL_HISTORY_S  # there is a gap
    assert meta["phase"] == "stopped" and meta["source"] == "polygon"
    assert summary["saved"] and summary["last_block"] == (S + 8 * HOUR) // 2
    assert (directory / "checkpoint.pkl").exists() and not runner.is_locked(directory)
    assert any("block" in line and "alerts:" in line for line in lines)  # the status line
    assert any("limited history" in line for line in lines)

    again, source2 = run(last=END - 1)
    assert source2.started_at == summary["last_block"] + 1  # from the checkpoint, nothing else
    assert again["last_block"] == (END - 1) // 2
    assert runner.read_meta(directory)["start_block"] == head


def test_stopping_and_resuming_gives_the_same_alerts(chain):
    run("whole")
    first, _ = run("parts", stop_after=40)
    assert first["saved"] and first["last_block"] < (END - 1) // 2
    run("parts")
    assert alerts("parts") == alerts("whole")
    assert {a[1] for a in alerts("whole")} >= {"move", "wash"}


def test_catch_up_starts_after_the_warehouse(chain, monkeypatch):
    monkeypatch.setattr(runner, "LIVE_BLOCKS", 100)
    made = []

    def factory(stop):
        made.append(FakeSource(stop, head=END - 1))
        return made[-1]

    runner.run_live("c", source_factory=factory, min_free_gb=0,
                    log=lambda m: None)
    meta = runner.read_meta(config.live_dir() / "c")
    block, ts = runner.warehouse_end()
    assert meta["mode"] == "catch_up" and made[0].started_at == meta["start_block"] == block + 1
    assert meta["start_ts"] == ts + 1 and meta["full_history_ts"] is None
    (start, end), = meta["catchup_spans"]
    assert start == meta["start_ts"] and end is not None  # it caught up


def test_first_run_killed_before_a_checkpoint_keeps_its_start(chain):
    run("k", stop_after=2)
    directory = config.live_dir() / "k"
    start = runner.read_meta(directory)["start_block"]
    (directory / "checkpoint.pkl").unlink()  # as if it died before saving
    _, source = run("k", head=END - 100)  # the chain has moved on since
    assert source.started_at == start == runner.read_meta(directory)["start_block"]


def test_an_error_is_recorded_and_the_half_batch_is_not_saved(chain):
    class Broken(FakeSource):
        def batches(self, start_block=None):
            yield from super().batches(start_block)
            yield TradeBatch(pa.Table.from_pylist([], schema=TRADE_SCHEMA), 1, 2, 3)

    with pytest.raises(Exception, match="expected a batch"):
        runner.run_live("e", source_factory=lambda stop: Broken(stop, last=S + 7 * HOUR),
                        min_free_gb=0, log=lambda m: None)
    directory = config.live_dir() / "e"
    meta = runner.read_meta(directory)
    assert meta["phase"] == "error" and "BlockOrderError" in meta["error"]
    assert not runner.is_locked(directory)


def test_lock_disk_and_replay_runs_are_refused(chain):
    directory = runner.run_dir("live")
    with runner.file_lock(directory / "run.lock", "run 'live'"):
        assert runner.is_locked(directory)
        with pytest.raises(runner.RunnerError, match="already running"):
            run()
    assert not runner.is_locked(directory)
    with pytest.raises(runner.RunnerError, match="GB free"):
        runner.run_live("live", source_factory=FakeSource, min_free_gb=1e9, log=print)
    with runner.replay_guard("demo", speed=60.0):
        assert runner.is_locked(runner.run_dir("demo"))
        assert runner.read_meta(runner.run_dir("demo"))["phase"] == "replaying"
    assert runner.read_meta(runner.run_dir("demo"))["phase"] == "finished"
    with pytest.raises(runner.RunnerError, match="is a replay"):
        run("demo")
    with pytest.raises(runner.RunnerError, match="bad run name"):
        run("../x")
    run("live", stop_after=1)
    with pytest.raises(runner.RunnerError, match="live data"), runner.replay_guard("live"):
        pass


def test_one_scored_order_in_ten_is_recorded(chain):
    run("r")
    import pyarrow.parquet as pq

    files = sorted((config.live_dir() / "r" / "record").glob("orders-*.parquet"))
    rows = pa.concat_tables([pq.read_table(f) for f in files])
    block, log = rows["block"].to_numpy(), rows["log_index"].to_numpy()
    assert rows.num_rows and ((block * 7919 + log) % runner.RECORD_EVERY == 0).all()
    state = sqlite3.connect(config.live_dir() / "r" / "live.db").execute(
        "SELECT counters FROM engine_state").fetchone()[0]
    assert rows.num_rows < json.loads(state)["orders_scored"] / 3


def test_a_large_batch_is_cut_on_the_block_grid():
    rows = chain_rows()
    low, high = rows[0]["block_number"] - 7, rows[-1]["block_number"] + 12
    batch = TradeBatch(pa.Table.from_pylist(rows, schema=TRADE_SCHEMA), low, high, high * 2 + 1)
    pieces = list(runner.split_batch(batch))
    assert pieces[0].from_block == low and pieces[-1].to_block == high
    assert all(a.to_block + 1 == b.from_block for a, b in zip(pieces, pieces[1:], strict=False))
    assert all(p.to_block - p.from_block < runner.ENGINE_BLOCKS for p in pieces)
    assert pa.concat_tables([p.trades for p in pieces]).equals(batch.trades)
    times = [p.to_ts for p in pieces]
    assert times == sorted(times) and times[-1] == batch.to_ts and times[0] == 0
    for p in pieces:
        assert all(p.from_block <= b <= p.to_block
                   for b in p.trades.column("block_number").to_pylist())


def test_gaps_and_node_errors_of_this_run_are_reported():
    class Client:
        stats = {"requests": 9, "errors": 2, "rate_limited": 1}
        errors = ["node: 429"]

    class Source:
        client = Client()
        late_gaps = [{"from": 1, "to": 9, "missing": []}, {"from": 100, "to": 109, "missing": []}]
        unaudited_ranges = [(200, 249), (5_000, 5_099)]

    got = runner.source_report(Source(), 100, 1_000)
    assert got["late_gaps"] == 1 and got["late_gap_ranges"] == [[100, 109]]
    assert (got["unaudited"], got["unaudited_blocks"]) == (1, 50)
    assert got["node"]["errors"] == 2 and got["node_errors"] == ["node: 429"]


def test_a_checkpoint_holds_the_rows_of_slices_not_their_parents():
    big = pa.Table.from_pylist(chain_rows() * 20, schema=TRADE_SCHEMA).combine_chunks()
    engine = Engine.__new__(Engine)
    engine.hour_tables = [big.slice(i, 2) for i in range(0, 100, 2)]
    saved = engine.__getstate__()["hour_tables"]
    assert pa.concat_tables(saved).equals(big.slice(0, 100))
    assert len(pickle.dumps(saved)) < len(pickle.dumps(big)) / 5
