"""A wallet's record: only finished orders count, and the numbers are right by hand."""

import duckdb
import numpy as np
import pandas as pd
import pytest

from undercurrent.trades import track_record as tr


def _orders(n: int = 800, seed: int = 0) -> pd.DataFrame:
    r = np.random.default_rng(seed)
    ts = np.sort(r.integers(1_000_000, 1_000_000 + 5 * 86_400, n))
    return pd.DataFrame({
        "taker": r.choice(["a", "b", "c"], n), "win": "w", "market_id": r.choice(["m", "k"], n),
        "ts": ts, "block": np.arange(n), "first_log": 1, "direction": r.choice([-1, 1], n),
        "usd": r.uniform(1, 100, n), "mo_6h": r.normal(0, 1, n)})


def _record(orders: pd.DataFrame, sample: pd.DataFrame) -> pd.DataFrame:
    with duckdb.connect() as con:
        con.register("o", orders)
        con.register("s", sample[["block", "first_log"]])
        return con.execute(tr.record_sql("o", "s") + " ORDER BY block").df()


def test_unfinished_and_later_orders_do_not_enter():
    o = _orders()
    one = o.iloc[[500]]
    before = _record(o, one)
    t = int(one.ts.iloc[0])
    o.loc[o.ts > t - tr.KNOWN_AFTER_S, "mo_6h"] = 99.0  # results not known yet at time t
    late = o.ts >= t
    o.loc[late & (o.index != 500), ["usd", "direction"]] = [1e9, 1]
    pd.testing.assert_frame_equal(before, _record(o, one))
    o.loc[o.ts <= t - tr.KNOWN_AFTER_S, "mo_6h"] = 99.0
    assert not before.equals(_record(o, one))


def test_values_by_hand():
    h = tr.KNOWN_AFTER_S
    o = pd.DataFrame({
        "taker": "a", "win": "w", "market_id": ["m", "m", "k", "m", "m"],
        "ts": [0, 10, 20, h + 15, h + 100], "block": range(5), "first_log": 1,
        "direction": [1, 1, 1, -1, 1], "usd": [10.0, 20, 30, 40, 50],
        "mo_6h": [2.0, -1.0, 5.0, np.nan, np.nan]})
    r = _record(o, o.iloc[[3]]).iloc[0]
    # finished by then: the first two orders (the third is still 5 seconds short)
    assert r.rec_log_n == pytest.approx(np.log(3))
    assert r.rec_mean == pytest.approx(1 / 22)
    assert r.rec_hit == pytest.approx((1 + 9) / 22)
    assert r.own_log_n_1h == 0
    assert r.own_position == pytest.approx(-np.log(31))  # it sells against its own $30 position
    last = _record(o, o.iloc[[4]]).iloc[0]
    assert last.own_net_1h == -1 and last.own_log_usd_1h == pytest.approx(np.log(41))
