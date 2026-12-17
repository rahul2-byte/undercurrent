"""Trade anomaly: the pure pieces (YES direction, features, no-lookahead, label, reasons, metrics).

Nothing here touches the real data directory or the warehouse.
"""

from __future__ import annotations

import duckdb
import numpy as np
import pytest

from undercurrent.trades import core, evaluate
from undercurrent.trades.core import HORIZON_S, LOG_SHIFT, Orders

# --- YES direction ----------------------------------------------------------------------------

@pytest.mark.parametrize(("direction", "side", "expected"), [
    ("BUY", "token1", 1),    # buys YES
    ("SELL", "token2", 1),   # sells NO: same as buying YES
    ("SELL", "token1", -1),  # sells YES
    ("BUY", "token2", -1),   # buys NO
])
def test_yes_direction_all_four_combinations(direction, side, expected):
    assert core.yes_direction(direction, side) == expected
    # the SQL expression used against the warehouse must agree with the Python function
    con = duckdb.connect()
    got = con.execute(
        f"SELECT {core.SQL_YES_DIR} FROM (SELECT ? AS taker_direction, ? AS nonusdc_side)",
        [direction, side],
    ).fetchone()[0]
    assert got == expected


# --- synthetic orders -------------------------------------------------------------------------

def make_orders(n=150, seed=0) -> Orders:
    rng = np.random.default_rng(seed)
    ts = 1_700_000_000 + np.cumsum(rng.integers(1, 900, n))
    price = np.clip(0.5 + np.cumsum(rng.normal(0, 0.01, n)), 0.05, 0.95)
    return Orders(
        ts=ts.astype(np.int64),
        okey=(np.arange(n, dtype=np.int64) + 1000) << LOG_SHIFT,
        usd=np.exp(rng.normal(4, 1.2, n)),
        vwap=price,
        last_price=np.clip(price + rng.normal(0, 0.003, n), 0.02, 0.98),
        n_fills=rng.integers(1, 6, n),
        direction=rng.choice([-1, 1], n).astype(np.int8),
        is_buy=rng.random(n) < 0.5,
    )


def change_from(o: Orders, k: int, seed=5) -> Orders:
    """Same orders before index k; everything from k on replaced by different values."""
    other = make_orders(len(o), seed=seed)
    cut = {}
    for f in ("usd", "vwap", "last_price", "n_fills", "direction", "is_buy"):
        a = getattr(o, f).copy()
        a[k:] = getattr(other, f)[k:]
        cut[f] = a
    ts = o.ts.copy()
    ts[k:] = o.ts[k - 1] + 1 + (other.ts[k:] - other.ts[k - 1:k])
    return Orders(ts=ts, okey=o.okey, **cut)


def assert_features_equal(a: dict, b: dict, upto: int):
    for name in a:
        np.testing.assert_array_equal(
            np.asarray(a[name][:upto]), np.asarray(b[name][:upto]), err_msg=name)


def test_features_do_not_look_ahead():
    """Changing any later order must not change a single feature of an earlier order."""
    o = make_orders()
    base = core.market_features(o)
    for k in (30, 80, 140):
        changed = core.market_features(change_from(o, k))
        assert_features_equal(base, changed, upto=k)
    # and the changed tail really is different, so the comparison above is not vacuous
    changed = core.market_features(change_from(o, 80))
    assert not np.array_equal(np.nan_to_num(base["size_rel"][80:]),
                              np.nan_to_num(changed["size_rel"][80:]))


def test_appending_orders_does_not_change_earlier_features():
    o = make_orders(150)
    short = Orders(*(getattr(o, f)[:100] for f in
                     ("ts", "okey", "usd", "vwap", "last_price", "n_fills", "direction", "is_buy")))
    assert_features_equal(core.market_features(short), core.market_features(o), upto=100)


def test_the_lookahead_check_can_fail():
    """Negative control: a feature using the whole series (a global median) is caught."""
    o = make_orders()

    def leaky(orders):
        return {"x": orders.usd / np.median(orders.usd)}

    with pytest.raises(AssertionError):
        a, b = leaky(o), leaky(change_from(o, 80))
        assert_features_equal(a, b, upto=80)


def test_feature_values_by_hand():
    ts = np.array([1000, 1100, 1200, 5000], dtype=np.int64)
    o = Orders(
        ts=ts, okey=np.arange(4, dtype=np.int64) << LOG_SHIFT,
        usd=np.array([100.0, 100.0, 100.0, 400.0]),
        vwap=np.array([0.40, 0.42, 0.50, 0.04]),
        last_price=np.array([0.41, 0.45, 0.50, 0.04]),
        n_fills=np.array([1, 3, 1, 7]),
        direction=np.array([1, 1, -1, 1], dtype=np.int8),
        is_buy=np.array([True, True, False, True]),
    )
    f = core.market_features(o)
    # slippage: |logit(vwap) - logit(previous order's last price)|; undefined for the first order
    assert np.isnan(f["slip_logit"][0])
    expect = abs(np.log(0.42 / 0.58) - np.log(0.41 / 0.59))
    assert f["slip_logit"][1] == pytest.approx(expect)
    assert f["slip_pp"][1] == pytest.approx(1.0)
    assert f["log_fills"][3] == pytest.approx(np.log1p(7))
    # minutes since the previous order
    assert f["mins_prev"][1] == pytest.approx(100 / 60)
    assert f["mins_prev"][3] == pytest.approx((5000 - 1200) / 60)
    # price of the side pushed: YES price for +1, 1 - price for -1
    assert f["side_price"][2] == pytest.approx(0.5)
    assert f["side_price"][0] == pytest.approx(0.40)
    assert f["side_price_logit"][3] == pytest.approx(np.log(0.04 / 0.96))
    # size baselines need MIN_HISTORY prior orders: all NaN here
    assert np.isnan(f["size_rel"]).all()
    assert np.isnan(f["share_24h"]).all()  # warm-up: the 24 h share needs MIN_HISTORY orders
    assert f["log_orders_1h"][3] == pytest.approx(0.0)  # no order in the hour before t=5000


def test_size_features_against_a_brute_force_reference():
    o = make_orders(120, seed=3)
    f = core.market_features(o)
    ts = np.maximum.accumulate(o.ts)
    for i in (25, 60, 119):
        lo = max(0, i - core.WINDOW_ORDERS)
        prior = o.usd[lo:i][ts[lo:i] >= ts[i] - core.WINDOW_SECONDS]
        assert f["size_rel"][i] == pytest.approx(np.log(o.usd[i] / np.median(prior)), rel=1e-4)
        pct = ((prior < o.usd[i]).sum() + 0.5 * (prior == o.usd[i]).sum()) / len(prior)
        assert f["size_pct"][i] == pytest.approx(pct)
        assert f["size_ratio_p99"][i] == pytest.approx(o.usd[i] / np.quantile(prior, 0.99),
                                                       rel=1e-3)
    assert np.isnan(f["size_rel"][core.MIN_HISTORY - 1])  # warm-up
    assert not np.isnan(f["size_rel"][core.MIN_HISTORY])


def test_non_monotone_block_times_are_safe():
    o = make_orders(80)
    o.ts[40] = o.ts[38] - 150  # a few real orders have timestamps up to ~3 min back
    f = core.market_features(o)
    assert (f["mins_prev"][1:] >= 0).all()
    assert_features_equal(f, core.market_features(change_from(o, 50)), upto=50)


# --- weak label -------------------------------------------------------------------------------

def label(order_ts, order_dir, moves, okey=None, censor=None, n_extra=0):
    """One order (plus optional extras) against a list of moves (start_ts, end_ts, up, info)."""
    ts = np.array([order_ts], dtype=np.int64)
    ok = np.array([okey if okey is not None else order_ts << 4], dtype=np.int64)
    mv_key = np.array([m[0] << 4 for m in moves], dtype=np.int64)
    return core.label_orders(
        ts, ok, np.array([order_dir], dtype=np.int8), mv_key,
        np.array([m[0] for m in moves], dtype=np.int64),
        np.array([m[1] for m in moves], dtype=np.int64),
        np.array([m[2] for m in moves], dtype=bool), np.array([m[3] for m in moves], dtype=bool),
        censor_after=censor,
    )[0]


T = 10_000_000


def test_label_window_edges():
    mv = lambda start: [(start, start + 600, True, True)]  # noqa: E731
    assert label(T, 1, mv(T + 1)) == 1                      # just after the order
    assert label(T, 1, mv(T + HORIZON_S)) == 1              # exactly 6 h later: included
    assert label(T, 1, mv(T + HORIZON_S + 1)) == 0          # 6 h and 1 s: too late
    assert label(T, 1, mv(T - 1000)) == 0                   # the move started before the order
    # an order whose time is the move's start second but earlier in the block: still "before"
    assert label(T, 1, mv(T), okey=(T << 4) - 1) == 1


def test_label_direction_and_kind():
    up = [(T + 100, T + 700, True, True)]
    assert label(T, 1, up) == 1
    assert label(T, -1, up) == 0  # an up move says nothing about a YES-down order
    down = [(T + 100, T + 700, False, True)]
    assert label(T, -1, down) == 1 and label(T, 1, down) == 0
    not_info = [(T + 100, T + 700, True, False)]  # reverted / resolution moves are not positives
    assert label(T, 1, not_info) == 0


def test_label_excludes_orders_inside_a_move():
    # the order is the start trade itself, or lies between start and end: undefined, not 0 or 1
    assert label(T, 1, [(T, T + 600, True, True)], okey=T << 4) == -1
    assert label(T + 300, 1, [(T, T + 600, True, True)]) == -1
    assert label(T + 300, -1, [(T, T + 600, True, True)]) == -1      # either direction
    assert label(T + 300, 1, [(T, T + 600, True, False)]) == -1      # any kind of move
    assert label(T + 601, 1, [(T, T + 600, True, True)]) == 0        # after the move ended
    # inside one move AND followed by a second information move within 6 h: still undefined
    two = [(T, T + 600, True, True), (T + 3600, T + 4200, True, True)]
    assert label(T + 300, 1, two) == -1


def test_label_censoring_at_the_end_of_the_data():
    assert label(T, 1, [], censor=T - 1) == -1
    assert label(T, 1, [], censor=T) == 0


def test_label_without_moves():
    assert label(T, 1, []) == 0


# --- reasons ----------------------------------------------------------------------------------

def reasons_for(**over):
    base = {
        "size_pct": 0.5, "size_ratio": 1.0, "share_24h": 0.0, "n_fills": 1, "slip_pp": 0.0,
        "prior_orders": 50, "age_s": 9e6, "is_fresh": 0, "wallet_mkt_share": 0.1,
        "side_price": 0.5, "direction": 1, "is_buy": 1, "mins_prev": 1.0, "align_1h": 0.0,
        "window_count": 500, "usd": 1000.0, "wallet_known": True,
    }
    base.update(over)
    arrs = {k: np.array([v]) for k, v in base.items()}
    off, vals = core.build_reasons(arrs)
    return vals[off[0]:off[1]]


def test_reasons_quiet_order_has_none():
    assert reasons_for() == []


def test_reasons_texts():
    r = reasons_for(size_pct=0.9995, size_ratio=40.0, n_fills=12, side_price=0.04,
                    prior_orders=0, age_s=0.0, is_fresh=1)
    assert "larger than every one of this market's last 500 orders (40x the typical order)" in r
    assert "wallet's first order in our data" in r
    assert "swept 12 price levels" in r
    assert len(r) <= core.MAX_REASONS
    assert reasons_for(side_price=0.04, prior_orders=50)[0] == "bought YES at 4¢ (longshot)"
    assert reasons_for(side_price=0.04, direction=-1)[0] == "bought NO at 4¢ (longshot)"
    assert "new wallet: 1 earlier orders, first seen 2.0 h ago" in \
        reasons_for(prior_orders=1, age_s=7200.0, is_fresh=1)
    # blank wallet history (burn-in) gives no wallet reasons; tiny orders give no size reasons
    assert reasons_for(wallet_known=False, prior_orders=0, is_fresh=1) == []
    assert reasons_for(size_pct=0.999, size_ratio=50.0, usd=10.0) == []
    assert reasons_for(size_pct=np.nan, size_ratio=np.nan) == []
    assert reasons_for(share_24h=0.55)[0] == "55% of the market's last 24 h of volume in one order"


def test_reasons_offsets_line_up_for_many_rows():
    n = 5
    f = {k: np.full(n, v) for k, v in {
        "size_pct": 0.5, "size_ratio": 1.0, "share_24h": 0.0, "n_fills": 1, "slip_pp": 0.0,
        "prior_orders": 50, "age_s": 9e6, "is_fresh": 0, "wallet_mkt_share": 0.1,
        "side_price": 0.5, "direction": 1, "is_buy": 1, "mins_prev": 1.0, "align_1h": 0.0,
        "window_count": 500, "usd": 1000.0, "wallet_known": True}.items()}
    f["n_fills"] = np.array([1, 9, 1, 10, 1])
    off, vals = core.build_reasons(f)
    assert list(off) == [0, 0, 1, 1, 2, 2]
    assert vals == ["swept 9 price levels", "swept 10 price levels"]


# --- metrics ----------------------------------------------------------------------------------

def test_curve_metrics_match_scikit_learn():
    from sklearn.metrics import average_precision_score, roc_auc_score

    rng = np.random.default_rng(1)
    y = (rng.random(2000) < 0.05).astype(np.int8)
    s = rng.normal(size=2000) + 1.2 * y
    s = np.round(s, 1)  # ties on purpose
    m = evaluate.curve_metrics(evaluate.Ranked.from_scores(s), y, None, (10, 100))
    assert m["pr_auc"] == pytest.approx(average_precision_score(y, s), abs=1e-9)
    assert m["roc_auc"] == pytest.approx(roc_auc_score(y, s), abs=1e-9)
    top = np.argsort(-s, kind="stable")[:100]
    assert m["p_at_100"] == pytest.approx(y[top].mean())
    # integer weights behave like repeated rows
    w = rng.integers(0, 3, 2000).astype(float)
    mw = evaluate.curve_metrics(evaluate.Ranked.from_scores(s), y, w)
    rep = np.repeat(np.arange(2000), w.astype(int))
    assert mw["pr_auc"] == pytest.approx(average_precision_score(y[rep], s[rep]), abs=1e-9)
    assert mw["roc_auc"] == pytest.approx(roc_auc_score(y[rep], s[rep]), abs=1e-9)


def test_market_bootstrap_interval_covers_the_point_estimate():
    rng = np.random.default_rng(2)
    n = 6000
    group = rng.integers(0, 60, n)
    y = (rng.random(n) < 0.03).astype(np.int8)
    good = rng.normal(size=n) + 1.0 * y
    noise = rng.normal(size=n)
    res = evaluate.bootstrap_by_group(
        {"good": good, "noise": noise}, y, group, n_boot=60, ks=(100,))
    g = res["good"]["pr_auc"]
    assert g["ci_low"] <= g["value"] <= g["ci_high"]
    assert res["good"]["roc_auc"]["value"] > 0.7 > res["noise"]["roc_auc"]["value"] - 0.1
    assert res["noise"]["roc_auc"]["ci_low"] < 0.5 < res["noise"]["roc_auc"]["ci_high"]
    again = evaluate.bootstrap_by_group({"good": good}, y, group, n_boot=60, ks=(100,))
    assert again["good"]["pr_auc"] == res["good"]["pr_auc"]  # seeded


def test_calibration_and_within_group_auc():
    p = np.array([0.01] * 100 + [0.5] * 100)
    y = np.array([0] * 99 + [1] + [0] * 50 + [1] * 50)
    cal = evaluate.calibration_table(p, y.astype(float))
    assert cal["ece"] == pytest.approx(0.0)
    assert [b["n"] for b in cal["bins"]] == [100, 100]
    group = np.repeat([0, 1], 100)
    score = np.r_[np.arange(100), np.arange(100)].astype(float)
    y2 = np.r_[np.zeros(97), np.ones(3), np.ones(3), np.zeros(97)].astype(np.int8)
    auc = evaluate.within_group_auc(score, y2, group)
    assert auc["markets"] == 2 and auc["mean"] == pytest.approx(0.5, abs=0.02)


def test_categories():
    assert evaluate.categorize("LoL: Gen.G vs T1 (BO5)") == "sports"
    assert evaluate.categorize("What price will Bitcoin hit in November?") == "crypto"
    assert evaluate.categorize("Fed Decision in December?") == "economy"
    assert evaluate.categorize("Brazil Presidential Election") == "politics"
    assert evaluate.categorize("Israel x Iran ceasefire continues through...?") == "geopolitics"
    assert evaluate.categorize("Will it snow in July?") == "other"
