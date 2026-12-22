"""Pure-function tests of the move detector on synthetic series with known answers."""

from __future__ import annotations

import numpy as np

from undercurrent.moves.core import (
    MoveParams,
    Trades,
    detect,
    detect_baseline,
    find_candidates,
    logit,
    merge_intervals,
    minute_series,
    sigmoid,
)

T0 = 1_730_000_000


def make_trades(steps, n=6000, noise=0.03, seed=1, base=0.0, mean_gap=30.0, tail_gap=None):
    """Trades every ~30 s with logit noise; `steps` = list of (trade_index, new_level_logit)
    giving the underlying level after that trade (a persistent jump)."""
    rng = np.random.default_rng(seed)
    gaps = rng.exponential(mean_gap, n).astype(np.int64) + 1
    ts = T0 + np.cumsum(gaps)
    level = np.full(n, base)
    for k, lv in sorted(steps):
        level[k:] = lv
    p = sigmoid(level + rng.normal(0, noise, n))
    return Trades(
        ts=ts, block=ts // 2, log_index=np.arange(n, dtype=np.int64), p=p,
        usd=np.full(n, 100.0), tok=np.full(n, 200.0),
        wa=rng.integers(0, 50, n).astype(np.uint64), wb=rng.integers(50, 100, n).astype(np.uint64),
    )


def test_clean_step_is_detected_and_start_is_exact():
    tr = make_trades([(4000, 1.0)])
    moves = detect(tr)
    assert len(moves) == 1
    m = moves[0]
    assert m["direction"] == "up"
    assert abs(m["start_idx"] - 4000) <= 1  # block-exact: within one trade of the true jump
    assert m["start_block"] == int(tr.block[m["start_idx"]])
    assert m["start_log_index"] == int(tr.log_index[m["start_idx"]])
    assert 0.2 < m["delta_pp"] / 100 < 0.3 and m["z"] > 6
    assert m["kind"] == "information" and m["retained"] > 0.9
    assert m["n_wallets"] >= 2 and m["n_trades"] >= 1


def test_downward_step_has_negative_delta():
    m = detect(make_trades([(4000, -1.0)]))[0]
    assert m["direction"] == "down" and m["delta_pp"] < -20


def test_pure_noise_yields_nothing():
    for seed in range(5):
        assert detect(make_trades([], seed=seed)) == []


def test_baseline_misses_a_small_move_that_scaled_detector_finds():
    # A 0.4 logit jump at p = 0.12 is only 5 points: below the baseline's 10-point bar, and a
    # 1.0 jump (0.12 -> 0.27) is seen by both.
    tr = make_trades([(4000, -1.6)], base=-2.0, noise=0.01)
    assert detect_baseline(tr) == []
    tr2 = make_trades([(4000, -1.0)], base=-2.0, noise=0.01)  # 0.12 -> 0.27
    assert len(detect(tr2)) == 1 and len(detect_baseline(tr2)) == 1


def test_a_revert_is_classified_reverted():
    # Jump up at trade 3000, fully back down ~5 hours later: nothing left 6 h after the peak.
    tr = make_trades([(3000, 1.0), (3600, 0.0)], n=9000)
    ups = [m for m in detect(tr) if m["direction"] == "up"]
    assert len(ups) == 1
    assert ups[0]["kind"] == "reverted" and ups[0]["retained"] < 0.3


def test_resolution_is_tagged_near_the_end_and_not_mid_market():
    # Price goes to 0.98 and stays there until the last trade: a resolution move.
    tr = make_trades([(4000, logit(0.985))], n=4300)
    m = detect(tr)[0]
    assert m["kind"] == "resolution" and m["p_end"] > 0.95
    # The same jump with a day of trading afterwards, and no end_date nearby: information.
    tr2 = make_trades([(4000, logit(0.985))], n=9000)
    m2 = detect(tr2, end_date_ts=int(tr2.ts[-1]) + 30 * 86400)
    assert m2[0]["kind"] == "information"
    # Near the market's end_date also counts, even with trades continuing afterwards.
    m3 = detect(tr2, end_date_ts=int(tr2.ts[4000]) + 3600)
    assert m3[0]["kind"] == "resolution"


def test_merge_joins_overlapping_and_adjacent_same_direction_only():
    # (start, end, sign): the 5-minute hit [100,105] sits inside the 30-minute hit [80,110];
    # [112,118] is within the 5-minute merge gap; [200,205] is separate; the down hit never merges.
    start = np.array([100, 80, 112, 200, 90])
    end = np.array([105, 110, 118, 205, 100])
    sign = np.array([1, 1, 1, 1, -1])
    g = merge_intervals(start, end, sign, gap=5)
    assert g[0] == g[1] == g[2]
    assert g[3] != g[0] and g[4] not in (g[0], g[3])
    assert len(set(g)) == 3


def test_slow_ramp_is_one_move_across_horizons():
    # A climb over ~40 minutes (about 80 trades) fires at several horizons: still one move.
    n = 6000
    tr = make_trades([], n=n)
    k0 = 4000
    lv = np.zeros(n)
    lv[k0:k0 + 80] = np.linspace(0, 1.2, 80)
    lv[k0 + 80:] = 1.2
    rng = np.random.default_rng(3)
    tr = tr.with_prices(sigmoid(lv + rng.normal(0, 0.03, n)))
    ups = [m for m in detect(tr) if m["direction"] == "up"]
    assert len(ups) == 1
    assert ups[0]["start_idx"] < k0 + 40 and ups[0]["delta_pp"] > 20


def test_logit_clipping_holds_at_zero_and_one():
    x = logit(np.array([0.0, 1.0, 0.5, 0.01, 0.99]))
    assert np.all(np.isfinite(x))
    assert x[0] == x[3] and x[1] == x[4] and abs(x[2]) < 1e-12
    assert abs(x[1]) < 4.7
    assert MoveParams().as_dict()["z_min"] == 6.0


def test_dust_moves_are_dropped():
    # The same step, but every trade is a few cents: nothing was really traded at the new level.
    tr = make_trades([(4000, 1.0)])
    dust = Trades(tr.ts, tr.block, tr.log_index, tr.p, np.full(len(tr), 0.02), tr.tok, tr.wa, tr.wb)
    assert detect(dust) == []


def test_start_method_and_ids_are_reported():
    m = detect(make_trades([(4000, 1.0)]))[0]
    assert m["start_method"] in ("band", "anchor_level")
    assert m["p_6h_observed"] is True and m["cand_start_ts"] <= m["start_ts"] + 1800


def _prices(p):
    n = len(p)
    ts = T0 + np.arange(n) * 60
    return Trades(ts, ts // 2, np.arange(n), np.array(p, float), np.full(n, 100.0),
                  np.full(n, 200.0), np.zeros(n, np.uint64), np.zeros(n, np.uint64))


def test_settlement_is_the_final_sustained_crossing():
    from undercurrent.moves.core import settle_index

    prm = MoveParams()
    # clean settlement: from the 0.96 trade on, everything stays beyond 0.95
    assert settle_index(_prices([0.5, 0.6, 0.96, 0.97, 0.98]), prm) == 2
    # 96c, back to 90c, then closes at 97c: settlement is the 97c trade, not the earlier 96c
    assert settle_index(_prices([0.5, 0.96, 0.90, 0.97, 0.98]), prm) == 3
    # same on the low side
    assert settle_index(_prices([0.5, 0.04, 0.10, 0.03, 0.02]), prm) == 3
    # never settles when the last trade is inside the thresholds
    assert settle_index(_prices([0.5, 0.97, 0.90]), prm) is None
    # beyond the threshold from the very first trade
    assert settle_index(_prices([0.97, 0.98, 0.99]), prm) == 0


def test_direction_stats_uses_markets_not_moves():
    from undercurrent.moves.evaluate import direction_stats

    rng = np.random.default_rng(0)
    # 3 markets: m1 has 4 moves all toward the winner, m2 and m3 one each, split
    market = np.array(["m1"] * 4 + ["m2", "m3"])
    toward = np.array([True] * 4 + [True, False])
    r = direction_stats(market, toward, rng, n_boot=200, n_null=200,
                        plac_toward=np.array([1, 0, 0, 0, 1, 0]),
                        plac_n=np.array([2, 0, 0, 0, 2, 0]))
    assert r["n_markets"] == 3 and r["observed"] == 5 / 6
    assert r["market_flip_null"]["n_markets_2plus"] == 1  # only m1 has 2+ moves
    assert abs(r["placebo"]["share"] - 0.5) < 1e-9 and r["placebo"]["n_windows"] == 4


def _cands(tr, prm):
    s = minute_series(tr)
    c = find_candidates(s, prm)
    return {(int(s.mm[i]), int(h)): float(z) for i, h, z in zip(c.i, c.h, c.z, strict=True)}


def test_candidates_use_no_later_data():
    """Cutting the series anywhere leaves every earlier candidate exactly as it was."""
    tr = make_trades([(4000, 1.6), (4600, 0.0)], noise=0.15, seed=1)
    prm = MoveParams()
    full = _cands(tr, prm)
    assert full
    first = min(full)[0]
    for k in (int(np.searchsorted(tr.ts, (first + d) * 60)) for d in (0, 1, 3, 30, 300)):
        cut = tr.slice(0, k)
        last = int(cut.ts[-1]) // 60  # the last minute may be incomplete
        assert {key: z for key, z in _cands(cut, prm).items() if key[0] < last} \
            == {key: z for key, z in full.items() if key[0] < last}
