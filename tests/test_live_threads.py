"""Prediction threads: when one opens, how it is settled, and that nothing can be edited later."""

import json
import sqlite3

import numpy as np
import pytest

from undercurrent.live import forecast as fc
from undercurrent.live import store as st
from undercurrent.live.engine_state import FILL, Market
from undercurrent.live.threads import GRACE_S, HOLD_S, QUIET_S, ThreadBook
from undercurrent.trades import context
from undercurrent.trades.core import HORIZON_S

T0 = 1_796_700_000 // 60 * 60


class Moves:
    def __init__(self):
        self.records = {}


class Oracle:
    """A forecaster that says what it is told."""

    def __init__(self, p=0.9):
        self.p = p

    def probability(self, rows):
        return np.full(len(rows), self.p)

    def why(self, row):
        return [["pace", 0.3]]


@pytest.fixture
def store(tmp_path):
    s = st.Store("t", tmp_path, min_free_gb=0)
    yield s
    s.close()


def market(price=0.5, ts=T0):
    m = Market(0, "m1", True, None, "Will Alice win?")
    rows = np.zeros(50, FILL)
    rows["ts"] = np.linspace(ts - 90_000, ts - 60, 50).astype(int)
    rows["block"], rows["p"], rows["usd"] = np.arange(50), price, 10
    m.add_fills(rows)
    return m


def scored(m, ts):
    names = (*fc.ORDER_INPUTS, "side_price_logit")
    return {"markets": [m], "cols": {"ts": np.array([ts]), **{k: np.array([0.1]) for k in names}}}


def move(start, status="open", kind="pending", rid="move:1"):
    return {"id": rid, "market_id": "m1", "event_ts": start, "status": status, "payload": {
        "direction": "up", "delta_pp": 12.0, "p_before": 0.5, "p_end": 0.62, "kind": kind,
        "usd_volume": 500.0, "question": "Will Alice win?"}}


def stands(book, row, store, now):
    """A move heard of ten minutes ago that still stands."""
    book.on_move(row, store, now - HOLD_S)
    book.tick({f"m{i}": market() for i in range(1, 6)}, store, now)


def threads(store):
    cols = [*st.THREAD_COLS, "result"]
    return [dict(zip(cols, r, strict=True)) for r in store.db.execute(
        f"SELECT {', '.join(cols)} FROM threads ORDER BY opened_ts")]


def kinds(store):
    return [r[0] for r in store.db.execute("SELECT kind FROM posts ORDER BY seq")]


@pytest.fixture
def opened(store):
    book, m = ThreadBook(), market()
    book.look(scored(m, T0), Moves(), Oracle(), store, T0)
    return book, m


def test_a_thread_opens_only_when_sure_and_once_per_market(store, opened):
    book, m = opened
    assert [t["status"] for t in threads(store)] == ["open"] and kinds(store) == ["opened"]
    body = json.loads(store.db.execute("SELECT body FROM posts").fetchone()[0])
    assert body["p"] == 0.9 and body["due_ts"] == T0 + HORIZON_S and body["why"] == [["pace", 0.3]]
    book.look(scored(m, T0 + 60), Moves(), Oracle(), store, T0 + 60)
    assert len(threads(store)) == 1  # one open forecast per market
    quiet = ThreadBook()
    quiet.look(scored(m, T0), Moves(), Oracle(0.79), store, T0 + 1)
    assert not quiet.open
    assert store.db.execute("SELECT p FROM pulse").fetchone()[0] == 0.79  # but it is on the board


def test_no_forecast_in_the_middle_of_a_move(store):
    book, m, moves = ThreadBook(), market(), Moves()
    moves.records["m1"] = [{"status": "open", "end_ts": T0 - 60}]
    book.look(scored(m, T0), moves, Oracle(), store, T0)
    assert not book.open and store.db.execute("SELECT moving FROM pulse").fetchone()[0] == 1


def test_a_move_in_time_makes_it_true_and_its_kind_is_added_later(store, opened):
    book, m = opened
    stands(book, move(T0 + 3_000), store, T0 + 3_200)
    t = threads(store)[0]
    assert t["status"] == "true" and json.loads(t["result"])["lead_s"] == 3_000
    book.on_move(move(T0 + 3_000, "final", "information"), store, T0 + 30_000)
    assert kinds(store) == ["opened", "hit", "settled"]
    assert json.loads(threads(store)[0]["result"])["kind"] == "information"
    # a closed thread keeps its market quiet for an hour, then a new one may open
    book.look(scored(m, T0), Moves(), Oracle(), store, T0 + 3_200 + QUIET_S - 60)
    assert len(threads(store)) == 1
    book.look(scored(m, T0), Moves(), Oracle(), store, T0 + 3_200 + QUIET_S)
    assert len(threads(store)) == 2


def test_a_move_that_had_already_begun_does_not_count(store, opened):
    book, _ = opened
    stands(book, move(T0 - 30), store, T0 + 300)
    assert threads(store)[0]["status"] == "void" and kinds(store) == ["opened", "void"]


def test_a_move_taken_back_within_minutes_is_never_posted(store, opened):
    book, m = opened
    book.on_move(move(T0 + 3_000), store, T0 + 3_200)
    book.tick({"m1": m}, store, T0 + 3_260)
    book.on_move(move(T0 + 3_000, "withdrawn"), store, T0 + 3_300)
    book.tick({"m1": m}, store, T0 + 9_000)
    assert kinds(store) == ["opened"] and threads(store)[0]["status"] == "open"


def test_no_move_in_time_makes_it_false(store, opened):
    book, m = opened
    book.tick({"m1": m}, store, T0 + HORIZON_S + GRACE_S - 60)
    assert threads(store)[0]["status"] == "open"  # a late confirmation could still come
    book.tick({"m1": m}, store, T0 + HORIZON_S + GRACE_S)
    assert threads(store)[0]["status"] == "false" and kinds(store) == ["opened", "miss"]


def test_a_withdrawn_move_takes_the_success_back(store, opened):
    book, m = opened
    stands(book, move(T0 + 3_000), store, T0 + 3_200)
    book.on_move(move(T0 + 3_000, "withdrawn"), store, T0 + 4_000)
    assert threads(store)[0]["status"] == "open"  # five hours are left
    book.tick({"m1": m}, store, T0 + HORIZON_S + GRACE_S)
    assert threads(store)[0]["status"] == "false"
    assert kinds(store) == ["opened", "hit", "taken_back", "miss"]


def test_a_move_nobody_forecast_is_a_miss_on_the_board(store):
    book = ThreadBook()
    stands(book, move(T0), store, T0 + 60)
    t = threads(store)[0]
    assert (t["type"], t["status"]) == ("surprise", "missed") and kinds(store) == ["surprise"]


def test_an_unusual_order_is_checked_six_hours_later(store):
    book, m = ThreadBook(), market(0.5)
    book.on_order({"id": "order:1", "market_id": "m1", "event_ts": T0, "payload": {
        "question": "Q", "yes_price": 0.5, "direction": "yes_down", "usd": 900.0,
        "reasons": ["first order"]}}, store, T0 + 60)
    late = np.zeros(1, FILL)
    late["ts"], late["p"] = T0 + 7_200, 0.44
    m.add_fills(late)
    book.tick({"m1": m}, store, T0 + HORIZON_S)
    t = threads(store)[0]
    assert t["status"] == "with" and json.loads(t["result"])["change_pp"] == 6.0


def test_posts_are_kept_once_and_an_edit_is_found(store, opened, tmp_path):
    book, _ = opened
    stands(book, move(T0 + 3_000), store, T0 + 3_200)
    again, m = ThreadBook(), market()  # the same blocks read again after a crash
    again.look(scored(m, T0), Moves(), Oracle(0.99), store, T0)
    assert kinds(store) == ["opened", "hit"]
    store.commit()
    assert st.verify(store.db)["broken_at"] is None and st.verify(store.db)["posts"] == 2
    with sqlite3.connect(tmp_path / "t" / "live.db") as db:
        db.execute("UPDATE posts SET body = replace(body, '0.9', '0.8') WHERE seq = 1")
    assert st.verify(store.db)["broken_at"] == 1


def test_live_inputs_equal_the_research_inputs():
    """The same trades through the research code and through the engine's memory."""
    rng = np.random.default_rng(3)
    fills = np.zeros(900, FILL)
    fills["ts"] = T0 - np.sort(rng.integers(0, 200_000, 900))[::-1]
    fills["block"], fills["p"] = np.arange(900), np.clip(0.5 + rng.normal(0, 0.02, 900).cumsum(),
                                                         0.05, 0.95)
    fills["usd"] = rng.exponential(50, 900)
    minute = fills["ts"].astype(np.int64) // 60
    at, ends = T0 + 30, np.array([T0 - 90_000])
    keep = [np.flatnonzero(minute == m)[-1] for m in np.unique(minute)]
    want = context.market_context(
        np.array([at]), np.array([-1]), np.unique(minute), fills["p"][keep],
        np.array([fills["usd"][minute == m].sum() for m in np.unique(minute)]),
        np.array([(minute == m).sum() for m in np.unique(minute)]), np.zeros(len(keep)), ends, 0.0)
    order = {**dict.fromkeys(fc.ORDER_INPUTS, 0.5), "side_price_logit": -1.5}
    got = fc.tidy(fc.live_row(order, at, fills, ends, "Will Bitcoin reach $100k?")[None])[0]
    for name in fc.CONTEXT_INPUTS:
        a, b = got[fc.FEATURES.index(name)], abs(want[name][0])
        assert a == pytest.approx(b, rel=1e-5), name
    assert got[fc.FEATURES.index("side_price_logit")] == 1.5
    assert context.CATEGORY_NAMES[int(got[fc.FEATURES.index("category")])] == "crypto"


def test_every_forecast_draws_a_control_judged_by_the_same_rules(store):
    book, moves, a = ThreadBook(), Moves(), market()
    others = [Market(i, f"m{i}", True, None, f"Will {i} win?") for i in range(2, 6)]
    for m in others:
        m.add_fills(a.sorted_fills().copy())
    book.look(scored(others[0], T0), moves, Oracle(0.1), store, T0)
    book.look(scored(others[1], T0), moves, Oracle(0.1), store, T0)
    book.look(scored(others[2], T0), moves, Oracle(0.1), store, T0)
    book.quiet_until["m4"] = T0 + 600  # a forecast there has just been settled: not drawn
    moves.records["m3"] = [{"status": "open", "end_ts": T0}]  # still moving: not drawn
    book.look(scored(a, T0), moves, Oracle(0.9), store, T0 + 60)
    (mid, c), = book.controls.items()
    assert mid == "m2" and c["status"] == "open" and kinds(store) == ["opened", "control"]
    hit = {**move(T0 + 3_600, rid="move:c"), "market_id": "m2"}
    stands(book, hit, store, T0 + 3_700)
    assert c["status"] == "true"
    book.on_move({**hit, "status": "withdrawn"}, store, T0 + 3_800)
    assert c["status"] == "open"
    book.tick({m.mid: m for m in (a, *others)}, store, T0 + HORIZON_S + 60 + GRACE_S)
    assert not book.controls
    assert {t["type"]: t["status"] for t in threads(store) if t["type"] != "surprise"} == {
        "forecast": "false", "control": "false"}


def test_the_score_of_the_model_counts_what_the_board_would_write():
    ts = np.array([0, 60, 3_700, 3_800, 40_000])
    market = np.array(["a", "a", "a", "b", "a"])
    moving = np.array([False, False, True, False, False])
    assert fc.one_per_hour(ts, market, moving).tolist() == [True, False, False, True, True]
    p, y = np.array([0.9, 0.95, 0.9, 0.5, 0.9]), np.array([0, 1, 1, 1, 1])
    # the second order comes while the first forecast is open, the third during a move
    assert fc.first_times(p, y, ts, market, moving).tolist() == [0, 1]
