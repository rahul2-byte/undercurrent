"""Trader endpoints against fixture derived data (parquet written in code): the feed, the profile,
the optional wash file present and absent, and everything missing."""

from __future__ import annotations

import json

import pyarrow as pa
import pyarrow.parquet as pq
import pytest
from conftest import B

from undercurrent import config
from undercurrent.wallets.run import SCORE_COLUMNS

A1 = "0x" + "a1" * 20
A2 = "0x" + "a2" * 20
A3 = "0x" + "a3" * 20


def score_row(wallet, period="recent_2026", n=100, usd=1000.0, edge=0.2, q=0.01, tested=True,
              anom=0.5, reasons=()):
    return {
        "wallet": wallet, "period": period, "n_orders": n, "n_markets": 25, "usd": usd,
        "first_ts": B, "last_ts": B + 1000, "first_seen_ts": B - 100, "age_days": 5.0,
        "first_order_usd": 50.0, "fresh": False, "fresh_big_first": False, "hhi": 0.1,
        "top_share": 0.2, "pre_move_share": 0.05, "maker_share": 0.3,
        **{k: None for k, _ in SCORE_COLUMNS if k.startswith(("mo_", "se_", "t_", "edge_",
                                                              "hit_", "n_obs", "n_mkts"))},
        "mo_6h": None if edge is None else edge * 2, "se_6h": 0.1, "t_6h": 3.0, "edge_6h": edge,
        "edge_6h_lo": None if edge is None else edge - 0.1,
        "edge_6h_hi": None if edge is None else edge + 0.1, "hit_6h": 0.55,
        "edge_1h": 0.01, "edge_24h": 0.02,
        "n_obs_6h": n, "n_mkts_6h": 25, "roi_res": 0.1, "n_roi": 50, "eligible": tested,
        "p_perm": 0.001 if tested else None, "q_value": q if tested else None,
        "anom_score": 0.6, "anom_pct": anom, "reasons": list(reasons),
    }


ROWS = [
    score_row(A1, edge=0.5, q=0.02, anom=0.99, usd=5000.0, reasons=["6 h markout in the top 1%"]),
    score_row(A2, edge=0.1, q=0.4, anom=0.30, usd=9000.0),
    score_row(A3, n=7, edge=None, tested=False, anom=0.8, usd=100.0),
    score_row(A1, period="p1", edge=0.4, q=0.05),
]


def write_scores(rows=ROWS):
    schema = pa.schema([("wallet", pa.string()), ("period", pa.string()),
                        *[(n, t) for n, t in SCORE_COLUMNS], ("reasons", pa.list_(pa.string()))])
    t = pa.Table.from_pylist(rows).select(schema.names).cast(schema)
    pq.write_table(t, _mk(config.table_path("wallet_scores")))


def _mk(path):
    path.parent.mkdir(parents=True, exist_ok=True)
    return path


def write_markouts():
    rows = []
    for i in range(30):
        rows.append({
            "taker": A1, "market_id": "m1" if i % 2 else "m2", "window": "election_2024",
            "ts": B + i * 100, "block_number": (B + i * 100) // 2, "log_index": 1,
            "direction": 1 if i % 3 else -1, "usd": 100.0, "price": 0.4,
            "mo_5m": None, "mo_1h": 0.1, "mo_6h": 0.2 if i % 5 else None, "mo_24h": 0.3,
            "cut": 0, "res_ret": 1.5, "res_ts": B + 99999, "label": 1 if i == 29 else None})
    rows.append({**rows[0], "taker": A2, "ts": B + 5})
    t = pa.Table.from_pylist(rows).cast(pa.schema([
        ("taker", pa.string()), ("market_id", pa.string()), ("window", pa.string()),
        ("ts", pa.int64()), ("block_number", pa.int64()), ("log_index", pa.int64()),
        ("direction", pa.int8()), ("usd", pa.float32()), ("price", pa.float32()),
        ("mo_5m", pa.float32()), ("mo_1h", pa.float32()), ("mo_6h", pa.float32()),
        ("mo_24h", pa.float32()), ("cut", pa.uint8()), ("res_ret", pa.float32()),
        ("res_ts", pa.int64()), ("label", pa.int8())]))
    pq.write_table(t, _mk(config.table_path("order_markouts")))
    reasons = [{"market_id": r["market_id"], "block_number": r["block_number"],
                "log_index": 1, "taker": A1, "reasons": ["order was 6x the market's p99"]}
               for r in rows[-3:-1]]
    pq.write_table(pa.Table.from_pylist(reasons), _mk(config.table_path("trade_scores")))


def test_files_missing_feed_is_empty_and_profile_404(client):
    r = client.get("/api/wallets")
    assert r.status_code == 200 and r.json()["total"] == 0 and r.json()["items"] == []
    assert client.get(f"/api/wallets/{A1}").status_code == 404
    assert client.get("/api/eval/traders").status_code == 404


def test_feed_sorts_filters_and_pages(client):
    write_scores()
    d = client.get("/api/wallets").json()
    assert d["total"] == 3 and d["period"] == "recent_2026"
    assert [i["wallet"] for i in d["items"]] == [A1, A3, A2]
    assert d["items"][0]["reasons"] == ["6 h markout in the top 1%"]
    assert [i["wallet"] for i in client.get("/api/wallets?sort=volume").json()["items"]] == [
        A2, A1, A3]
    edge = client.get("/api/wallets?sort=edge").json()
    assert [i["wallet"] for i in edge["items"]] == [A1, A2]  # A3 has no edge
    sig = client.get("/api/wallets?significant_only=true").json()
    assert [i["wallet"] for i in sig["items"]] == [A1]
    assert client.get("/api/wallets?min_orders=50").json()["total"] == 2
    assert client.get("/api/wallets?min_orders=8").json()["total"] == 2
    assert client.get(f"/api/wallets?q={A2[:6].upper()}").json()["total"] == 1  # prefix, any case
    assert client.get("/api/wallets?q=%25").json()["total"] == 0  # LIKE wildcards are escaped
    assert client.get("/api/wallets?window=p1").json()["items"][0]["wallet"] == A1
    page = client.get("/api/wallets?limit=1&offset=1").json()
    assert page["total"] == 3 and len(page["items"]) == 1
    assert client.get("/api/wallets?sort=hack;drop").status_code == 422
    assert client.get("/api/wallets?window=nope").status_code == 422


def test_profile_with_and_without_wash_file(client):
    write_scores()
    write_markouts()
    d = client.get(f"/api/wallets/{A1.upper()}").json()
    assert d["wallet"] == A1
    assert [p["period"] for p in d["periods"]] == ["p1", "recent_2026"]
    top = d["periods"][1]
    assert top["edge"] == 0.5 and top["q_value"] == 0.02
    assert "unlikely to be luck" in top["verdict"]
    assert d["wash"] == {"available": False, "wash_usd": None, "wash_share": None,
                         "cluster_id": None, "linked_group_id": None}
    assert {m["market_id"] for m in d["markets"]} == {"m1", "m2"}
    assert d["markets"][0]["usd"] == 1500.0
    assert len(d["orders"]) == 25 and d["orders"][0]["ts"] > d["orders"][-1]["ts"]
    assert any(o["reasons"] for o in d["orders"])
    times = [p["time"] for p in d["series"]]
    assert times == sorted(set(times)) and len(times) > 5
    # not-significant wallets are told so in plain words
    d2 = client.get(f"/api/wallets/{A2}").json()
    assert d2["periods"][0]["verdict"].startswith("Edge not distinguishable from luck")
    assert d2["orders"] and len(d2["orders"]) == 1
    # wash file present: its fields appear
    pq.write_table(pa.table({"wallet": [A1], "wash_usd": [123.0], "wash_share": [0.25],
                             "cluster_id": ["c7"], "linked_group_id": ["g2"]}),
                   _mk(config.table_path("wallet_wash")))
    w = client.get(f"/api/wallets/{A1}").json()["wash"]
    assert w == {"available": True, "wash_usd": 123.0, "wash_share": 0.25, "cluster_id": "c7",
                 "linked_group_id": "g2"}
    w2 = client.get(f"/api/wallets/{A2}").json()["wash"]
    assert w2["available"] is True and w2["wash_usd"] is None


def test_untested_wallet_verdict_and_bad_addresses(client):
    write_scores()
    write_markouts()
    d = client.get(f"/api/wallets/{A3}").json()
    assert d["periods"][0]["verdict"].startswith("Too little activity")
    assert client.get("/api/wallets/not-an-address").status_code == 404
    assert client.get("/api/wallets/0xabc'; DROP TABLE x;--").status_code == 404
    assert client.get("/api/wallets/0x" + "ff" * 20).status_code == 404


def test_eval_endpoint(client):
    path = config.eval_path("traders_eval")
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps({"params": {"primary_horizon_h": 6}}))
    assert client.get("/api/eval/traders").json()["params"]["primary_horizon_h"] == 6


@pytest.mark.parametrize("path", ["/api/wallets", "/api/eval/traders"])
def test_new_routes_are_read_only(client, path):
    assert client.post(path).status_code == 405
