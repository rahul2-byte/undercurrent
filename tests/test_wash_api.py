"""Wash endpoints against fixture derived data (parquet written in code), and with the files
missing. Nothing here reads the real data directory."""

from __future__ import annotations

import json

import pyarrow as pa
import pyarrow.parquet as pq
import pytest

from undercurrent import config

WA, WB, WC, WD = "0xaaa1", "0xbbb2", "0xccc3", "0xddd4"


def market_row(mid, window, focus, rep, rt=0.0, ring=0.0, self_=0.0):
    wash = rt + ring + self_
    return {"market_id": mid, "window": window, "is_focus": focus, "n_fills": 10,
            "reported_usd": rep, "self_usd": self_, "round_trip_usd": rt, "ring_usd": ring,
            "round_trip_24h_usd": rt, "round_trip_repeat_usd": rt, "wash_usd": wash,
            "wash_share": wash / rep, "adjusted_usd": rep - wash}


def write(name, rows):
    path = config.table_path(name)
    path.parent.mkdir(parents=True, exist_ok=True)
    pq.write_table(pa.Table.from_pylist(rows), path)


@pytest.fixture
def wash_client(client):
    write("market_wash", [
        market_row("m1", "election_2024", True, 1000.0, rt=300.0),
        market_row("m2", "election_2024", True, 400.0, ring=200.0),
        market_row("m3", "election_2024", True, 5000.0),
        market_row("m5", "recent_2026", False, 800.0, rt=80.0, self_=20.0),
    ])
    write("wash_pairs", [{
        "market_id": "m1", "wallet_a": WA, "wallet_b": WB, "matched_usd": 300.0, "n_matches": 3,
        "median_lag_s": 40.0, "cancellation": 0.97, "share": 0.9, "gross_usd": 320.0,
        "net_shares": 5.0, "gross_shares": 640.0, "n_fills": 6, "first_ts": 1, "last_ts": 2}])
    write("wash_clusters", [
        {"cluster_id": "c-1", "wallets": [WA, WB], "n_wallets": 2, "markets": ["m1"],
         "n_markets": 1, "volume": 300.0, "cancellation": 0.97, "score": 0.9, "n_pairs": 1,
         "n_rings": 0},
        {"cluster_id": "c-2", "wallets": [WA, WC, WD], "n_wallets": 3, "markets": ["m2"],
         "n_markets": 1, "volume": 200.0, "cancellation": 1.0, "score": 0.95, "n_pairs": 0,
         "n_rings": 1}])
    edge = lambda cid, m, kind, a, b, usd, y, n, g: {  # noqa: E731
        "cluster_id": cid, "market_id": m, "kind": kind, "wallet_a": a, "wallet_b": b, "usd": usd,
        "net_yes_tokens_a_to_b": y, "net_no_tokens_a_to_b": n, "gross_shares": g}
    write("wash_edges", [
        edge("c-1", "m1", "round_trip", WA, WB, 300.0, 5.0, 0.0, 640.0),
        edge("c-2", "m2", "ring", WA, WC, 100.0, 100.0, 0.0, 200.0),
        edge("c-2", "m2", "ring", WC, WD, 100.0, 100.0, 0.0, 200.0),
        edge("c-2", "m2", "ring", WA, WD, 100.0, -100.0, 0.0, 200.0)])
    write("wallet_links", [
        {"group_id": "l-1", "wallet_a": WA, "wallet_b": WD, "n_markets": 5, "n_coincidences": 6,
         "expected": 0.01, "lift": 500.0, "p_value": 1e-12}])
    write("wallet_wash", [
        {"wallet": WA, "wash_usd": 300.0, "wash_share": 0.5, "cluster_id": "c-1",
         "linked_group_id": "l-1"}])
    return client


def test_everything_works_without_derived_files(client):
    page = client.get("/api/wash/markets").json()
    assert page["total"] == 0 and page["items"] == [] and page["available"] is False
    assert client.get("/api/wash/clusters").json()["items"] == []
    assert client.get("/api/wash/clusters/c-1").status_code == 404
    assert client.get("/api/wash/clusters/l-1").status_code == 404
    d = client.get("/api/markets/m1/wash").json()
    assert d["available"] is False and d["top_pairs"] == []
    assert client.get("/api/markets/nope/wash").status_code == 404
    assert client.get("/api/eval/wash").status_code == 404


def test_markets_ranking_and_filters(wash_client):
    c = wash_client
    page = c.get("/api/wash/markets?sort=share&min_volume=0").json()
    assert [i["market_id"] for i in page["items"]] == ["m2", "m1", "m5"]  # 50%, 30%, 10%
    assert page["items"][0]["question"] == "Will Bob resign?"
    assert page["total"] == 3 and page["totals"]["reported_usd"] == pytest.approx(2200.0)
    assert page["totals"]["wash_usd"] == pytest.approx(600.0)
    by_usd = c.get("/api/wash/markets?sort=usd&min_volume=0").json()["items"]
    assert [i["market_id"] for i in by_usd] == ["m1", "m2", "m5"]
    assert c.get("/api/wash/markets?min_volume=500").json()["total"] == 2  # m2 is under 500
    assert c.get("/api/wash/markets?min_volume=0&focus=false").json()["total"] == 1
    assert c.get("/api/wash/markets?min_volume=0&window=recent_2026").json()["total"] == 1
    assert c.get("/api/wash/markets?min_volume=0&flagged_only=false").json()["total"] == 4
    assert c.get("/api/wash/markets?min_volume=0&q=alice").json()["total"] == 1
    p2 = c.get("/api/wash/markets?min_volume=0&limit=1&offset=1&sort=share").json()
    assert p2["total"] == 3 and p2["items"][0]["market_id"] == "m1"
    assert c.get("/api/wash/markets?sort=bogus").status_code == 422
    assert c.get("/api/wash/markets?q=%25%25").json()["total"] == 0  # % is literal, not a wildcard


def test_cluster_feed_and_detail(wash_client):
    c = wash_client
    feed = c.get("/api/wash/clusters").json()
    assert [(x["id"], x["kind"]) for x in feed["items"]] == [
        ("c-1", "cluster"), ("c-2", "cluster"), ("l-1", "linked")]  # by wash USD, links last
    assert c.get("/api/wash/clusters?kind=linked").json()["total"] == 1
    d = c.get("/api/wash/clusters/c-2").json()
    assert d["kind"] == "cluster" and d["n_wallets"] == 3 and d["edges_total"] == 3
    assert {m["wallet"] for m in d["members"]} == {WA, WC, WD}
    wa = next(m for m in d["members"] if m["wallet"] == WA)
    # WA gave 100 to WC and received 100 from WD: nets to zero
    assert wa["net_tokens"] == pytest.approx(0.0) and wa["volume"] == pytest.approx(200.0)
    assert d["markets"][0]["market_id"] == "m2" and d["markets"][0]["kind"] == "ring"
    assert any("ring" in r for r in d["reasons"])
    one = c.get("/api/wash/clusters/c-1").json()
    wa1 = next(m for m in one["members"] if m["wallet"] == WA)
    assert wa1["wash_share"] == pytest.approx(0.5) and wa1["net_tokens"] == pytest.approx(5.0)
    assert c.get("/api/wash/clusters/c-9").status_code == 404


def test_linked_group_detail(wash_client):
    d = wash_client.get("/api/wash/clusters/l-1").json()
    assert d["kind"] == "linked" and d["n_wallets"] == 2 and d["volume"] is None
    assert d["edges"][0]["lift"] == 500.0 and d["edges"][0]["n_markets"] == 5
    assert wash_client.get("/api/wash/clusters/l-9").status_code == 404


def test_edges_are_capped(wash_client):
    from undercurrent.api import wash

    rows = [{"cluster_id": "c-big", "market_id": "m1", "kind": "ring", "wallet_a": f"a{i}",
             "wallet_b": f"b{i}", "usd": float(i), "net_yes_tokens_a_to_b": 0.0,
             "net_no_tokens_a_to_b": 0.0, "gross_shares": 1.0} for i in range(wash.MAX_EDGES + 50)]
    write("wash_edges", rows)
    write("wash_clusters", [{"cluster_id": "c-big", "wallets": ["a0"], "n_wallets": 700,
                             "markets": ["m1"], "n_markets": 1, "volume": 1.0,
                             "cancellation": 1.0, "score": 1.0, "n_pairs": 0, "n_rings": 1}])
    d = wash_client.get("/api/wash/clusters/c-big").json()
    assert len(d["edges"]) == wash.MAX_EDGES and d["edges_total"] == wash.MAX_EDGES + 50
    assert d["edges"][0]["usd"] == float(wash.MAX_EDGES + 49)  # strongest first


def test_market_breakdown_and_eval(wash_client):
    d = wash_client.get("/api/markets/m1/wash").json()
    assert d["available"] and d["wash_usd"] == pytest.approx(300.0)
    assert d["adjusted_usd"] == pytest.approx(700.0) and d["round_trip_usd"] == 300.0
    assert d["top_pairs"][0]["n_matches"] == 3 and d["cluster_ids"] == ["c-1"]
    clean = wash_client.get("/api/markets/m3/wash").json()
    assert clean["available"] and clean["wash_usd"] == 0 and clean["top_pairs"] == []
    unknown = wash_client.get("/api/markets/m4/wash").json()  # exists, was not analysed
    assert unknown["available"] is False
    path = config.eval_path("wash_eval")
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps({"injection": {"n_patterns": 3}}))
    assert wash_client.get("/api/eval/wash").json()["injection"]["n_patterns"] == 3
