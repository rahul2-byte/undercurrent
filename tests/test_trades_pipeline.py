"""Trade anomaly pipeline on a fixture warehouse: order grouping, wallet history and its
no-lookahead property, and an end-to-end run of `score_trades`. Never touches the real data dir."""

from __future__ import annotations

import json

import numpy as np
import pyarrow as pa
import pyarrow.parquet as pq
import pytest
from conftest import _market, _trade, _write

from undercurrent import config
from undercurrent.moves import run as moves_run
from undercurrent.moves.core import MoveParams
from undercurrent.trades import core, stages
from undercurrent.trades import run as trades_run
from undercurrent.trades.stages import Splits
from undercurrent.warehouse.build import build_warehouse

E0 = config.WINDOW_BOUNDS["election_2024"][0] + 5 * 86400
R0 = config.WINDOW_BOUNDS["recent_2026"][0]
DAY = 86400


def raw_dataset(data_dir, trades, markets):
    _write(data_dir / "raw" / "markets.parquet", markets)
    half = len(trades) // 2
    for p in (data_dir / "raw" / "trades").glob("part-*.parquet"):
        p.unlink()
    _write(data_dir / "raw" / "trades" / "part-00001.parquet", trades[:half])
    _write(data_dir / "raw" / "trades" / "part-00002.parquet", trades[half:])


def market(mid, question="Will it happen?"):
    return _market(mid, question, f"slug-{mid}", f"ev-{mid}", f"Event {mid}")


def fills(ts, mid, taker, side, direction, prices, usd_each, first_log=1):
    """One taker order made of several fills (same ts and block, increasing log index)."""
    return [_trade(ts, mid, f"0xmaker{i}", taker, side, p, usd_each, usd_each / p, direction,
                   log_index=first_log + i)
            for i, p in enumerate(prices)]


# --- order grouping ---------------------------------------------------------------------------

@pytest.fixture
def grouping_dataset(data_dir):
    t = E0
    trades = [
        # order 1: T1 buys YES sweeping three levels ...
        *fills(t, "g1", "0xT1", "token1", "BUY", [0.40, 0.42, 0.45], 10.0, first_log=1),
        # ... and in the same block sells NO (also pushes YES up): the same order, one more fill
        *fills(t, "g1", "0xT1", "token2", "SELL", [0.55], 10.0, first_log=4),
        # a different taker in the same block selling YES: its own order, direction -1
        *fills(t, "g1", "0xT2", "token1", "SELL", [0.45], 20.0, first_log=5),
        # T1 buying NO in the same block (direction -1): its own order
        *fills(t, "g1", "0xT1", "token2", "BUY", [0.50], 5.0, first_log=6),
        # T1 again in a later block: its own order
        *fills(t + 600, "g1", "0xT1", "token1", "BUY", [0.46], 7.0, first_log=1),
    ]
    raw_dataset(data_dir, trades, [market("g1")])
    return build_warehouse()


def test_fills_group_into_orders(grouping_dataset):
    pairs = [{"market_id": "g1", "win": "election_2024", "n": 8}]  # 4 + 1 + 1 + 1 + 1 fills
    con = moves_run.open_reader()
    o = stages.fetch_orders(con, pairs)
    wh = con.execute(
        "SELECT log_index, yes_price FROM trades_by_market WHERE market_id = 'g1' "
        "AND timestamp = ? ORDER BY log_index", [E0]).fetchall()
    con.close()
    assert len(o["ts"]) == 4
    assert sorted(o["n_fills"]) == [1, 1, 1, 4]
    big = int(np.argmax(o["n_fills"]))
    assert o["n_fills"][big] == 4 and o["direction"][big] == 1
    assert o["usd"][big] == pytest.approx(40.0)
    assert o["first_log"][big] == 1
    yes = {li: p for li, p in wh}
    tok = {1: 10 / 0.40, 2: 10 / 0.42, 3: 10 / 0.45, 4: 10 / 0.55}
    expect_vwap = sum(yes[k] * tok[k] for k in tok) / sum(tok.values())
    assert o["vwap"][big] == pytest.approx(expect_vwap)
    assert o["last_price"][big] == pytest.approx(yes[4])  # YES price of the last fill (sold NO)
    assert yes[4] == pytest.approx(0.45)
    # the buy-NO order and the sell-YES order are separate and pushed YES down
    assert sorted(o["direction"]) == [-1, -1, 1, 1]
    # sorted by chain order
    keys = (o["block"] << 20) + o["first_log"]
    assert list(keys) == sorted(keys)


# --- wallet history ---------------------------------------------------------------------------

def wallet_rows(work, n_buckets=1):
    tabs = [pq.read_table(work / f"wallets-{b:03d}.parquet") for b in range(n_buckets)]
    t = pa.concat_tables(tabs)
    return {int(k): r for k, r in zip(t.column("okey").to_pylist(), t.to_pylist(), strict=True)}


def okey_of(ts, log_index=1):
    return ((ts // 2) << 20) + log_index


@pytest.fixture
def wallet_dataset(data_dir):
    w = "0xW"
    base = E0
    trades = [
        # W is first seen as a MAKER in a market that is not analysed (non-focus Up/Down market)
        _trade(base - 7200, "u1", w, "0xother", "token1", 0.5, 30.0, 60.0),
        # then three taker orders: market a, market a, market b
        *fills(base, "a1", w, "token1", "BUY", [0.40], 100.0),
        *fills(base + 1000, "a1", w, "token1", "BUY", [0.41], 50.0),
        *fills(base + 2000, "b1", w, "token2", "BUY", [0.60], 25.0),
        # someone else's orders must not count for W
        *fills(base + 500, "a1", "0xV", "token1", "BUY", [0.40], 999.0),
    ]
    mk = [market("a1"), market("b1"),
          _market("u1", "Bitcoin Up or Down - 5 AM", "btc-updown-5m-1", "btc-updown-5m-1",
                  "Bitcoin Up or Down", a1="Up", a2="Down")]
    raw_dataset(data_dir, trades, mk)
    build_warehouse()
    return data_dir


def test_wallet_history_values(wallet_dataset, tmp_path):
    work = tmp_path / "work"
    work.mkdir()
    stages.wallet_bucket((0, 1, str(work), str(tmp_path / "spill"), ["a1", "b1"]))
    rows = wallet_rows(work)
    base = E0
    r1, r2, r3 = (rows[okey_of(base + d)] for d in (0, 1000, 2000))
    assert (r1["prior_orders"], r2["prior_orders"], r3["prior_orders"]) == (0, 1, 2)
    assert r1["prior_usd"] == 0 and r2["prior_usd"] == pytest.approx(100.0)
    assert r3["prior_usd"] == pytest.approx(150.0)
    assert (r1["prior_markets"], r2["prior_markets"], r3["prior_markets"]) == (0, 1, 1)
    assert (r1["prior_usd_mkt"], r2["prior_usd_mkt"], r3["prior_usd_mkt"]) == (0, 100.0, 0)
    # age counts the earlier appearance as maker in the non-analysed market: 7200 s before base
    assert r1["age_s"] == pytest.approx(7200.0)
    assert r3["age_s"] == pytest.approx(9200.0)
    assert rows[okey_of(base + 500)]["prior_orders"] == 0  # V's own history, not W's
    assert len(rows) == 4  # only orders of the analysed markets are written


def test_wallet_history_ignores_the_future(wallet_dataset, tmp_path):
    """Adding later activity (and changing the amounts of later orders) leaves every earlier
    wallet feature exactly as it was."""
    base = E0
    first = tmp_path / "w1"
    first.mkdir()
    stages.wallet_bucket((0, 1, str(first), str(tmp_path / "s1"), ["a1", "b1"]))
    before = wallet_rows(first)

    later = [
        *fills(base + 3000, "a1", "0xW", "token1", "BUY", [0.5], 777.0),
        *fills(base + 4000, "b1", "0xW", "token1", "SELL", [0.5], 1.0),
        _trade(base + 5000, "b1", "0xW", "0xnew", "token1", 0.5, 5.0, 10.0),
    ]
    # rebuild the raw data with the extra later trades
    old = [r for p in sorted((wallet_dataset / "raw" / "trades").glob("part-*.parquet"))
           for r in pq.read_table(p).to_pylist()]
    raw_dataset(wallet_dataset, old + later, pq.read_table(
        wallet_dataset / "raw" / "markets.parquet").to_pylist())
    build_warehouse()
    second = tmp_path / "w2"
    second.mkdir()
    stages.wallet_bucket((0, 1, str(second), str(tmp_path / "s2"), ["a1", "b1"]))
    after = wallet_rows(second)
    assert len(after) == len(before) + 3  # W twice, plus 0xnew trading against W
    for k, r in before.items():
        assert after[k] == r, f"order {k} changed when later trades were added"


# --- end to end -------------------------------------------------------------------------------

def e2e_data(data_dir):
    rng = np.random.default_rng(7)
    wallets = [f"0xw{i:02d}" for i in range(40)]
    trades, orders_by_market = [], {}
    spec = [("e1", E0, 1500, 400), ("r1", R0 + 3 * DAY, 2400, 1700), ("r2", R0 + 5 * DAY, 1200,
                                                                      3300)]
    for mid, start, n, step in spec:
        ts, price, k = start, 0.5, 0
        orders_by_market[mid] = []
        for _ in range(n):
            ts += int(step * rng.uniform(0.5, 1.5)) + 2
            price = float(np.clip(price + rng.normal(0, 0.01), 0.08, 0.92))
            taker = wallets[int(rng.integers(0, len(wallets)))]
            side, direction = [("token1", "BUY"), ("token1", "SELL"), ("token2", "BUY"),
                               ("token2", "SELL")][int(rng.integers(0, 4))]
            n_f = int(rng.choice([1, 1, 1, 2, 4]))
            usd = float(np.exp(rng.normal(3.5, 1.0)))
            p_tok = price if side == "token1" else 1 - price
            # (block, log_index) is unique on chain, so give each market its own log indexes
            trades += fills(ts, mid, taker, side, direction, [p_tok] * n_f, usd / n_f,
                            first_log=1 + 100 * [s[0] for s in spec].index(mid))
            orders_by_market[mid].append(ts)
            k += 1
    moves = []

    def add_move(mid, ts_start, up, kind="information", length=900):
        moves.append({
            "move_id": f"m{len(moves):015d}", "market_id": mid,
            "window": "recent_2026" if mid != "e1" else "election_2024",
            "direction": "up" if up else "down", "kind": kind, "start_ts": ts_start,
            "start_block": ts_start // 2,
            "start_log_index": 1 + 100 * ["e1", "r1", "r2"].index(mid),
            "end_ts": ts_start + length,
            "p_before": 0.5, "p_end": 0.6, "delta_pp": 10.0, "delta_logit": 0.4, "z": 8.0,
            "horizon_min": 30, "usd_volume": 500.0, "n_trades": 20, "n_wallets": 5,
            "p_1h": 0.6, "p_6h": 0.6, "p_6h_observed": True, "retained": 1.0,
            "start_method": "band"})

    for mid in ("r1", "r2"):
        tss = orders_by_market[mid]
        for i in range(60, len(tss) - 5, 90):  # a move starting at every ~90th order
            kind = "reverted" if (i // 90) % 5 == 4 else "information"
            add_move(mid, tss[i], up=(i // 90) % 2 == 0, kind=kind)
    for i in range(60, len(orders_by_market["e1"]) - 5, 120):
        add_move("e1", orders_by_market["e1"][i], up=True)
    return trades, moves, orders_by_market


@pytest.fixture
def e2e(data_dir, monkeypatch):
    trades, moves, orders = e2e_data(data_dir)
    mk = [market("e1", "Will Alice win the 2024 election?"), market("r1"), market("r2")]
    raw_dataset(data_dir, trades, mk)
    build_warehouse()
    path = config.table_path("moves")
    path.parent.mkdir(parents=True, exist_ok=True)
    pq.write_table(pa.Table.from_pylist(moves, schema=pa.schema(moves_run.MOVE_COLUMNS)), path)
    monkeypatch.setattr(trades_run, "MIN_FREE_GB", 0)
    return trades, moves, orders


def test_score_trades_end_to_end(e2e):
    trades, moves, orders = e2e
    wh_before = config.warehouse_path().stat().st_mtime_ns
    splits = Splits(val_start=R0 + 30 * DAY, test_start=R0 + 45 * DAY)
    logs = []
    summary = trades_run.score_trades(
        workers=1, prm=MoveParams(min_trades=3, min_usd=100.0), splits=splits, n_buckets=2,
        log=logs.append)

    # every order is scored: count orders independently from the raw fills
    seen = set()
    for r in trades:
        ydir = 1 if (r["taker_direction"] == "BUY") == (r["nonusdc_side"] == "token1") else -1
        seen.add((r["market_id"], r["block_number"], r["taker"], ydir))
    t = pq.read_table(config.table_path("trade_scores"))
    assert t.num_rows == len(seen) == summary["orders"]
    assert summary["orders_without_wallet_history"] == 0
    assert t.column_names == [f.name for f in trades_run.SCORES_SCHEMA]
    assert set(t.column("split").to_pylist()) == {"train", "embargo", "val", "test"}
    sa, pb = t.column("score_a").to_numpy(), t.column("prob_b").to_numpy()
    assert 0 <= sa.min() and sa.max() <= 1 and 0 <= pb.min() and pb.max() <= 1
    keys = list(zip(t.column("market_id").to_pylist(), t.column("block_number").to_pylist(),
                    t.column("log_index").to_pylist(), strict=True))
    assert len(set(keys)) == t.num_rows
    assert keys == sorted(keys)  # sorted by market, then chain order
    label = t.column("label").to_pylist()
    split = t.column("split").to_pylist()
    pos = {s: sum(1 for lab, sp in zip(label, split, strict=True) if lab == 1 and sp == s)
           for s in ("train", "val", "test")}
    assert pos["train"] > 20 and pos["val"] > 5 and pos["test"] > 0
    assert label.count(None) > 0  # orders inside moves are undefined
    # embargo: no labelled train/val/test order is closer than 6 h to the next split
    ts = np.array(t.column("ts").to_pylist())
    win = np.array(t.column("window").to_pylist())
    sp = np.array(split)
    assert ts[(sp == "train") & (win == "recent_2026")].max() < splits.val_start - 6 * 3600
    assert ts[sp == "val"].min() >= splits.val_start
    assert ts[sp == "val"].max() < splits.test_start - 6 * 3600
    assert ts[sp == "test"].min() >= splits.test_start
    assert (sp[win == "election_2024"] == "train").all()

    ev = json.loads(config.eval_path("trade_anomaly_eval").read_text())
    m = ev["test"]["metrics"]
    for k in ("model_b", "model_a", "big_trade_rule", "market_state_only", "base_rate"):
        assert 0 <= m[k]["pr_auc"]["value"] <= 1
    assert m["model_b"]["pr_auc"]["ci_low"] <= m["model_b"]["pr_auc"]["value"] \
        <= m["model_b"]["pr_auc"]["ci_high"]
    assert ev["test"]["calibration"]["platt"]["bins"]
    assert len(ev["test"]["permutation_importance"]) == len(core.FEATURES_B)
    assert ev["case_studies"]["election_2024"]["market"]["id"] == "e1"
    assert len(ev["case_studies"]["test_top_model_b"]) == 10
    assert "insider" not in json.dumps(ev).lower()

    assert (config.models_dir() / "trade_models.joblib").exists()
    assert not (config.derived_dir() / "trade_work").exists()  # intermediates removed
    assert config.warehouse_path().stat().st_mtime_ns == wh_before


def test_disk_guard_refuses_to_start(e2e, monkeypatch):
    monkeypatch.setattr(trades_run, "MIN_FREE_GB", 10**9)
    with pytest.raises(RuntimeError, match="free"):
        trades_run.score_trades(workers=1, log=lambda *_: None)


def test_needs_moves_first(data_dir, warehouse, monkeypatch):
    monkeypatch.setattr(trades_run, "MIN_FREE_GB", 0)
    with pytest.raises(RuntimeError, match="detect-moves"):
        trades_run.score_trades(workers=1, log=lambda *_: None)


def test_market_features_ignore_later_trades_through_the_warehouse(data_dir, tmp_path):
    """Same property as the wallet test, for the market-relative features computed from the
    warehouse: rewrite the last 25 orders of a market and every earlier order is unchanged."""
    mk = [market("p1")]

    def build(tail_scale):
        trades, ts, price = [], E0, 0.5
        for i in range(120):
            ts += 300 + 7 * i
            price = 0.4 + 0.1 * np.sin(i / 7) * (1.0 if i < 95 else tail_scale)
            usd = 20.0 + (i * 13) % 50 * (1.0 if i < 95 else tail_scale)
            trades += fills(ts, "p1", f"0xw{i % 7}", "token1", "BUY" if i % 3 else "SELL",
                            [float(price)] * (1 + i % 3), usd, first_log=1)
        return trades

    out = []
    for name, scale in (("a", 1.0), ("b", 3.0)):
        raw_dataset(data_dir, build(scale), mk)
        build_warehouse()
        work = tmp_path / name
        work.mkdir()
        pairs = [{"market_id": "p1", "win": "election_2024", "n": 999}]
        # a moves file is needed by the stage; an empty one is fine
        path = config.table_path("moves")
        path.parent.mkdir(parents=True, exist_ok=True)
        pq.write_table(pa.schema(moves_run.MOVE_COLUMNS).empty_table(), path)
        stages.market_chunk((0, pairs, str(work), str(tmp_path / "spill"), str(path), Splits()))
        out.append(pq.read_table(work / "market-0000.parquet").to_pydict())
    a, b = out
    assert len(a["okey"]) == len(b["okey"]) == 120
    feats = [c for c in a if c not in ("label",)]
    for c in feats:
        x, y = np.array(a[c][:95], dtype=object), np.array(b[c][:95], dtype=object)
        same = [(u == v) or (u != u and v != v) for u, v in zip(x, y, strict=True)]
        assert all(same), f"feature {c} of an early order changed"
    assert a["usd"][100:] != b["usd"][100:]  # the tail really did change
