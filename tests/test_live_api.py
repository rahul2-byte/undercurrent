"""The live endpoints, on runs built with the engine's own store and thread book."""

import sqlite3
import time

import pytest
from test_live_threads import T0, Moves, Oracle, market, move, scored, stands

from undercurrent import config
from undercurrent.live import runner
from undercurrent.live.store import Store
from undercurrent.live.threads import ThreadBook
from undercurrent.trades.core import HORIZON_S


@pytest.fixture
def board(client):
    store, book, m = Store("day", min_free_gb=0), ThreadBook(), market()
    book.look(scored(m, T0), Moves(), Oracle(0.9), store, T0)
    stands(book, move(T0 + 1_800, rid="move:1"), store, T0 + 2_000)
    book.look(scored(m, T0), Moves(), Oracle(0.85), store, T0 + 9_000)
    stands(book, move(T0 + 60_000, rid="move:2"), store, T0 + 60_100)  # too late: false
    stands(book, move(T0 + 90_000, rid="move:3"), store, T0 + 90_100)  # nobody forecast it
    store.set_state(T0 - 100, 5, T0 + 90_100, {"markets_watched": 7})
    store.close()
    return client


def test_an_empty_board_is_not_an_error(client):
    assert client.get("/api/live/runs").json() == []
    b = client.get("/api/live/board").json()
    assert b["run"] is None and b["record"]["precision"] is None and b["pulse"] == []
    assert client.get("/api/live/threads").json() == []
    assert client.get("/api/live/threads/x").status_code == 404
    assert client.get("/api/live/verify").json()["posts"] == 0


def test_the_record_counts_hits_and_misses_alike(board):
    b = board.get("/api/live/board?run=day").json()
    r = b["record"]
    assert (r["true"], r["false"], r["missed"], r["open"]) == (1, 1, 1, 0)
    assert r["precision"] == 0.5 and r["recall"] == 0.5 and r["lead_median_s"] == 1_800
    assert b["markets_watched"] == 7 and b["speak_at"] == 0.8


def test_the_share_waits_for_the_time_to_be_up(client):
    """One hit after 30 minutes and one open forecast is not "100% right"."""
    store, book, m = Store("day", min_free_gb=0), ThreadBook(), market()
    book.look(scored(m, T0), Moves(), Oracle(0.9), store, T0)
    stands(book, move(T0 + 1_800), store, T0 + 2_000)
    store.set_state(T0 - 100, 5, T0 + 2_000, {})
    store.close()
    b = client.get("/api/live/board?run=day").json()
    assert b["record"]["true"] == 1 and b["record"]["precision"] is None
    assert [p["market_id"] for p in b["pulse"]] == ["m1"] and b["pulse"][0]["p"] == 0.9


def test_threads_filter_and_one_reads_like_a_conversation(board):
    all_ = board.get("/api/live/threads?run=day").json()
    assert [t["status"] for t in all_] == ["missed", "false", "true"]
    hits = board.get("/api/live/threads?run=day&status=true,open").json()
    assert len(hits) == 1 and hits[0]["in_time"] and hits[0]["posts"] == 2
    d = board.get(f"/api/live/threads/{hits[0]['id']}?run=day").json()
    assert [p["kind"] for p in d["posts"]] == ["opened", "hit"]
    assert d["posts"][1]["body"]["lead_s"] == 1_800
    assert d["prices"] and all(T0 - 3 * 3600 <= t <= T0 + HORIZON_S + 3600 for t, _ in d["prices"])
    assert board.get("/api/live/verify?run=day").json()["broken_at"] is None


def test_forecasts_written_late_are_shown_but_not_counted(board, tmp_path):
    """The same run, said to follow the chain: its posts were written long after the trades."""
    runner.write_meta(runner.run_dir("day"), {"source": "polygon", "phase": "stopped"})
    r = board.get("/api/live/board?run=day").json()["record"]
    assert r["late"] == 2 and r["precision"] is None and r["missed"] == 0
    assert not any(t["in_time"] for t in board.get("/api/live/threads?run=day").json())


def test_a_broken_run_is_empty(client):
    directory = config.live_dir() / "half"
    directory.mkdir(parents=True)
    (directory / "live.db").write_bytes(b"not a database")
    assert client.get("/api/live/board?run=half").json()["pulse"] == []
    assert client.get("/api/live/board?run=../../etc").status_code == 200


def test_the_board_says_whether_it_is_live_and_how_far_behind(board):
    assert board.get("/api/live/runs").json() == [{
        "name": "day", "source": "replay", "engine": "stopped", "last_ts": T0 + 90_100}]
    b = board.get("/api/live/board?run=day").json()
    assert b["behind_s"] is None  # a replay has no clock to be behind of
    directory = runner.run_dir("day")
    runner.write_meta(directory, {"source": "polygon", "phase": "live", "clock_offset_s": 0,
                                  "last_batch_wall": time.time()})
    with runner.file_lock(directory / "run.lock", "test"):
        b = board.get("/api/live/board?run=day").json()
        assert (b["source"], b["engine"], b["phase"]) == ("live", "running", "live")
        assert b["behind_s"] is not None
        runner.write_meta(directory, {"source": "polygon", "phase": "live", "clock_offset_s": 0,
                                      "last_batch_wall": 0})
        with sqlite3.connect(directory / "live.db") as db:  # alive, but silent for too long
            db.execute("UPDATE engine_state SET updated_wall = 0")
        assert board.get("/api/live/board?run=day").json()["engine"] == "stalled"
