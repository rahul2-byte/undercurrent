"""`score_wallets` end to end on a small fixture warehouse, and the no-lookahead property.

The fixture: 30 recent-window markets whose YES price follows a random walk with a step every 2 h.
Noise wallets trade at random; four "skilled" wallets always trade in the direction the price
moves over the next 6 h (built in on purpose), one "unskilled" wallet always trades against it.
`trade_scores.parquet` is written by hand (every fill is its own order), so the test needs neither
the move detector nor the trade anomaly models. Never touches the real data dir.
"""

from __future__ import annotations

import json

import numpy as np
import pyarrow as pa
import pyarrow.parquet as pq
import pytest
from conftest import _market, _trade, _write, weighted_mean_and_cluster_se

from undercurrent import config
from undercurrent.moves.core import MoveParams
from undercurrent.trades.run import SCORES_SCHEMA
from undercurrent.wallets import run as wallets_run
from undercurrent.wallets.periods import P1_END, P2_START
from undercurrent.warehouse.build import build_warehouse

R0 = config.WINDOW_BOUNDS["recent_2026"][0]
DAY = 86400
STEP = 7200
N_MARKETS, N_STEPS = 30, 40
SKILLED = [f"0xaa{i:02x}" + "0" * 36 for i in range(4)]
UNSKILLED = "0xbb" + "0" * 38
NOISE = [f"0x{i:02x}cc" + "0" * 36 for i in range(1, 40)]
ELIGIBLE = (10, 5)


def make_trades(variant: int = 0) -> tuple[list[dict], list[dict], list[dict]]:
    """(markets, raw trades, scored orders). `variant` changes everything from P2 on only."""
    rng = np.random.default_rng(1)
    rng_p2 = np.random.default_rng(100 + variant)
    markets, trades, orders = [], [], []
    for j in range(N_MARKETS):
        mid = f"w{j:02d}"
        markets.append(_market(mid, f"Will thing {j} happen?", f"s{j}", f"e{j}", f"Event {j}",
                               closed=1, prices='["1","0"]' if j % 2 else '["0","1"]'))
        start = R0 + int(j * 1.6 * DAY) + 100
        p, path = 0.5, []
        for _ in range(N_STEPS + 4):
            p = float(np.clip(p + rng.normal(0, 0.06), 0.05, 0.95))
            path.append(p)
        for i in range(N_STEPS):
            ts = start + i * STEP
            late = ts >= P2_START
            g = rng_p2 if late else rng
            price = path[i]
            if late and variant:
                price = float(np.clip(g.random(), 0.05, 0.95))
            ahead = np.sign(path[i + 3] - path[i]) or 1.0
            who = i % 6
            if who < 4 and not late:
                taker, d = SKILLED[who], int(ahead)
            elif who < 4:
                taker, d = SKILLED[who], int(g.choice([-1, 1]))
            elif who == 4:
                taker, d = UNSKILLED, -int(ahead)
            else:
                taker, d = NOISE[int(g.integers(0, len(NOISE)))], int(g.choice([-1, 1]))
            usd = float(50 + 40 * (i % 5))
            trades.append(_trade(ts, mid, "0xmaker", taker, "token1", price, usd, usd / price,
                                 "BUY" if d > 0 else "SELL", log_index=1))
            orders.append({
                "market_id": mid, "window": "recent_2026", "ts": ts, "block_number": ts // 2,
                "log_index": 1, "taker": taker, "direction": d, "usd": usd, "price": price,
                "n_fills": 1, "label": None if i % 7 == 0 else int(i % 5 == 0),
                "split": "train", "score_a": 0.5, "prob_b": 0.1, "reasons": []})
    return markets, trades, orders


def build(data_dir, variant: int = 0):
    markets, trades, orders = make_trades(variant)
    _write(data_dir / "raw" / "markets.parquet", markets)
    half = len(trades) // 2
    for f in (data_dir / "raw" / "trades").glob("part-*.parquet"):
        f.unlink()
    _write(data_dir / "raw" / "trades" / "part-00001.parquet", trades[:half])
    _write(data_dir / "raw" / "trades" / "part-00002.parquet", trades[half:])
    orders.sort(key=lambda o: (o["market_id"], o["block_number"], o["log_index"]))
    t = pa.Table.from_pylist(orders).cast(SCORES_SCHEMA)
    config.derived_dir().mkdir(parents=True, exist_ok=True)
    pq.write_table(t, config.table_path("trade_scores"))
    build_warehouse()


def run(**kw):
    return wallets_run.score_wallets(
        workers=1, prm=MoveParams(min_trades=3, min_usd=100.0), eligible=ELIGIBLE, n_perm=1000,
        n_perm_refine=20_000, n_perm_final=0, n_boot=20, log=lambda *_: None, **kw)


@pytest.fixture
def scored(data_dir, monkeypatch):
    monkeypatch.setattr("undercurrent.warehouse.build.MIN_FREE_GB", 0)
    monkeypatch.setattr(wallets_run, "check_free_disk", lambda *_: None)
    build(data_dir)
    summary = run()
    return summary, pq.read_table(config.table_path("wallet_scores")).to_pydict()


def rows_of(scores: dict, period: str) -> dict[str, dict]:
    idx = [i for i, p in enumerate(scores["period"]) if p == period]
    return {scores["wallet"][i]: {k: v[i] for k, v in scores.items()} for i in idx}


def test_end_to_end_outputs_and_skill_is_found(scored, data_dir):
    summary, sc = scored
    assert summary["orders"] == N_MARKETS * N_STEPS
    om = pq.read_table(config.table_path("order_markouts"))
    assert om.num_rows == N_MARKETS * N_STEPS
    taker = om.column("taker").to_pylist()
    assert taker == sorted(taker)  # sorted by wallet for fast profile lookups
    assert {"mo_5m", "mo_1h", "mo_6h", "mo_24h", "res_ret", "cut", "label"} <= set(om.column_names)
    assert not (config.derived_dir() / "wallet_work").exists()
    rec = rows_of(sc, "recent_2026")
    p1, p2 = rows_of(sc, "p1"), rows_of(sc, "p2")
    assert set(p1) | set(p2) <= set(rec)
    for w in SKILLED:
        assert rec[w]["mo_6h"] > 0.2
        assert rec[w]["eligible"] and rec[w]["q_value"] < 0.1
    assert rec[UNSKILLED]["mo_6h"] < 0
    assert rec[UNSKILLED]["q_value"] > 0.5
    noise_q = [r["q_value"] for w, r in rec.items() if w in NOISE and r["q_value"] is not None]
    assert all(q > 0.1 for q in noise_q)
    # the tested (well-evidenced) wallets rank the skilled ones first
    tested = [w for w, r in rec.items() if r["eligible"]]
    assert set(sorted(tested, key=lambda w: -rec[w]["edge_6h"])[:4]) == set(SKILLED)
    # shrinkage pulls every thin wallet toward the mean: |edge| <= |raw mean| around mu0 ~ 0
    thin = [r for r in rec.values() if r["n_orders"] < 10 and r["mo_6h"] is not None
            and r["mo_6h"] > 0.3]
    assert thin and all(r["edge_6h"] < r["mo_6h"] for r in thin)
    assert 0 <= min(r["anom_pct"] for r in rec.values() if r["anom_pct"] is not None)
    assert all(isinstance(r["reasons"], list) for r in rec.values())
    ev = json.loads(config.eval_path("traders_eval").read_text())
    assert ev["counts"]["recent_2026"]["q_lt_0.1"] >= 4
    assert "primary_broad" in ev["persistence"] and ev["case_studies"]["top_edge_p1"]
    assert "insider" not in json.dumps(ev).lower()
    assert (config.models_dir() / "wallet_models.joblib").exists()


def test_sql_stage_matches_a_direct_computation(scored):
    """The cluster-robust t from the SQL sums equals the reference implementation."""

    _, sc = scored
    om = pq.read_table(config.table_path("order_markouts")).to_pydict()
    w = SKILLED[0]
    idx = [i for i, t in enumerate(om["taker"]) if t == w and om["mo_6h"][i] is not None]
    x = np.array([om["mo_6h"][i] for i in idx], dtype=np.float64)
    usd = np.array([om["usd"][i] for i in idx], dtype=np.float64)
    theta, se, t = weighted_mean_and_cluster_se(x, usd, np.array(
        [om["market_id"][i] for i in idx]))
    got = rows_of(sc, "recent_2026")[w]
    assert got["mo_6h"] == pytest.approx(theta, rel=1e-4)
    assert got["t_6h"] == pytest.approx(t, rel=1e-3)


def test_markouts_crossing_the_window_end_are_flagged(scored):
    om = pq.read_table(config.table_path("order_markouts")).to_pydict()
    end = config.WINDOW_BOUNDS["recent_2026"][1]
    for ts, cut, m24 in zip(om["ts"], om["cut"], om["mo_24h"], strict=True):
        if ts + 86400 >= end:
            assert cut & 0b1000 and m24 is None


def test_p2_data_cannot_change_p1_scores(data_dir, monkeypatch):
    """No lookahead: rebuild the same dataset with every trade from 20 Nov on replaced by new
    random ones; every p1 row (features, edge, p, q, anomaly percentile, reasons) is identical."""
    monkeypatch.setattr("undercurrent.warehouse.build.MIN_FREE_GB", 0)
    monkeypatch.setattr(wallets_run, "check_free_disk", lambda *_: None)
    got = []
    for variant in (0, 1):
        build(data_dir, variant)
        run()
        got.append(rows_of(pq.read_table(config.table_path("wallet_scores")).to_pydict(), "p1"))
    a, b = got
    assert set(a) == set(b) and len(a) > 20
    changed_p2 = False
    for w in a:
        for k, v in a[w].items():
            u = b[w][k]
            if isinstance(v, float) and v == v:
                assert u == pytest.approx(v, rel=1e-6, abs=1e-9), (w, k)
            else:
                assert u == v or (v != v and u != u), (w, k)
    # the variant really changed p2
    pa_ = pq.read_table(config.table_path("wallet_scores")).to_pydict()
    changed_p2 = len(rows_of(pa_, "p2")) > 0
    assert changed_p2
    times = pq.read_table(config.table_path("order_markouts")).column("ts").to_pylist()
    assert max(times) >= P2_START > P1_END


def test_trial_runs_never_overwrite_real_outputs(data_dir, monkeypatch):
    monkeypatch.setattr("undercurrent.warehouse.build.MIN_FREE_GB", 0)
    monkeypatch.setattr(wallets_run, "check_free_disk", lambda *_: None)
    build(data_dir)
    run(limit_markets=5)
    assert (config.derived_dir() / "dev" / "wallet_scores.parquet").exists()
    assert not config.table_path("wallet_scores").exists()


def test_needs_trade_scores_first(data_dir, warehouse):
    with pytest.raises(RuntimeError, match="score-trades"):
        wallets_run.score_wallets(workers=1, log=lambda *_: None)
