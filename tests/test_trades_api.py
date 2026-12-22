"""Trade-score endpoints against fixture derived data (parquet written in code), and with the
files missing. Nothing here reads the real data directory."""

from __future__ import annotations

import json

import pyarrow as pa
import pyarrow.parquet as pq
import pytest
from conftest import B
from test_moves_api import write_moves

from undercurrent import config
from undercurrent.trades.core import V2_FROM_TS
from undercurrent.trades.run import SCORES_SCHEMA


def order(market_id, ts, direction=1, usd=100.0, a=0.5, b=0.01, reasons=(), window="election_2024",
          label=0, split="train", taker="0xw", log_index=1):
    return {
        "market_id": market_id, "window": window, "ts": ts, "block_number": ts // 2,
        "log_index": log_index, "taker": taker, "direction": direction, "usd": usd,
        "price": 0.5, "n_fills": 1, "label": label, "split": split, "score_a": a, "prob_b": b,
        "reasons": list(reasons),
    }


ORDERS = [
    order("m1", B - 3000, usd=500.0, a=0.99, b=0.90, reasons=["wallet's first order in our data"],
          taker="0xnew"),
    order("m1", B - 6000, usd=50.0, a=0.40, b=0.50),
    order("m1", B - 30000, usd=900.0, a=0.97, b=0.95),            # more than 6 h before the move
    order("m1", B - 1000, direction=-1, usd=70.0, a=0.60, b=0.80),  # the other direction
    order("m1", B + 10, usd=10.0, a=0.10, b=0.30),                  # the start trade's own order
    order("m1", B + 100, usd=20.0, a=0.20, b=0.20),                 # after the start
    order("m2", B + 20, usd=5.0, a=0.95, b=0.05, label=None, window="recent_2026", split="test"),
]


def write_scores(rows=ORDERS):
    path = config.table_path("trade_scores")
    path.parent.mkdir(parents=True, exist_ok=True)
    pq.write_table(pa.Table.from_pylist(rows, schema=SCORES_SCHEMA), path)


@pytest.fixture
def scored_client(client):
    write_scores()
    write_moves()
    return client


def test_everything_works_without_derived_files(client):
    assert not config.table_path("trade_scores").exists()
    page = client.get("/api/unusual-trades").json()
    assert page["total"] == 0 and page["items"] == []
    assert client.get("/api/markets/m1/unusual-trades").json() == {
        "market_id": "m1", "model": "a", "orders": []}
    assert client.get("/api/markets/nope/unusual-trades").status_code == 404
    assert client.get("/api/eval/trade-anomaly").status_code == 404
    write_moves()
    d = client.get("/api/moves/aaaa000000000001").json()
    assert d["pre_move_orders"] == []  # moves exist, scores do not


def test_feed_orders_by_model_and_filters(scored_client):
    c = scored_client
    a = c.get("/api/unusual-trades?model=a").json()
    assert a["total"] == 7 and a["model"] == "a"
    assert [round(x["score_a"], 2) for x in a["items"][:3]] == [0.99, 0.97, 0.95]
    assert a["items"][0]["question"] == "Will Alice win the 100% race?"
    assert a["items"][0]["reasons"] == ["wallet's first order in our data"]
    assert a["items"][-1]["label"] in (0, 1) and a["items"][2]["market_id"] == "m2"
    b = c.get("/api/unusual-trades?model=b").json()
    assert [round(x["prob_b"], 2) for x in b["items"][:3]] == [0.95, 0.90, 0.80]
    assert c.get("/api/unusual-trades?window=recent_2026").json()["total"] == 1
    assert c.get("/api/unusual-trades?min_usd=400").json()["total"] == 2
    assert c.get("/api/unusual-trades?q=BOB").json()["total"] == 1       # market m2, any case
    assert c.get("/api/unusual-trades?q=100%25").json()["total"] == 6    # '%' matched literally
    assert c.get("/api/unusual-trades?q=%25%25").json()["total"] == 0
    p2 = c.get("/api/unusual-trades?model=a&limit=2&offset=2").json()
    assert p2["total"] == 7 and len(p2["items"]) == 2
    assert round(p2["items"][0]["score_a"], 2) == 0.95
    assert c.get("/api/unusual-trades?model=c").status_code == 422
    assert c.get("/api/unusual-trades?limit=0").status_code == 422
    # an undefined label comes back as null, not as 0
    nulls = [x for x in a["items"] if x["market_id"] == "m2"]
    assert nulls[0]["label"] is None and nulls[0]["split"] == "test"


def test_market_endpoint(scored_client):
    r = scored_client.get("/api/markets/m1/unusual-trades?model=b&limit=3").json()
    assert [round(o["prob_b"], 2) for o in r["orders"]] == [0.95, 0.90, 0.80]
    assert scored_client.get("/api/markets/m1/unusual-trades?min_usd=1000").json()["orders"] == []
    assert scored_client.get("/api/markets/m3/unusual-trades").json()["orders"] == []


def test_move_detail_lists_orders_before_the_start(scored_client):
    d = scored_client.get("/api/moves/aaaa000000000001").json()
    pre = d["pre_move_orders"]
    # up move: same-direction orders in the 6 h before, strictly before the start trade,
    # best prob_b first; the 8-hour-old order, the down order, the start order and later ones go
    assert [round(o["prob_b"], 2) for o in pre] == [0.90, 0.50]
    assert pre[0]["minutes_before"] == pytest.approx((B + 10 - (B - 3000)) / 60)
    assert pre[0]["reasons"] == ["wallet's first order in our data"]
    assert pre[0]["taker"] == "0xnew"
    down = scored_client.get("/api/moves/aaaa000000000002").json()["pre_move_orders"]
    assert [(o["direction"], round(o["prob_b"], 2)) for o in down] == [(-1, 0.80)]
    m2 = scored_client.get("/api/moves/aaaa000000000003").json()["pre_move_orders"]
    assert [(o["market_id"], o["label"]) for o in m2] == [("m2", None)]  # other markets stay out


def test_eval_endpoint(scored_client):
    path = config.eval_path("trade_anomaly_eval")
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps({"test": {"orders": 5}}))
    assert scored_client.get("/api/eval/trade-anomaly").json()["test"]["orders"] == 5


def write_premove(rows):
    """The rebuilt model's file: the same rows with its probability, the old one kept."""
    schema = SCORES_SCHEMA.append(pa.field("prob_first", pa.float64()))
    pq.write_table(pa.Table.from_pylist(rows, schema=schema), config.table_path("premove_scores"))


def test_premove_list_uses_the_rebuilt_model_when_it_exists(scored_client):
    c = scored_client
    old = c.get("/api/unusual-trades?model=b").json()
    assert old["premove_model"] == "first" and old["from_ts"] is None
    late = [{**order("m2", V2_FROM_TS + 60 * i, b=p, window="recent_2026", split="test"),
             "prob_first": q} for i, (p, q) in enumerate([(0.2, 0.9), (0.7, 0.1)])]
    write_premove(late)
    new = c.get("/api/unusual-trades?model=b&window=election_2024").json()
    assert new["premove_model"] == "rebuilt" and new["from_ts"] == V2_FROM_TS
    got = [(round(x["prob_b"], 3), x["prob_first"]) for x in new["items"]]
    assert got == [(0.7, 0.1), (0.2, 0.9)]
    # the unusual list stays on the full file; a market without rebuilt scores keeps the old ones
    assert c.get("/api/unusual-trades?model=a").json()["total"] == 7
    m2 = c.get("/api/markets/m2/unusual-trades?model=b").json()["orders"]
    assert [round(x["prob_b"], 3) for x in m2] == [0.7, 0.2]
    m1 = c.get("/api/markets/m1/unusual-trades?model=b").json()["orders"]
    assert round(m1[0]["prob_b"], 3) == 0.95 and m1[0]["prob_first"] is None
    # this move lies before the rebuilt file, so its orders come from the first model
    d = c.get("/api/moves/aaaa000000000001").json()
    assert [round(x["prob_b"], 3) for x in d["pre_move_orders"]] == [0.90, 0.50]


def test_premove_eval_endpoint(client):
    assert client.get("/api/eval/premove").status_code == 404
    path = config.eval_path("premove_eval")
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps({"orders": 3}))
    assert client.get("/api/eval/premove").json() == {"orders": 3}
