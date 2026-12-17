"""Pure maths of the trader pipeline: markouts, resolution return, cluster-robust t, shrinkage,
the sign-flip permutation test and Benjamini-Hochberg."""

from __future__ import annotations

import numpy as np
import pytest

from undercurrent.trades.core import yes_direction
from undercurrent.wallets import evaluate, markouts, stats


def L(p):
    p = min(max(p, 0.01), 0.99)
    return float(np.log(p / (1 - p)))


# One market (k = 0): trades sorted by (block, log): yes prices .50, .60, .70 at t = 0, 600, 4000
TR = {"k": np.array([0, 0, 0]), "ts": np.array([1000, 1600, 5000]),
      "block_number": np.array([10, 20, 30]), "price": np.array([0.50, 0.60, 0.70])}


def run(direction, ts=1000, block=10, price=0.50, end=10**9, tr=TR):
    return markouts.future_markouts(
        np.array([0]), np.array([ts]), np.array([block]), np.array([direction]),
        np.array([price]), np.array([end]), tr["k"], tr["ts"], tr["block_number"], tr["price"])


@pytest.mark.parametrize("taker_direction,side,expected", [
    ("BUY", "token1", 1), ("SELL", "token1", -1), ("BUY", "token2", -1), ("SELL", "token2", 1)])
def test_yes_direction_mapping_and_markout_sign(taker_direction, side, expected):
    d = yes_direction(taker_direction, side)
    assert d == expected
    mo, _ = run(d)
    # price at 1 h (3600 s after t=1000 -> 4600): the last trade at or before is .60 (t=1600)
    assert mo["1h"][0] == pytest.approx(d * (L(0.60) - L(0.50)))
    # a buyer and a seller of YES at the same moment get exactly opposite markouts
    up, _ = run(1)
    down, _ = run(-1)
    assert up["1h"][0] == pytest.approx(-down["1h"][0])


def test_horizons_pick_last_trade_at_or_before():
    mo, cut = run(1)
    # 5 min = 300 s: t+h = 1300, only the order's own block (excluded) is before it -> NaN
    assert np.isnan(mo["5m"][0])
    assert mo["1h"][0] == pytest.approx(L(0.60) - L(0.50))   # t+h = 4600 -> trade at 1600
    assert mo["6h"][0] == pytest.approx(L(0.70) - L(0.50))   # t+h = 22600 -> trade at 5000
    assert mo["24h"][0] == pytest.approx(L(0.70) - L(0.50))
    assert cut[0] == 0


def test_own_fills_and_same_block_are_excluded():
    tr = {"k": np.array([0, 0]), "ts": np.array([1000, 1000]),
          "block_number": np.array([10, 10]), "price": np.array([0.5, 0.9])}
    mo, _ = run(1, tr=tr)
    assert np.isnan(mo["1h"][0])  # nothing strictly after the order's block


def test_missing_future_is_nan_not_zero_and_markets_do_not_mix():
    tr = {"k": np.array([0, 1]), "ts": np.array([1000, 1100]),
          "block_number": np.array([10, 11]), "price": np.array([0.5, 0.8])}
    mo, _ = run(1, tr=tr)  # market 1 has a later trade; market 0 does not
    assert np.isnan(mo["1h"][0])


def test_window_edge_sets_cut_bit_and_nan():
    # window ends 2000 s after the order: 5 min fits, 1 h/6 h/24 h cross the end
    mo, cut = run(1, end=3000)
    assert cut[0] == 0b1110
    assert np.isnan(mo["1h"][0]) and np.isnan(mo["6h"][0]) and np.isnan(mo["24h"][0])


def test_clip_bounds_markout_at_resolution():
    tr = {"k": np.array([0, 0]), "ts": np.array([1000, 2000]),
          "block_number": np.array([10, 20]), "price": np.array([0.5, 1.0])}
    mo, _ = run(1, tr=tr)
    assert mo["1h"][0] == pytest.approx(L(0.99) - L(0.50))


def test_resolution_return_all_four_cases():
    d = np.array([1, 1, -1, -1])
    p = np.array([0.25, 0.25, 0.25, 0.25])
    yes = np.array([1.0, 0.0, 1.0, 0.0])
    r = markouts.resolution_return(d, p, yes)
    # long YES at .25: +3 if YES wins, -1 otherwise; long NO at .75: -1 if YES wins, +1/3 if not
    assert r == pytest.approx([3.0, -1.0, -1.0, 0.25 / 0.75])
    unknown = markouts.resolution_return(np.array([1]), np.array([0.5]), np.array([np.nan]))
    assert np.isnan(unknown[0])
    # extreme price is clipped: a $1 stake never returns more than 99x
    assert markouts.resolution_return(np.array([1]), np.array([0.0]), np.array([1.0]))[0] == 99.0


def test_cluster_robust_t_toy_case():
    # two markets: A has orders (w=1, x=1), (w=1, x=3); B has (w=2, x=-1). theta = (1+3-2)/4 = .5
    theta, se, t = stats.weighted_mean_and_cluster_se(
        np.array([1.0, 3.0, -1.0]), np.array([1.0, 1.0, 2.0]), np.array(["A", "A", "B"]))
    assert theta == pytest.approx(0.5)
    # u_A = 1*(1-.5) + 1*(3-.5) = 3 ; u_B = 2*(-1-.5) = -3 ; G/(G-1) = 2
    assert se == pytest.approx(np.sqrt(2 * (9 + 9)) / 4)
    assert t == pytest.approx(0.5 / se)
    # one cluster: undefined
    assert np.isnan(stats.weighted_mean_and_cluster_se(
        np.array([1.0, 2.0]), np.array([1.0, 1.0]), np.array(["A", "A"]))[1])
    # the SQL-stage formula gives the same standard error
    got = stats.se_from_cluster_sums(np.array([18.0]), np.array([4.0]), np.array([2]))
    assert got[0] == pytest.approx(se)


def test_cluster_se_larger_than_naive_when_markets_are_correlated():
    rng = np.random.default_rng(0)
    cl = np.repeat(np.arange(20), 10)
    x = rng.normal(size=20)[cl] + 0.1 * rng.normal(size=200)  # almost all variance is per market
    _, se, _ = stats.weighted_mean_and_cluster_se(x, np.ones(200), cl)
    assert se > 2 * x.std() / np.sqrt(200)


def test_conservative_se_floors_only_few_cluster_wallets():
    se = stats.conservative_se(np.array([0.01, 0.01, np.nan]), 2.0, np.array([100.0] * 3),
                               np.array([3, 30, 1]))
    assert se[0] == pytest.approx(0.2) and se[2] == pytest.approx(0.2)
    assert se[1] == pytest.approx(stats.SE_MIN)  # enough markets: cluster se, floored at SE_MIN


def test_shrinkage_pulls_noisy_wallets_to_the_prior_mean():
    theta = np.array([2.0, 2.0])
    se = np.array([5.0, 0.05])
    edge, sd = stats.shrink(theta, se, mu0=0.0, tau2=0.25)
    assert abs(edge[0]) < 0.02          # huge se: shrunk almost to the prior mean
    assert edge[1] == pytest.approx(2.0, abs=0.02)  # tiny se: left alone
    assert sd[0] < 0.5 + 1e-9 and sd[1] < sd[0]


def test_eb_prior_recovers_the_skill_spread():
    rng = np.random.default_rng(1)
    true = rng.normal(0.1, 0.3, 5000)
    se = rng.uniform(0.1, 0.6, 5000)
    mu0, tau2 = stats.eb_prior(true + rng.normal(0, 1, 5000) * se, se)
    assert mu0 == pytest.approx(0.1, abs=0.03)
    assert tau2 == pytest.approx(0.09, abs=0.02)
    # a few near-zero standard errors do not break it (they broke the precision-weighted version)
    se2 = se.copy()
    se2[:20] = 1e-9
    tau2 = stats.eb_prior(true + rng.normal(0, 1, 5000) * se2, se2)[1]
    assert tau2 == pytest.approx(0.09, abs=0.03)
    # no true heterogeneity -> tau2 clipped at 0
    assert stats.eb_prior(rng.normal(0, 1, 2000) * se[:2000], se[:2000])[1] < 0.01


def test_sign_flip_pvalue_exact_for_few_clusters_and_uniform_under_null():
    # three markets all positive: only 1 of 8 sign patterns reaches the total -> p = 1/8
    p = stats.sign_flip_pvalues(np.array([1.0, 2.0, 3.0]), np.array([0, 3]), seed=1,
                                n_perm=40_000, n_perm_refine=0)
    assert p[0] == pytest.approx(1 / 8, abs=0.01)
    # a wallet whose markets cancel exactly is not significant
    p = stats.sign_flip_pvalues(np.array([1.0, -1.0, 2.0, -2.0]), np.array([0, 4]), seed=1)
    assert p[0] > 0.4
    # null calibration: many wallets with symmetric noise -> p-values roughly uniform
    rng = np.random.default_rng(2)
    sums = rng.normal(size=40 * 300)
    offsets = np.arange(0, 40 * 300 + 1, 40)
    ps = stats.sign_flip_pvalues(sums, offsets, seed=3, n_perm=1000, n_perm_refine=0)
    assert 0.03 < (ps < 0.1).mean() < 0.17
    # a clear edge in 30 markets gets a tiny p after refinement
    strong = stats.sign_flip_pvalues(np.abs(rng.normal(1.0, 0.3, 30)), np.array([0, 30]), seed=4)
    assert strong[0] < 1e-3


def test_permutation_resolution_reaches_the_bh_cutoff():
    """A wallet with a clear edge in 20 markets: the third stage lets p go below the smallest BH
    cutoff for ~26,000 tests (3.8e-6), which the 100,000-draw stage (floor 1e-5) cannot."""
    sums = np.full(20, 1.0)  # all markets positive: exact p = 2**-20 = 9.5e-7
    off = np.array([0, 20])
    coarse = stats.sign_flip_pvalues(sums, off, seed=1, n_perm_final=0)
    fine = stats.sign_flip_pvalues(sums, off, seed=1, n_perm_final=1_000_000, n_perm_refine=20_000)
    assert coarse[0] >= 1 / 100_001 - 1e-12
    assert fine[0] < 3.8e-6


def test_bh_qvalues_known_example():
    p = np.array([0.001, 0.008, 0.039, 0.041, 0.042, 0.06, 0.074, 0.205, 0.212, 0.216])
    q = stats.bh_qvalues(p)
    # textbook: q_i = min_j>=i p_j * m / j
    assert q[0] == pytest.approx(0.01) and q[1] == pytest.approx(0.04)
    assert q[2] == pytest.approx(0.042 * 10 / 5)
    assert (q >= p).all() and q.max() <= 1.0
    assert (np.diff(q[np.argsort(p)]) >= -1e-12).all()  # monotone in p
    # order of input does not matter
    perm = np.random.default_rng(0).permutation(10)
    assert stats.bh_qvalues(p[perm]) == pytest.approx(q[perm])
    # all-null uniform p: almost nothing at q < 0.1
    u = np.random.default_rng(5).random(5000)
    assert (stats.bh_qvalues(u) < 0.1).sum() <= 3


def test_persistence_detects_planted_skill_and_not_noise():
    rng = np.random.default_rng(0)
    n = 4000
    skill = rng.normal(0, 0.3, n)
    base = {"n_obs_6h": np.full(n, 50), "n_mkts_6h": np.full(n, 20), "usd": rng.random(n),
            "roi_res": rng.normal(size=n), "q_value": np.ones(n)}
    p1 = {**base, "t_6h": rng.normal(size=n), "mo_6h": skill + rng.normal(0, 0.3, n),
          "edge_6h": skill * 0.5 + rng.normal(
        0, 0.05, n), "hit_6h": rng.random(n)}
    p1["edge_6h"] = p1["mo_6h"] * 0.5
    p2 = {**base, "mo_6h": skill + rng.normal(0, 0.3, n)}
    res = evaluate.persistence(p1, p2, n_boot=30)
    r = res["rankings"]
    assert r["shrunk"]["top_decile_minus_rest"] > 0.3
    assert r["shrunk"]["ci95"]["top_decile_minus_rest"][0] > 0
    assert r["shrunk"]["spearman"] > 0.3
    assert abs(r["random"]["top_decile_minus_rest"]) < 0.1
    assert abs(r["volume"]["spearman"]) < 0.1
    assert len(r["shrunk"]["deciles"]) == 10
