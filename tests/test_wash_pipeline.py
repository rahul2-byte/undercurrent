"""End-to-end run of `detect_wash` on a tiny fixture warehouse (built in code), then the API on
its outputs. Nothing here reads the real data directory."""

from __future__ import annotations

import math

import pyarrow.parquet as pq
import pytest
from conftest import MARKETS, B, _trade, _write

from undercurrent import config
from undercurrent.warehouse.build import build_warehouse
from undercurrent.wash import run


def t(ts, market, maker, taker, price, tokens, side="token1", direction="BUY", li=1):
    return _trade(ts, market, maker, taker, side, price, round(price * tokens, 2), tokens,
                  direction, li)


TRADES = [
    # m1: wallets w1 and w2 pass 100 YES back and forth twice within minutes (round trips)
    t(B + 10, "m1", "0xw2", "0xw1", 0.50, 100), t(B + 70, "m1", "0xw1", "0xw2", 0.50, 100),
    t(B + 130, "m1", "0xw2", "0xw1", 0.50, 100), t(B + 190, "m1", "0xw1", "0xw2", 0.51, 100),
    # m1: ordinary one-way trades by other wallets
    t(B + 20, "m1", "0xa1", "0xb1", 0.40, 200), t(B + 30, "m1", "0xa2", "0xb2", 0.60, 200),
    # m2: a ring r1 -> r2 -> r3 -> r1 (maker gives tokens, taker BUYs them)
    t(B + 15, "m2", "0xr1", "0xr2", 0.50, 100), t(B + 25, "m2", "0xr2", "0xr3", 0.50, 100),
    t(B + 35, "m2", "0xr3", "0xr1", 0.50, 100),
    # m3: nothing odd
    t(B + 5, "m3", "0xa3", "0xb3", 0.80, 100, "token2"),
    t(B + 6, "m3", "0xa4", "0xb4", 0.80, 100, "token2"),
]


@pytest.fixture
def small_warehouse(tmp_path, monkeypatch):
    monkeypatch.setenv("UNDERCURRENT_DATA", str(tmp_path))
    monkeypatch.setattr("undercurrent.warehouse.build.MIN_FREE_GB", 0)
    monkeypatch.setattr("undercurrent.moves.run.MIN_FREE_GB", 0)
    _write(tmp_path / "raw" / "markets.parquet", MARKETS)
    _write(tmp_path / "raw" / "trades" / "part-00001.parquet", TRADES)
    build_warehouse()
    return tmp_path


def test_end_to_end_on_fixture(small_warehouse):
    s = run.detect_wash(workers=1, log=lambda *_: None)
    d = config.derived_dir()
    assert s["pairs"] == 1 and s["rings"] == 1 and s["clusters"] == 2
    assert s["reported_usd"] == pytest.approx(sum(x["usd_amount"] for x in TRADES))
    mw = {r["market_id"]: r for r in pq.read_table(d / "market_wash.parquet").to_pylist()}
    m1, m2, m3 = mw["m1"], mw["m2"], mw["m3"]
    # all four w1/w2 fills are matched: 2 trips x 2 legs, about $50 each
    assert m1["round_trip_usd"] == pytest.approx(50 + 50 + 50 + 51, abs=0.01)
    assert m1["ring_usd"] == 0 and m1["self_usd"] == 0
    assert m1["wash_usd"] + m1["adjusted_usd"] == pytest.approx(m1["reported_usd"])
    assert m2["ring_usd"] == pytest.approx(150.0) and m2["round_trip_usd"] == 0
    assert m3["wash_usd"] == 0 and m3["wash_share"] == 0
    pairs = pq.read_table(d / "wash_pairs.parquet").to_pylist()
    assert pairs[0]["market_id"] == "m1" and pairs[0]["n_matches"] == 2
    assert {pairs[0]["wallet_a"], pairs[0]["wallet_b"]} == {"0xw1", "0xw2"}
    cl = pq.read_table(d / "wash_clusters.parquet").to_pylist()
    assert sorted(c["n_wallets"] for c in cl) == [2, 3]
    # the contract with the wallet pages
    w = pq.read_table(d / "wallet_wash.parquet")
    assert w.schema.names == ["wallet", "wash_usd", "wash_share", "cluster_id", "linked_group_id"]
    assert [str(x) for x in w.schema.types] == ["string", "double", "double", "string", "string"]
    rows = {r["wallet"]: r for r in w.to_pylist()}
    assert rows["0xw1"]["wash_usd"] == pytest.approx(201.0)
    assert rows["0xw1"]["wash_share"] == pytest.approx(1.0) and rows["0xw1"]["cluster_id"]
    assert rows["0xr2"]["wash_usd"] == pytest.approx(100.0)  # two ring fills of $50 as maker/taker
    assert "0xa1" not in rows
    assert (d / "wallet_links.parquet").exists() and (d / "wash_edges.parquet").exists()


def test_limit_markets_never_touches_real_outputs(small_warehouse):
    run.detect_wash(limit_markets=2, workers=1, log=lambda *_: None)
    assert not (config.derived_dir() / "market_wash.parquet").exists()
    assert (config.derived_dir() / "wash_dev" / "market_wash.parquet").exists()


def test_union_find_hub_guard():
    groups = [(["a", "b"], "m"), (["b", "c"], "m"), (["x", "y"], "m")]
    assert sorted(len(c) for c in run.union_find_clusters(groups)) == [1, 2]
    hub = [(["h", f"w{i}"], "m") for i in range(12)]
    assert len(run.union_find_clusters(hub, max_degree=10)) == 12  # a hub merges nothing


def test_link_expectation_matches_brute_force(tmp_path, monkeypatch):
    """The sparse-matrix expectation equals the sum over markets of 1 - exp(-Lambda_k), with
    Lambda_k = sum over the market's days of P x (n_u+ n_v+ + n_u- n_v-)."""
    import duckdb
    import numpy as np

    from undercurrent.wash import links

    monkeypatch.setattr(run, "LINK_MIN_MARKETS", 1)
    monkeypatch.setattr(run, "LINK_MIN_LIFT", 0.0)  # no screening: compare every pair
    rng = np.random.default_rng(3)
    n = 600
    k = rng.integers(0, 3, n)
    block = rng.integers(0, 60, n)
    taker = rng.integers(1, 8, n).astype(np.uint64)
    d = np.where(rng.random(n) < 0.5, 1, -1)
    ev = links.order_events(k, block, taker, d, np.zeros(n, int))
    run.write_link_inputs(ev, tmp_path, 0, 1, 0)
    con = duckdb.connect()
    res = run.link_pairs(con, tmp_path, "real")
    cs = links.collision_stats(ev)
    pg = dict(zip(cs["gid"].tolist(), (cs["s"] / (cs["n"] * (cs["n"] - 1) / 2)).tolist(),
                  strict=True))
    wd = links.wallet_day_counts(ev)
    cnt = {}
    for w, g, a, b in zip(wd["wallet"].tolist(), wd["gid"].tolist(), wd["n_plus"].tolist(),
                          wd["n_minus"].tolist(), strict=True):
        cnt.setdefault(w, {})[g] = (a, b)
    assert res["n_candidates"] > 0
    for u, v, lam in zip(res["u"].tolist(), res["v"].tolist(), res["expected"].tolist(),
                         strict=True):
        per_market: dict[int, float] = {}
        for g, (a, b) in cnt[u].items():
            if g in cnt[v]:
                per_market[g // links.GID_MULT] = per_market.get(g // links.GID_MULT, 0.0) + pg[g] * (  # noqa: E501
                    a * cnt[v][g][0] + b * cnt[v][g][1])
        want = sum(1 - math.exp(-x) for x in per_market.values())  # expected markets with a hit
        assert lam == pytest.approx(max(want, 1e-9), rel=1e-9)
