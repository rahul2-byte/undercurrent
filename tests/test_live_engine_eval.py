"""The live evaluation on the synthetic warehouse: the same checks as on real data, so a broken
query shows up here and not after a long replay."""

from __future__ import annotations

import pyarrow as pa
import pyarrow.parquet as pq
import pytest
from test_live_engine import END, S, dataset, params, replay  # noqa: F401 (dataset: fixture)

from undercurrent import config
from undercurrent.live import engine_eval
from undercurrent.moves import core as moves_core
from undercurrent.moves import run as moves_run


def move(mid, start, end, direction="up", block=1):
    return {"market_id": mid, "direction": direction, "start_ts": start, "end_ts": end,
            "start_block": block, "start_log_index": 0}


def test_moves_are_matched_one_to_one():
    batch = [move("a", 100, 200, block=1), move("a", 5000, 6000, block=2), move("b", 0, 10)]
    live = [move("a", 100, 900, block=1), move("a", 5100, 5900, block=7),
            move("a", 5200, 5300, block=8), move("b", 0, 10, "down")]
    assert engine_eval.match_moves(batch, live) == [(0, 0, "exact"), (1, 1, "overlap")]


def batch_outputs(monkeypatch):
    """The batch files the comparison reads, made with the batch functions."""
    small = params()  # the fixture markets use the same small universe as the replay
    monkeypatch.setattr(engine_eval.moves_core, "MoveParams", lambda: small)
    con = moves_run.open_reader()
    found = []
    for k, mid in enumerate(("up", "back", "wash")):
        trades = moves_run.load_trades(con, [{"market_id": mid, "win": "recent_2026"}])[0]
        for m in moves_core.detect(trades, small):
            m.update(market_id=mid, window="recent_2026", move_id=f"{k}-{m['start_block']}")
            found.append({c: m[c] for c, _ in moves_run.MOVE_COLUMNS})
    con.close()
    moves_run._write_parquet(found, moves_run.MOVE_COLUMNS, config.moves_path(), ["market_id"])
    live = pa.concat_tables([pq.read_table(p) for p in sorted(
        (config.live_dir() / "ev" / "record").glob("orders-*.parquet"))])
    pq.write_table(pa.table({
        "market_id": live["market_id"], "block_number": live["block"],
        "log_index": live["log_index"], "ts": live["ts"], "usd": live["usd"],
        "price": live["vwap"], "score_a": live["score_a"], "prob_b": live["prob_b"],
        "reasons": live["reasons"]}), config.trade_scores_path())
    pq.write_table(pa.table({"market_id": ["wash"], "self_usd": [0.0],
                             "round_trip_usd": [4800.0], "ring_usd": [0.0]}),
                   config.wash_path("market_wash"))


def test_every_comparison_runs(dataset, monkeypatch):  # noqa: F811
    summary = replay("ev", fresh=True, record=True)
    replay("ev-wh", fresh=True, metadata="warehouse")  # before `params` is replaced below
    batch_outputs(monkeypatch)

    moves = engine_eval.moves_parity("ev", S, END)
    assert moves["batch_moves"] >= 2 and moves["matched"] >= 2
    assert sum(moves["batch_only"].values()) == moves["batch_moves"] - moves["matched"]
    assert sum(moves["live_only"].values()) == moves["live_moves"] - moves["matched"]

    scores = engine_eval.scores_parity("ev", S, END)
    assert scores["joined"] == scores["live_scored_orders"] == summary["orders_scored"]
    assert scores["score_a_share_within_1e6"] == 1 and scores["batch_only"] == 0
    assert scores["reasons_identical_share"] == 1

    feats = engine_eval.features_parity("ev", S, END, n_markets=10)
    assert feats["orders_compared"] == summary["orders_scored"]
    assert all(f["defined_on_one_side_only"] == 0 and f["max_abs_diff"] < 1e-4
               for f in feats["features"].values())

    wash = engine_eval.wash_parity("ev", S, END)
    assert wash["live_wash_usd"] == pytest.approx(wash["batch_wash_usd"], rel=0.01)

    stats = engine_eval.alert_stats("ev", S, END)
    assert stats["alerts_total"] == {"move": summary["alerts"]["move"], "order": 1, "wash": 1}
    assert stats["final_kind"]["information"] >= 1
    speed = engine_eval.speed("ev", S, END)
    assert speed["speed_margin_over_live"] > 0 and speed["new_per_day"]["markets"] >= 0

    diff = engine_eval.mode_difference("ev", "ev-wh")
    assert diff["alerts_in_both"] >= 3 and diff["only_in_chain_run"] == 0
