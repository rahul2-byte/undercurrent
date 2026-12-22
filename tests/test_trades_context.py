"""Context features: nothing from the order's own minute or later may enter, and the values are
right on small examples worked out by hand."""

import duckdb
import numpy as np
import pandas as pd
import pytest

from undercurrent.trades import context as cx

T0 = 1_794_182_400  # a Monday, 00:00 UTC
DAY = 86_400


def _world(seed: int = 0):
    """Three markets, two of them in one event, with random trades over two days."""
    r = np.random.default_rng(seed)
    n = 3000
    trades = pd.DataFrame({
        "market_id": r.choice(["a", "b", "c"], n), "window": "recent_2026",
        "timestamp": np.sort(r.integers(T0, T0 + 2 * DAY, n)), "log_index": np.arange(n),
        "taker_direction": r.choice(["BUY", "SELL"], n),
        "nonusdc_side": r.choice(["token1", "token2"], n),
        "yes_price": r.uniform(0.2, 0.8, n), "usd_amount": r.uniform(1, 500, n)})
    trades["block_number"] = trades.timestamp // 2
    markets = pd.DataFrame({
        "id": ["a", "b", "c"], "event_id": ["e", "e", "x"],
        "slug": ["nba-lal-bos-2026-11-10", "nba-lal-bos-2026-11-10-total", "will-it-rain"],
        "question": ["Lakers vs. Celtics", "Lakers vs. Celtics: O/U 220", "Will it rain?"],
        "created_ts": [T0 - DAY, T0 - DAY, T0 - 5 * DAY],
        "end_ts": [T0 + 1.5 * DAY, T0 + 1.5 * DAY, T0 + 2 * DAY + 17.0],
        "neg_risk": [1.0, 1.0, 0.0]})
    moves = pd.DataFrame({"market_id": ["a", "b"], "window": "recent_2026",
                          "end_ts": [T0 + 3600, T0 + 20 * 3600]})
    orders = trades.iloc[r.choice(n, 400, replace=False)].sort_values(["market_id", "timestamp"])
    orders = pd.DataFrame({"market_id": orders.market_id, "window": orders.window,
                           "ts": orders.timestamp, "direction": r.choice([-1, 1], 400)})
    return trades, markets, moves, orders.reset_index(drop=True)


def _run(trades, markets, moves, orders):
    with duckdb.connect() as con:
        con.register("t", trades)
        return cx.bucket_context(con, orders, markets, moves, trades="t")


def test_later_trades_and_moves_do_not_change_earlier_rows():
    trades, markets, moves, orders = _world()
    before = _run(trades, markets, moves, orders)
    cut = T0 + DAY
    later = trades.timestamp >= cut
    trades.loc[later, "yes_price"] = 0.99
    trades.loc[later, "usd_amount"] *= 1000
    extra = pd.DataFrame({"market_id": ["a"], "window": "recent_2026", "end_ts": [cut - 3600]})
    after = _run(trades, markets, pd.concat([moves, extra]), orders)
    early = (orders.ts < cut).to_numpy()
    assert 50 < early.sum() < 350
    pd.testing.assert_frame_equal(before[early], after[early])
    assert not before[~early].equals(after[~early])  # the change is visible where it should be


def test_the_orders_own_minute_is_not_used():
    trades, markets, moves, orders = _world()
    one = orders.iloc[[150]].reset_index(drop=True)
    before = _run(trades, markets, moves, one)
    trades.loc[trades.timestamp // 60 == one.ts[0] // 60, "yes_price"] = 0.99
    pd.testing.assert_frame_equal(before, _run(trades, markets, moves, one))


def test_values_by_hand():
    minute = np.array([100, 105, 130])
    f = cx.market_context(
        at_ts=np.array([100, 106, 131]) * 60 + 30, direction=np.array([1, 1, -1]), minute=minute,
        price=np.array([0.5, 0.6, 0.5]), usd=np.array([100.0, 50.0, 30.0]), n=np.array([4, 2, 1]),
        signed_usd=np.array([100.0, -50.0, 30.0]), move_end_ts=np.zeros(0, np.int64),
        created_ts=0.0)
    step = np.log(0.6 / 0.4)
    assert np.isnan(f["chg_10m"][0]) and f["log_n_24h"][0] == 0  # nothing before the first minute
    assert f["vol_10m"][1] == pytest.approx(step) and f["vol_24h"][2] == pytest.approx(step * 2**.5)
    assert f["flow_1h"][1] == pytest.approx(50 / 150)
    assert f["flow_1h"][2] == pytest.approx(-80 / 180)  # a sell order against net buying
    assert f["chg_10m"][2] == pytest.approx(step)  # price fell, and the order sells: it agrees


def test_event_totals_leave_out_the_market_itself():
    table = lambda d2, n, dp, signed, usd: pd.DataFrame(  # noqa: E731
        {"minute": [10, 11], "d2": d2, "n": n, "dp": dp, "signed": signed, "usd": usd})
    event = table([4.0, 5.0], [10, 20], [0.1, -0.2], [50.0, -80.0], [50.0, 100.0])
    own = table([4.0, 1.0], [10, 5], [0.1, 0.1], [50.0, 20.0], [50.0, 20.0])
    f = cx.event_context(np.array([12 * 60]), np.array([1]), event, own, np.array([0.0]),
                         np.array([0]))
    assert f["ev_vol_10m"][0] == pytest.approx(2.0)
    assert f["ev_log_n_10m"][0] == pytest.approx(np.log1p(15))
    # the related market fell 30 points on net selling: that pushes this buy order's side up
    assert f["ev_push_10m"][0] == pytest.approx(0.3)
    assert f["ev_flow_1h"][0] == pytest.approx(100 / 80)


def test_a_move_counts_only_once_it_is_settled():
    arg = dict(direction=np.array([1, 1]), minute=np.array([1]), price=np.array([0.5]),
               usd=np.ones(1), n=np.ones(1), signed_usd=np.ones(1), created_ts=0.0)
    end = 10_000
    f = cx.market_context(np.array([end + cx.SETTLE_S - 1, end + cx.SETTLE_S + 1]),
                          move_end_ts=np.array([end]), **arg)
    assert f["log_prior_moves"].tolist() == [0.0, pytest.approx(np.log(2))]


@pytest.mark.parametrize(("slug", "end", "kept"), [
    ("nba-lal-bos-2026-11-09", T0 + 3600, True),
    ("nba-lal-bos-2026-11-09", T0 + 3601, False),  # not a planned-looking time
    ("nba-lal-bos-2026-11-09", T0 + 20 * DAY, False),  # does not fit the date in the name
    ("will-it-rain", T0 + 3600, False),  # no date in the name
    ("tx-2026-66-67", T0 + 3600, False), (None, T0 + 3600, False),
])
def test_planned_end(slug, end, kept):
    assert np.isfinite(cx.planned_end(slug, end)) == kept


def test_market_type():
    assert cx.market_type("nba-lal-bos-2026-11-09", "") == (0, cx.LEAGUES.index("nba"))
    assert cx.market_type("will-x", "Will Bitcoin reach $200k?") == (1, -1)
    assert cx.market_type(None, None) == (len(cx.CATEGORY_NAMES) - 1, -1)
