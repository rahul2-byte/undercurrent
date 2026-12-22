"""The live engine on a small synthetic warehouse: parity with the batch code, alerts, unnamed
markets, independence from later trades and crash recovery. Never touches the real data
directory."""

from __future__ import annotations

import json
import sqlite3

import joblib
import numpy as np
import pyarrow as pa
import pyarrow.parquet as pq
import pytest
from conftest import _market, _trade, _write

from undercurrent import config
from undercurrent.live.engine import BlockOrderError, EngineConfig
from undercurrent.live.engine_meta import UNKNOWN, MarketMeta, WarehouseProvider
from undercurrent.live.engine_moves import PAYLOAD_FIELDS, MoveTracker
from undercurrent.live.engine_orders import Scorer, group_orders
from undercurrent.live.engine_run import run_replay
from undercurrent.live.engine_state import FILL, Market, Wallets, wallet_id, window_of
from undercurrent.live.engine_warm import open_warehouse
from undercurrent.live.replay import WarehouseReplay
from undercurrent.live.store import Store
from undercurrent.live.types import TradeBatch
from undercurrent.moves import core as moves_core
from undercurrent.moves import run as moves_run
from undercurrent.trades import core, stages
from undercurrent.warehouse.build import SHORT_HORIZON_SQL, build_warehouse, is_short_horizon

S = config.WINDOW_BOUNDS["recent_2026"][0] + 8 * 86400  # replay start
DAY, HOUR = 86400, 3600
END = S + 12 * HOUR
JUMP = S + 2 * HOUR
WASH_AT = S + 3 * HOUR + 600


def addr(n: int) -> str:
    return "0x" + f"{n:040x}"


def synthetic_trades(seed: int = 1) -> list[dict]:
    """Four markets: `up` jumps and stays, `back` jumps and returns, `wash` has two wallets
    passing the same tokens to and fro, `btc` is a short-horizon market (not analysed)."""
    rng = np.random.default_rng(seed)
    rows: list[dict] = []
    log = [0]

    def add(ts, mid, maker, taker, price, usd, direction="BUY", side="token1", tokens=None):
        log[0] += 1
        rows.append(_trade(int(ts), mid, addr(maker), addr(taker), side, float(price),
                           float(usd), float(tokens or usd / price), direction,
                           log_index=log[0]))

    for mid, level in (("up", 0.40), ("back", 0.30), ("wash", 0.50), ("btc", 0.50)):
        t = S - 4 * DAY
        while t < END:
            t += int(rng.integers(100, 300))
            price = level + rng.normal(0, 0.004)
            if mid == "up" and t >= JUMP:
                price += 0.30
            if mid == "back" and JUMP <= t < JUMP + HOUR:
                price += 0.35
            add(t, mid, int(rng.integers(1, 30)), int(rng.integers(30, 60)), price,
                rng.uniform(20, 150), "BUY" if rng.random() < 0.7 else "SELL")
    for i in range(12):  # wallets 901 and 902 round-trip YES tokens
        t = WASH_AT + i * 60
        add(t, "wash", 901, 902, 0.50, 200.0, "BUY", tokens=400.0)
        add(t + 20, "wash", 901, 902, 0.50, 200.0, "SELL", tokens=400.0)
    add(JUMP + 30, "up", 5, 777, 0.70, 9000.0)  # one large order by a new wallet
    for i in range(4):  # several fills of one order
        add(S + 5 * HOUR, "up", 10 + i, 778, 0.70 + 0.001 * i, 50.0)
    return sorted(rows, key=lambda r: (r["timestamp"], r["log_index"]))


def write_warehouse(data_dir, trades) -> None:
    markets = [_market(m, q, f"slug-{m}", f"ev-{m}", f"Event {m}") for m, q in (
        ("up", "Will it rise?"), ("back", "Will it rain?"), ("wash", "Who wins?"),
        ("btc", "Bitcoin Up or Down - 5 minutes"))]
    _write(data_dir / "raw" / "markets.parquet", markets)
    for p in (data_dir / "raw" / "trades").glob("part-*.parquet"):
        p.unlink()
    _write(data_dir / "raw" / "trades" / "part-00001.parquet", trades)
    build_warehouse()


class FakeModels:
    """Stands in for the saved trade models: orders of more than about $3,000 are 'unusual'."""

    def set_threads(self, n):
        pass

    def score_a(self, x):
        return np.where(x[:, 0] > 8.0, 1.0, 0.5).astype(np.float32)

    def raw_b(self, x):
        return np.full(len(x), 0.1, np.float32)

    def calibrate(self, raw, method="platt"):
        return raw


def params():
    return moves_core.MoveParams(min_trades=200, min_usd=10_000.0)


def replay(name, *, checkpoint_s=HOUR, **kw):
    cfg = EngineConfig(checkpoint_every_s=checkpoint_s, move_params=params(),
                       order_min_usd=1000.0, wash_min_usd=500.0)
    return run_replay(S, END, name, engine_config=cfg, min_free_gb=0, log=lambda m: None, **kw)


def alerts(name) -> list[tuple]:
    con = sqlite3.connect(config.live_dir() / name / "live.db")
    rows = con.execute("SELECT * FROM alerts ORDER BY id").fetchall()
    con.close()
    return rows


def by_type(name, kind):
    return [(r[0], r[2], r[3], r[4], r[6], json.loads(r[8])) for r in alerts(name) if r[1] == kind]


@pytest.fixture
def dataset(data_dir, monkeypatch):
    monkeypatch.setattr("undercurrent.moves.core.MoveParams", moves_core.MoveParams)
    path = config.models_dir() / "trade_models.joblib"
    path.parent.mkdir(parents=True, exist_ok=True)
    joblib.dump(FakeModels(), path)
    write_warehouse(data_dir, synthetic_trades())
    return data_dir


# --- parity with the batch code ---------------------------------------------------------------

def test_order_grouping_matches_the_warehouse_query(data_dir):
    rng = np.random.default_rng(0)
    trades = []
    for i in range(600):  # many fills of few takers in few blocks, both sides and directions
        t = S + int(rng.integers(0, 60))
        trades.append(_trade(t, "up", addr(int(rng.integers(1, 5))), addr(int(rng.integers(5, 9))),
                             "token1" if rng.random() < 0.6 else "token2",
                             float(rng.uniform(0.2, 0.8)), float(rng.uniform(1, 50)),
                             float(rng.uniform(1, 90)),
                             "BUY" if rng.random() < 0.5 else "SELL", log_index=i))
    write_warehouse(data_dir, trades)
    con = moves_run.open_reader()
    sql = stages.fetch_orders(con, [{"market_id": "up", "win": "recent_2026", "n": len(trades)}])
    f = con.execute("SELECT timestamp::BIGINT AS ts, block_number::BIGINT AS block, "
                    "log_index::BIGINT AS log, taker, yes_price, usd_amount, token_amount, "
                    "taker_direction = 'BUY' AS buys, nonusdc_side = 'token1' AS side1 "
                    "FROM trades_by_market").fetchnumpy()
    con.close()
    taker = np.array([wallet_id(a) for a in f["taker"]], np.uint64)
    ydir = np.where(f["buys"] == f["side1"], 1, -1)
    got = group_orders(np.zeros(len(taker), np.int64), f["block"], taker, ydir, f["ts"], f["log"],
                       f["yes_price"], f["usd_amount"], f["token_amount"], f["buys"])
    assert len(got["ts"]) == len(sql["ts"])
    for mine, theirs in (("block", "block"), ("ts", "ts"), ("first_log", "first_log"),
                         ("n_fills", "n_fills"), ("direction", "direction"), ("is_buy", "is_buy")):
        np.testing.assert_array_equal(got[mine], sql[theirs])
    for mine, theirs in (("usd", "usd"), ("vwap", "vwap"), ("last_price", "last_price")):
        np.testing.assert_allclose(got[mine], sql[theirs], rtol=1e-12)


def test_recent_only_features_equal_a_full_run():
    rng = np.random.default_rng(3)
    n = 900
    o = core.Orders(
        ts=np.cumsum(rng.integers(1, 600, n)), okey=np.arange(n), usd=rng.lognormal(4, 1, n),
        vwap=rng.uniform(0.1, 0.9, n), last_price=rng.uniform(0.1, 0.9, n),
        n_fills=rng.integers(1, 5, n), direction=rng.choice([-1, 1], n),
        is_buy=rng.random(n) < 0.5)
    full, part = core.market_features(o), core.market_features(o, first=850)
    for name, v in full.items():
        np.testing.assert_array_equal(v[850:], part[name][850:], err_msg=name)


def test_wallet_history_is_strictly_earlier():
    w = Wallets()
    w.seen(7, 100)
    assert w.order(7, 1, 10.0, 160) == (0, 0.0, 0, 0.0, 60)
    assert w.order(7, 2, 5.0, 200) == (1, 10.0, 1, 0.0, 100)
    w.compact()  # moving history into the arrays changes nothing
    assert w.order(7, 1, 1.0, 300) == (2, 15.0, 2, 10.0, 200)
    w.compact()
    assert w.order(7, 1, 1.0, 400) == (3, 16.0, 2, 11.0, 300)


def test_order_features_equal_the_batch_pipeline(dataset, tmp_path, monkeypatch):
    live, score = [], Scorer.score

    def keep(self, markets):
        res = score(self, markets)
        if res is not None:
            cols = {**res["cols"], "market_id": [m.mid for m in res["markets"]]}
            live.extend(dict(zip(cols, row, strict=True)) for row in zip(*cols.values(),
                                                                         strict=True))
        return res

    monkeypatch.setattr(Scorer, "score", keep)
    replay("feat", fresh=True)
    moves_run._write_parquet([], moves_run.MOVE_COLUMNS, config.table_path("moves"), ["market_id"])
    con = moves_run.open_reader()
    pairs = moves_run.universe(con, params())
    con.close()
    work = tmp_path / "work"
    (work / "spill").mkdir(parents=True)
    ids = [p["market_id"] for p in pairs]
    stages.wallet_bucket((0, 1, str(work), str(work / "spill"), ids))
    stages.market_chunk((0, pairs, str(work), str(work / "spill"), str(config.table_path("moves")),
                         stages.Splits()))
    stages.assemble_chunk((0, str(work), str(work / "spill")))
    batch = {(r["market_id"], r["block"], r["first_log"]): r
             for r in pq.read_table(work / "features-0000.parquet").to_pylist()}
    assert len(live) > 100
    for r in live:
        ref = batch[(r["market_id"], r["block"], r["log_index"])]
        for name in core.FEATURES_B:
            np.testing.assert_allclose(r[name], ref[name], rtol=2e-6, atol=1e-6,
                                       equal_nan=True, err_msg=f"{name} {r['market_id']}")


# --- alerts -----------------------------------------------------------------------------------

def test_alerts_from_the_synthetic_day(dataset):
    summary = replay("main", fresh=True)
    moves = by_type("main", "move")
    assert {m[1] for m in moves} == {"up", "back"}
    up = next(p for _, mid, _, _, _, p in moves if mid == "up")
    back = [p for _, mid, _, _, _, p in moves if mid == "back"]
    assert up["direction"] == "up" and up["kind"] == "information"
    assert [h[1] for h in up["history"]] == ["detected", "kind:information"]
    assert 0 < up["detection_delay_s"] < 900
    assert any(p["direction"] == "up" and p["kind"] == "reverted" for p in back)

    # the same start trade as the batch detector finds on the whole series
    con = moves_run.open_reader()
    trades = moves_run.load_trades(con, [{"market_id": "up", "win": "recent_2026"}])[0]
    con.close()
    batch = [m for m in moves_core.detect(trades, params()) if m["start_ts"] >= S]
    assert [(m["start_block"], m["start_log_index"]) for m in batch] == [
        (up["start_block"], up["start_log_index"])]

    orders = by_type("main", "order")
    assert [(o[1], o[5]["usd"]) for o in orders] == [("up", 9000.0)]
    assert orders[0][5]["taker"] == addr(777)
    assert "first order" in " ".join(orders[0][5]["reasons"])

    wash = by_type("main", "wash")
    assert len(wash) == 1 and wash[0][1] == "wash"
    assert sorted(wash[0][5]["wallets"]) == [addr(901), addr(902)]
    assert wash[0][5]["usd"] == pytest.approx(4800.0, rel=0.01)
    assert summary["alerts"] == {"move": len(moves), "order": 1, "wash": 1}

    con = sqlite3.connect(config.live_dir() / "main" / "live.db")
    assert con.execute("SELECT last_ts FROM engine_state").fetchone()[0] == END
    assert con.execute("SELECT sum(fills) FROM health").fetchone()[0] == summary["fills"]
    con.close()
    hours = sorted((config.live_dir() / "main" / "trades").glob("*.parquet"))
    assert sum(pq.read_table(p).num_rows for p in hours) == summary["fills"]


def test_window_names():
    assert window_of(S) == "recent_2026"
    assert window_of(config.WINDOW_BOUNDS["recent_2026"][1] + 5) == "recent_2026"
    assert window_of(config.WINDOW_BOUNDS["election_2024"][0]) == "election_2024"


def test_a_move_that_grows_stays_one_alert():
    """The detector may join a later swing to an earlier move: same candidate window, one alert."""
    tracker = MoveTracker(params())
    market = Market(0, "m", True, None, "Q?")

    def move(start, end, g0, g1, delta=10.0):
        return {**dict.fromkeys(PAYLOAD_FIELDS, 0), "direction": "up", "start_ts": start,
                "end_ts": end, "start_block": start, "start_log_index": 1, "p_before": 0.4,
                "p_end": 0.5, "delta_pp": delta, "group_start_ts": g0, "group_end_ts": g1}


    tracker.reconcile(market, [move(1000, 1100, 700, 1200)], 1200, 1200)
    tracker.reconcile(market, [move(5000, 5100, 700, 5160, 30.0)], 5160, 5160)
    [row] = tracker.drain()
    assert row["created_ts"] == 1200 and row["event_ts"] == 5000 and row["status"] == "open"
    assert row["payload"]["restarted"] and row["payload"]["at_creation"]["start_ts"] == 1000
    # a separate window (more than the merge gap later) is another move
    tracker.reconcile(market, [move(5000, 5100, 700, 5160, 30.0),
                               move(9000, 9100, 8700, 9160)], 9160, 9160)
    assert len(tracker.records["m"]) == 2


def plain_move(start, g0, g1, delta=10.0):
    return {**dict.fromkeys(PAYLOAD_FIELDS, 0), "direction": "up", "start_ts": start,
            "end_ts": start + 100, "start_block": start, "start_log_index": 1, "p_before": 0.4,
            "p_end": 0.5, "delta_pp": delta, "group_start_ts": g0, "group_end_ts": g1}


def test_the_same_start_trade_is_the_same_move():
    """Another candidate window can refine to the same start: no second record, no lost row."""
    tracker = MoveTracker(params())
    market = Market(0, "m", True, None, None)
    tracker.reconcile(market, [plain_move(1000, 700, 1200)], 1200, 1200)
    tracker.reconcile(market, [plain_move(1000, 3000, 3600, 12.0)], 3600, 3600)
    assert len(tracker.records["m"]) == 1 and tracker.records["m"][0]["status"] == "open"
    # both windows are remembered, so the earlier one still belongs to this move
    tracker.reconcile(market, [plain_move(900, 800, 1300)], 3660, 3660)
    assert len(tracker.records["m"]) == 1


def test_a_later_swing_of_a_move_known_at_the_start_is_announced():
    tracker = MoveTracker(params())
    market = Market(0, "m", True, None, None)
    tracker.reconcile(market, [plain_move(1000, 700, 1200)], 1200, 1200, silent=True)
    assert tracker.drain() == []
    tracker.reconcile(market, [plain_move(5000, 700, 5160, 30.0)], 5160, 5160)
    [row] = tracker.drain()
    assert row["created_ts"] == 5160 and row["event_ts"] == 5000

    # the same when the detector had dropped the silent move in between
    tracker = MoveTracker(params())
    tracker.reconcile(market, [plain_move(1000, 700, 1200)], 1200, 1200, silent=True)
    tracker.reconcile(market, [], 1260, 1260)
    tracker.reconcile(market, [plain_move(5000, 700, 5160, 30.0)], 5160, 5160)
    [row] = tracker.drain()
    assert row["status"] == "open" and row["event_ts"] == 5000


def test_a_candidate_confirmed_by_later_volume_is_not_missed():
    """The detector wants $50 at the new level: trades that bring it need not be candidates."""
    rows = [(t, 0.50, 100.0) for t in range(600_000 - 4 * DAY, 600_000, 300)]
    jump = [(600_000 + i, 0.565, 5.0) for i in (1, 2, 3)]  # a candidate with $15 behind it
    later = [(600_000 + 600 + i, 0.54, 100.0) for i in (1, 2, 3)]  # under 5 points: no candidate

    def fills(part, first):
        out = np.zeros(len(part), FILL)
        for i, (t, p, usd) in enumerate(part):
            out[i] = (t, first + i, 1, p, usd, usd / p, 1, 2)
        return out

    tracker = MoveTracker(params())
    market = Market(0, "m", True, None, None)
    market.add_fills(fills(rows + jump, 0))
    market.screen_from = 600_000
    tracker.step(market, 600_060, 600_060)
    assert tracker.drain() == []
    market.add_fills(fills(later, 10_000))
    market.screen_from = 600_600
    assert tracker.screen(market, 600_660) == []
    tracker.step(market, 600_660, 600_660)
    [row] = tracker.drain()
    assert row["created_ts"] == 600_660 and row["event_ts"] == 600_001


# --- the lifecycle of a judged or withdrawn move ----------------------------------------------

def judged_tracker():
    """A tracker whose detector returns whatever is in `shown`."""
    tracker = MoveTracker(params())
    market = Market(0, "m", True, None, None)
    market.add_fills(np.zeros(1, FILL))
    shown = [plain_move(1000, 700, 1200)]  # ends at 1100
    tracker.detect = lambda m, cutoff: [
        {**x, "kind": "information", "retained": 1.0, "p_1h": 0.5, "p_6h": 0.5} for x in shown]

    def at(t):
        tracker.reconcile(market, tracker.detect(market, t), t, t)
        return tracker.drain()

    return tracker, market, shown, at


def test_a_judged_move_is_not_reopened_by_the_same_trades():
    """Days later the detector, with less history, can end an old move at another minute. That is
    not the move going on (it once reopened an alert 3.4 days after its start)."""
    tracker, market, shown, at = judged_tracker()
    at(1200)
    tracker.run_due({"m": market}, 1100 + 6 * HOUR, 1100 + 6 * HOUR)
    [row] = tracker.drain()
    assert row["status"] == "final"
    shown[0] = {**shown[0], "end_ts": 1090}
    assert at(2 * DAY) == []
    shown[0] = {**shown[0], "end_ts": 1150, "group_start_ts": 100}
    assert at(3 * DAY) == []
    assert tracker.records["m"][0]["status"] == "final"
    shown[0] = {**shown[0], "end_ts": 3 * DAY + 60}  # trades after the judgement
    [row] = at(3 * DAY + 120)
    assert row["status"] == "open" and row["payload"]["kind"] == "pending"


def test_a_long_withdrawn_move_needs_new_trades_to_come_back():
    tracker, _, shown, at = judged_tracker()
    move = shown[0]
    at(1200)
    shown.clear()
    assert at(1260)[0]["status"] == "withdrawn"
    shown.append(move)
    assert at(1320)[0]["status"] == "open"  # straight back: the newest minutes decided it
    shown.clear()
    at(1380)
    shown.append(move)
    assert at(1380 + HOUR) == []  # nothing new has traded
    shown[0] = {**move, "end_ts": 1380 + HOUR}
    [row] = at(1440 + HOUR)
    assert row["status"] == "open" and row["id"].startswith("move:m:")


# --- market metadata --------------------------------------------------------------------------

def test_the_short_horizon_rule_is_one_rule(data_dir):
    import duckdb

    for q in ("Bitcoin Up or Down - 5 minutes", "BTC UP OR DOWN?", "Will it rise?", "", None):
        sql = duckdb.execute(f"SELECT {SHORT_HORIZON_SQL} FROM (SELECT ? AS question) m", [q])
        assert sql.fetchall()[0][0] == is_short_horizon(q), q


def test_warehouse_metadata_modes(dataset):
    with open_warehouse(config.warehouse_path()) as con:
        chain = WarehouseProvider(con).lookup(["up", "btc", "new"])
        full = WarehouseProvider(con, "warehouse").lookup(["up"])
    assert chain["up"].focus is True and chain["btc"].focus is False and chain["new"] == UNKNOWN
    assert chain["up"].end_ts is None and full["up"].end_ts is not None


NAMED = MarketMeta(True, None, "Late name?")


class LateNames:
    """Knows every market except `mid`, whose answer arrives at `at` (never if None)."""

    def __init__(self, mid, at, answer=NAMED):
        self.mid, self.at, self.answer, self.now = mid, at, answer, 0

    def lookup(self, ids):
        known = {m: MarketMeta(m != "btc", None, f"Question {m}") for m in ids}
        if self.mid in known:
            late = self.at is not None and self.now >= self.at
            known[self.mid] = self.answer if late else UNKNOWN
        return known


def run_late(name, provider):
    replay(name, fresh=True, provider=provider,
           on_minute=lambda t: setattr(provider, "now", t))
    return [r for r in alerts(name) if r[2] == provider.mid]


def test_a_name_that_arrives_soon_releases_the_held_alerts(dataset):
    provider = LateNames("up", JUMP + 900)
    rows = run_late("soon", provider)
    assert {r[1] for r in rows} == {"move", "order"}
    for r in rows:
        payload = json.loads(r[8])
        assert r[3] >= JUMP + 900 and payload["detected_ts"] < r[3]  # shown once named
        assert payload["question"] == "Late name?" and "unnamed" not in payload


def test_a_name_that_never_arrives_shows_the_alerts_as_unnamed(dataset):
    rows = run_late("never", LateNames("up", None))
    assert rows
    for r in rows:
        payload = json.loads(r[8])
        assert payload["unnamed"] and payload["question"] is None
        assert r[3] - payload["detected_ts"] >= 30 * 60


def test_a_name_that_arrives_after_the_timeout_replaces_the_flag(dataset):
    rows = run_late("after", LateNames("up", JUMP + 3 * HOUR))
    assert rows
    for r in rows:
        payload = json.loads(r[8])
        assert r[3] < JUMP + 3 * HOUR and "unnamed" not in payload
        assert payload["question"] == "Late name?"


@pytest.mark.parametrize("at", [JUMP + 600, JUMP + 3 * HOUR])
def test_a_market_that_turns_out_short_horizon_is_not_shown(dataset, at):
    rows = run_late(f"short{at}", LateNames("up", at, MarketMeta(False, None, "Up or Down")))
    if at < JUMP + 30 * 60:
        assert rows == []  # still held when the answer came
    else:
        assert rows and {r[6] for r in rows} == {"withdrawn"}  # shown unnamed, then taken back
        assert all("short-horizon" in json.loads(r[8])["withdrawn_reason"] for r in rows)


def test_an_unnamed_wash_market_is_held_too(dataset):
    rows = run_late("washlate", LateNames("wash", WASH_AT + 3600))
    assert [r[1] for r in rows] == ["wash"]
    assert json.loads(rows[0][8])["question"] == "Late name?"


# --- later trades change nothing earlier ------------------------------------------------------

@pytest.mark.parametrize("cut", [JUMP + 420, WASH_AT + 3600, S + 9 * HOUR])
def test_later_trades_change_nothing_earlier(dataset, cut):
    """Two warehouses that differ only after `cut` give the same alerts until then."""

    def run_until_cut(name):
        seen: list = [[]]

        def snapshot(_):
            con = sqlite3.connect(config.live_dir() / name / "live.db")
            if con.execute("SELECT last_ts FROM engine_state").fetchone()[0] < cut:
                seen[0] = con.execute("SELECT * FROM alerts ORDER BY id").fetchall()
            con.close()

        replay(name, fresh=True, on_minute=snapshot)
        return seen[0]

    before = run_until_cut("a")
    changed = []
    for i, r in enumerate(synthetic_trades()):
        if r["timestamp"] >= cut:
            if i % 3 == 0:
                continue
            r = {**r, "price": 1 - r["price"], "usd_amount": r["usd_amount"] * 7}
        changed.append(r)
    write_warehouse(dataset, changed)
    after = run_until_cut("b")
    assert before == after
    def created(name):  # what was said when each alert was raised; later updates may differ
        return [(r[0], r[3], p.get("at_creation") or p.get("unusual_score"))
                for r in alerts(name) if r[3] < cut and (p := json.loads(r[8]))]

    assert created("a") == created("b")
    if cut > JUMP + 600:
        assert before  # the comparison is not empty


# --- crash recovery ---------------------------------------------------------------------------

class Crash(Exception):
    pass


def crashing_after(n):
    def wrap(source):
        class Wrapped:
            def batches(self, start_block=None):
                for i, batch in enumerate(source.batches(start_block)):
                    if i == n:
                        raise Crash
                    yield batch

        return Wrapped()

    return wrap


@pytest.mark.parametrize("fraction", [0.05, 0.45, 0.8])
def test_kill_and_resume_gives_the_same_alerts(dataset, fraction):
    summary = replay("whole", fresh=True)
    with pytest.raises(Crash):
        replay("broken", fresh=True, wrap_source=crashing_after(int(summary["batches"] * fraction)))
    resumed = replay("broken")
    assert resumed["resumed"] == (fraction > 0.1)  # early crash: no checkpoint yet, start over
    assert alerts("broken") == alerts("whole")

    def trades(name):
        t = pa.concat_tables([pq.read_table(p) for p in sorted(
            (config.live_dir() / name / "trades").glob("*.parquet"))])
        return sorted(zip(t["block_number"].to_pylist(), t["log_index"].to_pylist(),
                          strict=True))

    assert trades("broken") == trades("whole")


def killed_at(monkeypatch, method, when, nth, only=None):
    """Make the `nth` call of a Store method die there: the database connection is dropped
    without a commit, as when the process is killed."""
    real, calls = getattr(Store, method), []

    def dying(self, *args):
        if only is None or args[-1].suffix == only:
            calls.append(1)
        if len(calls) != nth or (only and args[-1].suffix != only):
            return real(self, *args)
        if when == "after":
            real(self, *args)
        self.db.close()
        raise Crash

    monkeypatch.setattr(Store, method, dying)


def stored_trades(name):
    t = pa.concat_tables([pq.read_table(p) for p in sorted(
        (config.live_dir() / name / "trades").glob("*.parquet"))])
    return sorted(zip(t["block_number"].to_pylist(), t["log_index"].to_pylist(), strict=True))


# Every boundary of an hour close: parquet written, renamed, pruned, committed, checkpoint
# written, renamed. `_replace` is the rename of either file.
CRASH_POINTS = [
    ("write_trades", "before", None), ("_replace", "before", ".parquet"),
    ("_replace", "after", ".parquet"), ("prune", "after", None),
    ("save_checkpoint", "before", None), ("_replace", "before", ".pkl"),
    ("_replace", "after", ".pkl"),
]


@pytest.mark.parametrize("method,when,only", CRASH_POINTS)
def test_a_kill_between_two_writes_loses_and_repeats_nothing(dataset, monkeypatch, method,
                                                             when, only):
    replay("whole", fresh=True, retention_h=3)
    for nth in (1, 5):  # before the first checkpoint, and with one behind
        with monkeypatch.context() as patch:
            killed_at(patch, method, when, nth, only)
            with pytest.raises(Crash):
                replay("broken", fresh=True, retention_h=3)
        replay("broken", retention_h=3)
        assert alerts("broken") == alerts("whole")
        assert stored_trades("broken") == stored_trades("whole")
    assert len({b for b, _ in stored_trades("whole")}) > 0
    assert len(list((config.live_dir() / "whole" / "trades").glob("*.parquet"))) <= 5  # pruned


# --- the engine says where a source starts ----------------------------------------------------

class OwnFileSource:
    """Like a chain follower with a resume file of its own, saved once the engine has taken a
    batch. That file runs ahead of the engine's checkpoint."""

    def __init__(self, inner, file: dict, obeys: bool = True, kill_at: int | None = None):
        self.inner, self.file, self.obeys, self.kill_at = inner, file, obeys, kill_at

    def batches(self, start_block=None):
        self.file.setdefault("asked", []).append(start_block)
        start = start_block if self.obeys else self.file.get("next", start_block)
        for i, batch in enumerate(self.inner.batches(start)):
            if i == self.kill_at:
                raise Crash
            yield batch
            self.file["next"] = batch.to_block + 1


def with_own_file(file, **kw):
    return lambda source: OwnFileSource(source, file, **kw)


def killed_after_a_checkpoint(name, file):
    """Run until well past a checkpoint, die, and return the checkpoint's last block."""
    batches = replay("whole", fresh=True)["batches"]
    with pytest.raises(Crash):
        replay(name, fresh=True, wrap_source=with_own_file(file, kill_at=int(batches * 0.45)))
    store = Store(name, min_free_gb=0)
    durable = store.load_checkpoint().last_block
    store.close()
    assert file["next"] > durable + 1  # the source's own file is further on
    return durable


def test_the_engine_restarts_the_source_after_its_own_last_durable_block(dataset):
    file: dict = {}
    durable = killed_after_a_checkpoint("driven", file)
    replay("driven", wrap_source=with_own_file(file))
    assert file["asked"] == [WarehouseReplay(S, END).first_block, durable + 1]
    assert alerts("driven") == alerts("whole")


def test_a_source_that_resumes_from_its_own_file_is_refused(dataset):
    file: dict = {}
    killed_after_a_checkpoint("stubborn", file)
    with pytest.raises(BlockOrderError, match="expected a batch from block"):
        replay("stubborn", wrap_source=with_own_file(file, obeys=False))


def outside(batch):
    return TradeBatch(batch.trades, batch.from_block, batch.from_block, batch.to_ts)


@pytest.mark.parametrize("fault", [
    lambda b: [b, b],  # the same blocks twice
    lambda b: [],  # blocks skipped
    lambda b: [TradeBatch(b.trades, b.from_block - 1, b.to_block, b.to_ts)],  # overlap
    lambda b: [outside(b)],  # fills beyond the blocks the batch claims
])
def test_a_batch_that_overlaps_or_skips_blocks_is_refused(dataset, fault):
    def wrap(source):
        class Faulty:
            def batches(self, start_block=None):
                broken = False
                for i, batch in enumerate(source.batches(start_block)):
                    blocks = batch.trades.column("block_number").to_pylist()
                    if i > 20 and not broken and len(set(blocks)) > 1:
                        broken = True
                        yield from fault(batch)
                    else:
                        yield batch

        return Faulty()

    with pytest.raises(BlockOrderError):
        replay("faulty", fresh=True, wrap_source=wrap)


def test_another_start_time_is_refused(dataset):
    replay("one", fresh=True)
    cfg = EngineConfig(move_params=params())
    with pytest.raises(RuntimeError, match="another time"):
        run_replay(S + HOUR, END, "one", engine_config=cfg, min_free_gb=0, log=lambda m: None)
    with pytest.raises(RuntimeError, match="metadata"):
        run_replay(S, END, "one", engine_config=cfg, min_free_gb=0, log=lambda m: None,
                   metadata="warehouse")
