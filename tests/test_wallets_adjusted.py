"""The price-adjusted wallet scores: the baseline maths, the placebo null, the command on tiny
data and the API fields. Everything is built in code; never touches the real data dir."""

from __future__ import annotations

import json
from functools import partial

import numpy as np
import pyarrow as pa
import pyarrow.parquet as pq
import pytest
from test_wallets_api import A1, A2, A3, write_markouts, write_scores

from undercurrent import config
from undercurrent.wallets import adjusted as adj
from undercurrent.wallets import stats
from undercurrent.wallets.periods import P1_END, P2_START

R0 = config.WINDOW_BOUNDS["recent_2026"][0]
E0 = config.WINDOW_BOUNDS["election_2024"][0]


# ------------------------------------------------------------------------------------------
# Pure maths
# ------------------------------------------------------------------------------------------

def test_price_cells_split_by_bucket_and_direction():
    cell = adj.price_cells(np.array([0.05, 0.05, 0.951, 0.04]), np.array([1, 0, 1, 1], bool),
                           np.array([0.05, 0.95]))
    assert cell[0] != cell[1]  # direction
    assert cell[0] != cell[2] and cell[0] != cell[3]  # price bucket; an edge starts its bucket
    assert len(adj.BUCKETS["1c"]) == 99 and len(adj.BUCKETS["5c"]) == 19


def test_baseline_with_and_without_the_wallets_own_orders():
    v = np.array([1.0, 2.0, 6.0, 10.0])
    cell, owner = np.array([0, 0, 0, 1]), np.array([0, 0, 1, 1])
    assert adj.baseline(v, cell).tolist() == [3.0, 3.0, 3.0, 10.0]
    # wallet 0 is judged against wallet 1 only, and the other way round; an order alone in its
    # cell is its own baseline (nothing to compare with)
    assert adj.baseline(v, cell, owner).tolist() == [6.0, 6.0, 1.5, 10.0]
    assert adj.max_wallet_share(cell, owner) == 1.0


def test_wallet_sums_give_the_reference_cluster_robust_error():
    rng = np.random.default_rng(0)
    owner = np.sort(rng.integers(0, 3, 80))
    market = rng.integers(0, 6, 80)
    order = np.lexsort((market, owner))
    owner, market = owner[order], market[order]
    usd, x = rng.uniform(1, 9, 80), rng.normal(size=80)
    sums, c_owner, c_s = adj.wallet_sums(owner, market, usd, x, (x > 0).astype(float), 3)
    assert np.all(np.diff(c_owner) >= 0) and c_s.sum() == pytest.approx((usd * x).sum())
    se = stats.se_from_cluster_sums(sums["u6"], sums["w6"], sums["g6"])
    for o in range(3):
        m = owner == o
        mean, want_se, _ = stats.weighted_mean_and_cluster_se(x[m], usd[m], market[m])
        assert sums["s6"][o] / sums["w6"][o] == pytest.approx(mean)
        assert se[o] == pytest.approx(want_se)
        assert sums["g6"][o] == len(np.unique(market[m]))


def test_only_marked_wallets_are_tested():
    c_owner = np.repeat([0, 1], 12)
    c_s = np.concatenate([np.ones(12), np.ones(12)])
    p, q = adj.test_wallets(c_owner, c_s, np.array([True, False]), seed=1,
                            perms=(2000, 20_000, 20_000))
    assert p[0] < 0.01 and q[0] == pytest.approx(p[0]) and np.isnan(p[1]) and np.isnan(q[1])


def test_placebo_keeps_each_wallets_prices_and_sizes():
    n = 40
    owner = np.repeat([0, 1], n // 2)
    market = np.tile(np.repeat(np.arange(4), 5), 2)
    side = np.where(np.arange(n) % 2, 0.9, 0.2)
    mo = np.where(side > 0.5, 0.5, -0.25)  # every order of a price has the same result
    od = adj.Orders(np.array(["a", "b"]), owner, market, np.ones(n, bool), side,
                    np.linspace(1, 5, n), mo)
    _, _, c_s = adj.wallet_sums(owner, market, od.usd, mo, mo > 0, 2)
    rng = np.random.default_rng(0)
    # nothing but the price decides here, so the placebo reproduces the real sums exactly
    np.testing.assert_allclose(adj.placebo_sums(od, adj.BUCKETS["ranking"], rng, False), c_s)
    np.testing.assert_allclose(adj.placebo_sums(od, adj.BUCKETS["ranking"], rng, True), 0,
                               atol=1e-12)


# ------------------------------------------------------------------------------------------
# The command
# ------------------------------------------------------------------------------------------

FAVOURITE, SKILLED = "0x" + "f" * 40, "0x" + "5" * 40
SMALL = {"eligible": (6, 4), "perms": (500, 2000, 2000), "log": lambda _: None}


def _orders(rng, taker, start, window, price, markets, mo) -> list[dict]:
    return [{"taker": taker, "market_id": f"m{(int(rng.integers(0, 97)) + i) % markets}",
             "window": window, "ts": start + int(rng.integers(0, 50_000)), "direction": 1,
             "usd": float(rng.uniform(5, 50)), "price": price, "mo_6h": float(mo()),
             "mkt_start": start - 10} for i in range(48)]


def _write_om(p2_seed: int = 2) -> None:
    """A crowd at 95c and at 50c, a wallet that only buys at 95c and does what the crowd there
    does, and a wallet at 50c that does better than the crowd there."""
    rows = []
    for start, window, seed in ((R0, "recent_2026", 1), (P2_START, "recent_2026", p2_seed),
                                (E0, "election_2024", 3)):
        rng = np.random.default_rng(seed)
        high = partial(rng.normal, 0.3, 0.02)  # favourites creep up whoever buys them
        mid = partial(rng.normal, -0.1, 0.3)
        for w in range(20):
            rows += _orders(rng, f"0x{w:040x}", start, window, 0.95, 12, high)
            rows += _orders(rng, f"0x{100 + w:040x}", start, window, 0.5, 12, mid)
        rows += _orders(rng, FAVOURITE, start, window, 0.95, 12, high)
        rows += _orders(rng, SKILLED, start, window, 0.5, 12, partial(rng.normal, 0.4, 0.05))
    schema = pa.schema([
        ("taker", pa.string()), ("market_id", pa.string()), ("window", pa.string()),
        ("ts", pa.int64()), ("direction", pa.int8()), ("usd", pa.float32()),
        ("price", pa.float32()), ("mo_6h", pa.float32()), ("mkt_start", pa.int64())])
    path = config.order_markouts_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    pq.write_table(pa.Table.from_pylist(rows).cast(schema), path)


def _scores(out) -> dict[tuple[str, str], dict]:
    rows = pq.read_table(out / "wallet_scores_adjusted.parquet").to_pylist()
    return {(r["wallet"], r["period"]): r for r in rows}


def test_command_removes_the_price_and_writes_only_its_two_files(data_dir):
    _write_om()
    om = config.order_markouts_path()
    before = om.read_bytes()
    res = adj.score_wallets_adjusted(**SMALL)
    derived = config.derived_dir()
    assert sorted(p.name for p in derived.iterdir()) == [
        "eval", "order_markouts.parquet", "wallet_scores_adjusted.parquet"]
    assert om.read_bytes() == before
    s = _scores(derived)
    fav, good = s[(FAVOURITE, "p1")], s[(SKILLED, "p1")]
    assert fav["mo_raw"] == pytest.approx(0.3, abs=0.02)  # looks good before
    assert abs(fav["mo_adj"]) < 0.02 and fav["price_part"] == pytest.approx(0.3, abs=0.02)
    assert good["mo_adj"] > 0.3 and good["q_adj"] < 0.1 and good["hit_adj"] > 0.2
    p1 = res["periods"]["p1"]
    assert p1["unadjusted_from"] == "recomputed"
    assert p1["before"]["q_lt_0.1"] >= 21 > p1["after"]["q_lt_0.1"] >= 1  # all favourites pass
    assert p1["only_before"] >= 20
    assert p1["after_and_gained"] >= 1 and p1["share_orders_no_move"] == 0
    assert p1["profiles"]["only_before"]["median_buy_price"] == pytest.approx(0.95, abs=1e-3)
    g = res["persistence"]["groups"]
    assert g["before"]["positive_before"]["value"] > 0.9
    assert g["after"]["positive_after"]["value"] == 1.0
    assert res["persistence_new_markets"] is None  # no market opened after part 1
    assert set(res["sensitivity"]) == {"ranking", "1c", "2c", "5c", "leave_one_out"}
    cal = res["calibration"]["p1"]
    assert cal["placebo_unadjusted"]["n_q_lt_0.1"] > cal["placebo_adjusted"]["n_q_lt_0.1"]
    saved = json.loads(config.traders_adjusted_eval_path().read_text())
    assert saved["periods"]["p1"]["tested"] == p1["tested"]
    assert {r["period"] for r in s.values()} == set(adj.OUT_PERIODS)


def test_later_orders_cannot_change_an_earlier_period(data_dir, tmp_path):
    assert P1_END < P2_START
    for seed, name in ((2, "a"), (9, "b")):
        _write_om(p2_seed=seed)
        adj.score_wallets_adjusted(out_dir=tmp_path / name, checks=False, **SMALL)
    a, b = _scores(tmp_path / "a"), _scores(tmp_path / "b")
    for key, row in a.items():
        if key[1] in ("p1", "election_2024"):
            assert b[key] == row
    assert any(b[k]["mo_adj"] != a[k]["mo_adj"] for k in a if k[1] == "p2")


# ------------------------------------------------------------------------------------------
# API
# ------------------------------------------------------------------------------------------

def _write_adjusted(rows: list[tuple]) -> None:
    cols = ("wallet", "period", "edge_adj", "q_adj")
    d = {c: [r[i] for r in rows] for i, c in enumerate(cols)}
    n = len(rows)
    for c, v in (("edge_adj_lo", -0.5), ("edge_adj_hi", 0.5), ("mo_adj", 0.2), ("side", 0.9),
                 ("hit_adj", 0.01), ("hit_price", 0.7), ("price_part", 0.3)):
        d[c] = [v] * n
    pq.write_table(pa.table(d), config.wallet_scores_adjusted_path())


def test_api_without_the_adjusted_file_is_as_before(client):
    write_scores()
    write_markouts()
    d = client.get("/api/wallets?sort=edge_adjusted").json()
    assert d["sort"] == "edge" and d["adjusted_available"] is False
    assert [i["wallet"] for i in d["items"]] == [A1, A2]
    assert d["items"][0]["edge_adj"] is None and d["items"][0]["q_adj"] is None
    p = client.get(f"/api/wallets/{A1}").json()["periods"][0]
    assert p["edge_adj"] is None and p["buy_price"] is None
    assert client.get("/api/eval/traders-adjusted").status_code == 404
    assert client.get("/api/eval/trader-ranking").status_code == 404


def test_api_adds_the_adjusted_fields_and_sorts_by_them(client):
    write_scores()
    write_markouts()
    _write_adjusted([(A1, "recent_2026", -0.1, 0.9), (A2, "recent_2026", 0.3, 0.01),
                     (A1, "p1", 0.05, 0.5)])
    d = client.get("/api/wallets?sort=edge_adjusted").json()
    assert d["sort"] == "edge_adjusted" and d["adjusted_available"] is True
    assert [i["wallet"] for i in d["items"]] == [A2, A1] and d["total"] == 2  # A3: no score
    top = d["items"][0]
    assert top["edge_adj"] == 0.3 and top["edge"] == 0.1 and top["buy_price"] == 0.9
    assert top["mean_markout_adj"] == 0.2
    # under the adjusted ranking a wallet must pass both checks: A2 passes only after the
    # price (unadjusted q 0.4), A1 only before it
    sig = client.get("/api/wallets?sort=edge_adjusted&significant_only=true").json()
    assert sig["items"] == []
    sig = client.get("/api/wallets?sort=edge&significant_only=true").json()
    assert [i["wallet"] for i in sig["items"]] == [A1]
    # other sorts keep every wallet; a wallet without a row has nulls
    all_ = client.get("/api/wallets").json()
    assert all_["total"] == 3
    assert {i["wallet"]: i["edge_adj"] for i in all_["items"]} == {A1: -0.1, A3: None, A2: 0.3}
    periods = {p["period"]: p for p in client.get(f"/api/wallets/{A1}").json()["periods"]}
    assert periods["p1"]["edge_adj"] == 0.05 and periods["recent_2026"]["edge_adj"] == -0.1
    assert periods["p1"]["price_part"] == 0.3 and periods["p1"]["hit_price"] == 0.7
    assert client.get(f"/api/wallets/{A2}").json()["periods"][0]["q_adj"] == 0.01


def test_new_eval_endpoints(client):
    for path, name in ((config.traders_adjusted_eval_path(), "traders-adjusted"),
                       (config.trader_ranking_eval_path(), "trader-ranking")):
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps({"ok": name}))
        assert client.get(f"/api/eval/{name}").json() == {"ok": name}
        assert client.post(f"/api/eval/{name}").status_code == 405
