"""Trader ranking (decision 0018): the maths, the no-lookahead property, the price adjustment and
the markout builder. Tiny data built in code; never touches the real data dir."""

from __future__ import annotations

import numpy as np
import pyarrow as pa
import pyarrow.parquet as pq
import pytest
from conftest import _market, _trade, _write

from undercurrent import config
from undercurrent.moves.core import MoveParams
from undercurrent.moves.run import universe
from undercurrent.wallets import ranking as rk
from undercurrent.wallets import stages, stats
from undercurrent.wallets.markouts import logit
from undercurrent.warehouse.build import build_warehouse

R0 = config.WINDOW_BOUNDS["recent_2026"][0]
SPLIT = R0 + 10_000_000
END = SPLIT + 10_000_000


def test_cluster_stats_matches_the_per_wallet_reference():
    rng = np.random.default_rng(0)
    values, weights = rng.normal(size=60), rng.uniform(1, 5, size=60)
    owner, market = rng.integers(0, 3, 60), rng.integers(0, 6, 60)
    cells = sorted({(o, m) for o, m in zip(owner, market, strict=True)})
    sel = [(owner == o) & (market == m) for o, m in cells]
    sw = np.array([(weights[s] * values[s]).sum() for s in sel])
    w = np.array([weights[s].sum() for s in sel])
    mean, se, g, _ = rk.cluster_stats(np.array([o for o, _ in cells]), 3, sw, w)
    for o in range(3):
        s = owner == o
        want_mean, want_se, _ = stats.weighted_mean_and_cluster_se(values[s], weights[s],
                                                                   market[s])
        assert mean[o] == pytest.approx(want_mean)
        assert se[o] == pytest.approx(want_se)
        assert g[o] == len(np.unique(market[s]))


def test_ranking_metrics_top_tenth_and_groups():
    n = 20
    y = np.arange(n, dtype=float) - 10
    keys = ("edge_price", "edge_excess", "s", "w", "hit", "xhit", "cents", "cents_usd",
            "follow_logit", "follow_cents", "follow_cents_usd", "follow_cover")
    out = {k: np.ones(n) for k in keys} | {"edge": y}
    m = rk.ranking_metrics(y.copy(), out)  # a perfect ranking
    assert m["gap_edge"] == pytest.approx(np.mean([9, 8]) - np.mean(y[:-2]))
    assert m["decile.share_positive"] == 1.0
    assert m["top100.edge"] == pytest.approx(y.mean())  # fewer than 100 wallets: all of them
    assert m["decile.follow_cents_after_2c"] == pytest.approx(-1.0)


def _write_markouts(path, p2_seed: int) -> None:
    """Wallets trading in two periods; `p2_seed` changes the later one only."""
    rng, rng2 = np.random.default_rng(1), np.random.default_rng(p2_seed)
    rows = []
    for w in range(30):
        for period, start, g in ((0, R0, rng), (1, SPLIT, rng2)):
            for i in range(14):
                mo = float(g.normal())
                rows.append({
                    "taker": f"0x{w:040x}", "market_id": f"m{(w + i) % 7}",
                    "window": "recent_2026", "ts": start + i + period,
                    "direction": int(g.choice([-1, 1])), "usd": float(g.uniform(1, 100)),
                    "price": float(g.uniform(0.05, 0.95)), "mo_5m": mo / 3,
                    "mo_1h": mo / 2, "mo_6h": mo, "mo_24h": mo * 1.5})
    pq.write_table(pa.Table.from_pylist(rows), path)


def _tables(tmp_path, p2_seed: int):
    path = tmp_path / f"om{p2_seed}.parquet"
    _write_markouts(path, p2_seed)
    con = rk.connect(tmp_path / "spill", "500MB", 2)
    f, _ = rk.period_tables(con, rk.Period(path, "recent_2026", R0, SPLIT), outcome=False)
    out, _ = rk.period_tables(con, rk.Period(path, "recent_2026", SPLIT, END), outcome=True)
    return f, out


def test_changing_later_orders_never_changes_earlier_scores(tmp_path):
    f1, out1 = _tables(tmp_path, 100)
    f2, out2 = _tables(tmp_path, 200)
    assert len(f1["wallet"]) == 30
    assert not np.allclose(out1["edge"], out2["edge"])
    s1, s2 = rk.fixed_rankings(f1), rk.fixed_rankings(f2)
    for k in s1:
        np.testing.assert_array_equal(s1[k], s2[k], err_msg=k)
    np.testing.assert_array_equal(rk.feature_matrix(f1)[0], rk.feature_matrix(f2)[0])


def test_a_hit_rate_that_comes_from_price_has_no_excess(tmp_path):
    """Every wallet buys either cheap or dear, and wins exactly as often as that price does."""
    rows = []
    for w in range(10):
        price, wins = (0.97, 18) if w < 5 else (0.03, 2)
        for i in range(20):
            mo = 0.5 if i < wins else -0.5
            rows.append({"taker": f"0x{w:040x}", "market_id": f"m{i % 6}",
                         "window": "recent_2026", "ts": R0 + i, "direction": 1, "usd": 10.0,
                         "price": price, "mo_5m": mo, "mo_1h": mo, "mo_6h": mo, "mo_24h": mo})
    pq.write_table(pa.Table.from_pylist(rows), tmp_path / "om.parquet")
    con = rk.connect(tmp_path / "spill", "500MB", 2)
    f, _ = rk.period_tables(con, rk.Period(tmp_path / "om.parquet", "recent_2026", R0, SPLIT),
                            outcome=False)
    np.testing.assert_allclose(f["hit_mean"], [0.9] * 5 + [0.1] * 5)
    np.testing.assert_allclose(f["exp_hit"], f["hit_mean"], atol=1e-6)
    np.testing.assert_allclose(f["xhit_mean"], 0.0, atol=1e-6)


def test_learner_scores_come_from_unseen_folds():
    rng = np.random.default_rng(3)
    x = rng.random((200, 4))
    noise = rng.normal(size=200)  # unrelated to x: out-of-fold predictions cannot fit it
    sc = rk.oof_scores("ridge_a1_clip", x, noise, repeats=1)
    assert abs(np.corrcoef(sc, noise)[0, 1]) < 0.25


def test_build_markouts_from_a_warehouse(data_dir, tmp_path, monkeypatch):
    monkeypatch.setattr("undercurrent.warehouse.build.MIN_FREE_GB", 0)
    t0 = R0 + 1_000
    trades = [_trade(t0 + 100 * i, "a1", "0xm", f"0xt{i % 3}", "token1", 0.40 + 0.001 * i,
                     100.0, 250.0) for i in range(220)]
    # two fills of one taker in one block and direction: one order at the token-weighted price
    trades += [_trade(t0 + 50_000, "a1", "0xm", "0xbig", "token1", p, usd, usd / p, log_index=i)
               for i, (p, usd) in enumerate([(0.50, 50.0), (0.70, 70.0)], 1)]
    _write(data_dir / "raw" / "markets.parquet",
           [_market("a1", "Will it?", "will-it", "e", "E", closed=1, prices='["1","0"]')])
    for f in (data_dir / "raw" / "trades").glob("part-*.parquet"):
        f.unlink()
    _write(data_dir / "raw" / "trades" / "part-00001.parquet", trades)
    build_warehouse()
    out = tmp_path / "om.parquet"
    rows = rk.build_markouts(config.warehouse_path(), "recent_2026", out, tmp_path / "spill",
                             log=lambda *_: None)
    assert rows == 221
    t = pq.read_table(out)
    assert t.schema.equals(stages.MARKOUT_SCHEMA)
    big = t.to_pandas().query("taker == '0xbig'").iloc[0]
    assert big.usd == pytest.approx(120.0)
    assert big.price == pytest.approx(0.60, abs=1e-6)
    assert np.isnan(big.mo_6h)  # no trade after its block: unknown, not zero
    first = t.to_pandas().query("taker == '0xt0'").sort_values("ts").iloc[0]
    want = logit(trades[216]["price"]) - logit(trades[0]["price"])  # 216 * 100 s = 6 h
    assert first.mo_6h == pytest.approx(float(want), abs=1e-5)
    assert first.res_ret == pytest.approx((1 - 0.4) / 0.4, rel=1e-5)
    with pytest.raises(FileExistsError):
        rk.build_markouts(config.warehouse_path(), "recent_2026", out, tmp_path / "spill")


def test_universe_is_what_the_builder_reads(data_dir, monkeypatch):
    monkeypatch.setattr("undercurrent.warehouse.build.MIN_FREE_GB", 0)
    build_warehouse()
    con = rk.open_warehouse(config.warehouse_path(), data_dir / "spill", "500MB", 2)
    assert universe(con, MoveParams()) == []  # the fixture markets are too small
    con.close()
