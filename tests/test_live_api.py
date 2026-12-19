"""The live endpoints: empty states, filters, paging, one alert, the chart series, health and the
evaluation files. Runs are built with the engine's own `Store`; nothing is replayed."""

from __future__ import annotations

import json
import sqlite3

import pyarrow as pa
import pytest
from conftest import R0

from undercurrent import config
from undercurrent.live import runner
from undercurrent.live.store import Store
from undercurrent.live.types import TRADE_SCHEMA

A, B = "0x" + "a" * 40, "0x" + "b" * 40
NOW = R0 + 10_000


def add(store, rid, type_, market, created, *, status="final", severity=1, updated=None, **payload):
    store.upsert_alert(rid, type_, market, created, created - 60, updated or created, status,
                       severity, payload)


@pytest.fixture
def run(client):
    store = Store("live", min_free_gb=0)
    add(store, "move:a", "move", "m1", NOW, status="open", kind="pending", delta_pp=12.0,
        p_before=0.4, p_end=0.52, usd_volume=900.0, n_wallets=5, direction="up",
        detection_delay_s=171, end_ts=NOW - 10, question="Will it\x00 rain\u202e?\n" + "x" * 400,
        history=[[NOW, "detected"]])
    add(store, "move:b", "move", "c:0xabc", NOW + 1, kind="resolution", delta_pp=40.0,
        severity=3, question=None, unnamed=True)
    add(store, "move:c", "move", "m1", NOW + 2, kind="reverted", restarted=True, updated=NOW + 50)
    add(store, "move:d", "move", "m1", NOW + 3, status="withdrawn", kind="pending",
        history=[[NOW, "detected"], [NOW + 3, "withdrawn: merged into another move"]])
    add(store, "order:e", "order", "m1", NOW + 4, usd=5000.0, taker=A, direction="yes_down",
        severity=2, reasons=["larger than usual"], unusual_score=0.9999)
    add(store, "wash:f", "wash", "m2", NOW + 5, kind="pair", usd=700.0, wallets=[A, B],
        n_wallets=2)
    store.set_state(NOW - 100, 500, NOW + 60, {"fills": 1234})
    for i in range(10):
        store.health(NOW + 60 * i, 100, 3.0, 0.01, 0)
    fills = [{**dict.fromkeys(TRADE_SCHEMA.names), "timestamp": NOW - 120 + 30 * i,
              "block_number": i, "log_index": i, "market_id": "m1", "yes_price": 0.4 + i / 100,
              "usd_amount": 10.0, "token_amount": 20.0} for i in range(8)]
    store.write_trades(NOW // 3600 * 3600, [pa.Table.from_pylist(fills, schema=TRADE_SCHEMA)])
    store.close()
    return client


def ids(page):
    return [a["id"] for a in page["items"]]


def test_nothing_to_show_is_not_an_error(client):
    assert client.get("/api/live/runs").json() == []
    s = client.get("/api/live/status").json()
    assert not s["exists"] and s["run"] is None
    assert not client.get("/api/live/status?run=nope").json()["exists"]
    assert client.get("/api/live/status?run=../../etc").status_code == 200
    page = client.get("/api/live/alerts?run=nope").json()
    assert page["items"] == [] and page["next_cursor"] is None
    assert client.get("/api/live/health").json()["points"] == []
    assert client.get("/api/live/alerts/x").status_code == 404
    for name in ("live", "chain", "drift"):
        assert client.get(f"/api/eval/{name}").status_code == 404


def test_a_run_without_tables_is_empty(client):
    directory = config.live_dir() / "half"
    directory.mkdir(parents=True)
    (directory / "live.db").write_bytes(b"not a database")
    assert client.get("/api/live/status?run=half").json()["counts"] == {}
    assert client.get("/api/live/alerts?run=half").json()["items"] == []


def test_feed_filters(run):
    page = run.get("/api/live/alerts").json()
    assert ids(page) == ["wash:f", "order:e", "move:d", "move:c", "move:b", "move:a"]
    assert page["run"] == "live" and page["updated_through"] == NOW + 50
    for query, want in (
        ("type=move", ["move:d", "move:c", "move:b", "move:a"]),
        ("status=open", ["move:a"]),
        ("kind=resolution", ["move:b"]),
        ("kind=pair", ["wash:f"]),
        ("min_severity=2", ["order:e", "move:b"]),
        ("market=m2", ["wash:f"]),
        ("hide_resolution=true&hide_reverted=true&hide_withdrawn=true",
         ["wash:f", "order:e", "move:a"]),
    ):
        assert ids(run.get(f"/api/live/alerts?{query}").json()) == want, query
    assert run.get("/api/live/alerts?type=other").status_code == 422
    assert run.get("/api/live/alerts?cursor=zz").status_code == 422


def test_paging_and_updates_since(run):
    seen, cursor = [], ""
    while True:
        page = run.get(f"/api/live/alerts?limit=4{cursor}").json()
        seen += ids(page)
        if not page["next_cursor"]:
            break
        cursor = f"&cursor={page['next_cursor']}"
    assert seen == ids(run.get("/api/live/alerts").json())
    page = run.get(f"/api/live/alerts?updated_since={NOW + 4}&limit=1").json()
    assert ids(page) == ["order:e"]  # oldest change first
    rest = run.get(f"/api/live/alerts?updated_since={NOW + 4}&cursor={page['next_cursor']}").json()
    assert ids(rest) == ["wash:f", "move:c"]


def test_alert_fields_are_cleaned_and_labelled(run):
    by_id = {a["id"]: a for a in run.get("/api/live/alerts").json()["items"]}
    a = by_id["move:a"]
    assert a["question"].startswith("Will it rain ?") and len(a["question"]) == 300
    assert "\x00" not in a["question"] and "\u202e" not in a["question"]
    assert a["market_known"] and a["delay_s"] == 171 and not a["limited_history"]
    assert not by_id["move:b"]["market_known"] and by_id["move:b"]["unnamed"]
    assert by_id["move:c"]["restarted"]
    assert by_id["move:d"]["withdrawn_reason"] == "merged into another move"
    assert by_id["order:e"]["direction"] == "down" and by_id["order:e"]["delay_s"] == 60


def test_detail_wallet_links_and_series(run):
    d = run.get("/api/live/alerts/order:e").json()
    assert d["payload"]["reasons"] == ["larger than usual"]
    assert d["wallets"] == [{"address": A, "known": False}]  # no trader scores in this folder
    assert d["alert"]["market_known"]
    s = run.get("/api/live/alerts/move:a/series").json()
    assert s["series"] and s["complete_through"] == NOW - 120 + 30 * 7
    assert sum(p["n_trades"] for p in s["series"]) == 8
    assert s["start_ts"] == NOW - 60 and s["end_ts"] == NOW - 10
    assert run.get("/api/live/alerts/move:b/series").json()["series"] == []


def test_status_and_health(run):
    s = run.get("/api/live/status").json()
    assert s["exists"] and s["source"] == "replay" and s["engine"] == "stopped"
    assert s["last_block"] == 500 and s["fills"] == 1234 and s["behind_s"] is None
    assert s["counts"] == {"move": 4, "order": 1, "wash": 1} and s["withdrawn"] == 1
    assert s["move_kinds"] == {"pending": 1, "resolution": 1, "reverted": 1}
    assert s["fills_per_minute"] == 100.0
    assert len(run.get("/api/live/health?minutes=3").json()["points"]) == 3
    assert run.get("/api/live/runs").json() == [{
        "name": "live", "source": "replay", "engine": "stopped", "last_ts": NOW + 60,
        "alerts": 6}]


def test_a_live_run_marks_limited_history_and_catch_up(run):
    directory = config.live_dir() / "live"
    runner.write_meta(directory, {
        "source": "polygon", "phase": "live", "mode": "quick", "start_ts": NOW - 100,
        "full_history_ts": NOW + 2, "catchup_spans": [[NOW + 4, NOW + 5]],
        "last_batch_wall": 0, "clock_offset_s": 0})
    by_id = {a["id"]: a for a in run.get("/api/live/alerts").json()["items"]}
    assert by_id["move:b"]["limited_history"] and not by_id["move:c"]["limited_history"]
    assert by_id["wash:f"]["limited_history"]  # same UTC day as the start
    assert [i for i, a in by_id.items() if a["caught_up"]] == ["order:e"]
    s = run.get("/api/live/status").json()
    assert s["source"] == "live" and s["engine"] == "stopped" and s["behind_s"] > 0
    assert s["limited_history_until"] == NOW + 2
    with runner.file_lock(directory / "run.lock", "test"):
        assert run.get("/api/live/status").json()["engine"] == "running"
        with sqlite3.connect(directory / "live.db") as db:  # alive, but silent for too long
            db.execute("UPDATE engine_state SET updated_wall = 0")
        assert run.get("/api/live/status").json()["engine"] == "stalled"


def test_gaps_are_visible_in_status_and_health(run):
    runner.write_meta(config.live_dir() / "live", {
        "source": "polygon", "phase": "live", "late_gaps": 1, "late_gap_ranges": [[10, 19]],
        "unaudited": 2, "unaudited_blocks": 150, "unaudited_ranges": [[30, 79], [100, 199]],
        "node": {"errors": 3}, "starts": [1.0, 2.0]})
    s = run.get("/api/live/status").json()
    assert (s["late_gaps"], s["unaudited"], s["unaudited_blocks"]) == (1, 2, 150)
    assert (s["node_errors"], s["starts"]) == (3, 2)
    h = run.get("/api/live/health").json()
    assert h["late_gap_ranges"] == [[10, 19]]
    assert h["unaudited_ranges"] == [[30, 79], [100, 199]]


def test_evaluation_files_are_served(client):
    folder = config.derived_dir() / "eval"
    folder.mkdir(parents=True)
    for name, path in (("live", "live_eval.json"), ("chain", "chain_eval.json"),
                       ("drift", "drift.json")):
        (folder / path).write_text(json.dumps({"name": name}))
        assert client.get(f"/api/eval/{name}").json() == {"name": name}
    (folder / "drift.json").write_text("{broken")
    assert client.get("/api/eval/drift").status_code == 404
