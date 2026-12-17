"""Wash detectors on toy fills with hand-worked answers. No database, no real data."""

from __future__ import annotations

import numpy as np
import pytest

from undercurrent.wash import core, links


def fills(rows, **kw):
    """rows: (ts, maker, taker, taker_buys, side1, q, yes_price). USD = q x token price."""
    ts, mk, tk, buys, s1, q, p = (np.array(c) for c in zip(*rows, strict=True))
    tok = np.where(s1, p, 1 - p)
    return core.Fills(
        k=kw.get("k", np.zeros(len(rows), np.int64)), ts=ts.astype(np.int64),
        maker=mk.astype(np.uint64), taker=tk.astype(np.uint64), taker_buys=buys.astype(bool),
        side1=s1.astype(bool), q=q.astype(float), p=p.astype(float), usd=q * tok)


A, B, C, D = 11, 22, 33, 44


@pytest.mark.parametrize("buys,side1,receiver,gains_yes", [
    (True, True, "taker", True),    # taker BUY token1: taker gets YES
    (False, True, "maker", False),  # taker SELL token1: taker gives YES
    (True, False, "taker", False),  # taker BUY token2: taker gets NO = short YES
    (False, False, "maker", True),  # taker SELL token2: taker gives NO = long YES
])
def test_token_flow_mapping(buys, side1, receiver, gains_yes):
    f = fills([(0, A, B, buys, side1, 10, 0.5)])  # maker A, taker B
    exp_recv, exp_give = (B, A) if receiver == "taker" else (A, B)
    assert int(f.receiver[0]) == exp_recv and int(f.giver[0]) == exp_give
    assert bool(f.taker_gains_yes[0]) is gains_yes
    assert int(f.buyer[0]) == (B if gains_yes else A)
    assert int(f.seller[0]) == (A if gains_yes else B)


def test_self_match_is_wash_by_construction():
    f = fills([(0, A, A, True, True, 100, 0.5), (1, A, B, True, True, 100, 0.5)])
    assert core.self_matched(f).tolist() == [True, False]
    res = core.detect(f, core.WashParams())
    assert res["self_frac"].tolist() == [1.0, 0.0]
    assert res["rt_frac"][0] == 0 and res["ring_frac"][0] == 0


def test_fifo_matching_partial_price_and_time_limit():
    # legs: +1 (lo->hi) 100 @0.50, then -1 60 @0.50, then -1 60 @0.50, then -1 50 @0.60
    ts, d = [0, 10, 20, 30], [1, -1, -1, -1]
    q, p = [100, 60, 60, 50], [0.50, 0.50, 0.50, 0.60]
    ms = core.match_round_trips(ts, d, q, p, 3600, 0.01)
    # FIFO: the first -1 takes 60 of the open 100; the second takes the remaining 40; the 0.60
    # leg is outside the price tolerance and matches nothing
    assert [(i, j, round(m)) for i, j, m in ms] == [(0, 1, 60), (0, 2, 40)]
    # the time limit: a way back after more than T is not a round trip
    assert core.match_round_trips([0, 4000], [1, -1], [10, 10], [0.5, 0.5], 3600, 0.01) == []
    assert len(core.match_round_trips([0, 4000], [1, -1], [10, 10], [0.5, 0.5], 86400, 0.01)) == 1
    # an old leg that fails the price test is skipped, not consumed: the later one still matches
    ms = core.match_round_trips([0, 5, 10], [1, 1, -1], [10, 10, 10], [0.30, 0.50, 0.50], 3600, 0.01)  # noqa: E501
    assert [(i, j) for i, j, _ in ms] == [(1, 2)]


def test_pair_round_trip_flagged_with_numbers():
    f = fills([(0, A, B, True, True, 100, 0.50), (60, B, A, True, True, 100, 0.505)])
    r = core.pair_round_trips(f, core.WashParams())
    assert len(r["pairs"]) == 1
    p = r["pairs"][0]
    assert p["n_matches"] == 1 and p["cancellation"] == pytest.approx(1.0)
    assert p["matched_usd"] == pytest.approx(f.usd.sum())
    assert r["frac"].tolist() == [1.0, 1.0]


def test_pair_not_flagged_when_it_carries_inventory_or_is_a_set_or_too_diluted():
    prm = core.WashParams()
    # inventory: 300 tokens one way, 100 back -> net 200 / gross 400: cancellation 0.5
    inv = fills([(0, A, B, True, True, 300, 0.5), (60, B, A, True, True, 100, 0.5)])
    assert core.pair_round_trips(inv, prm)["pairs"] == []
    # buying YES and then NO from the same wallet moves everything one way (a complete set)
    st = fills([(0, A, B, True, True, 100, 0.5), (60, A, B, True, False, 100, 0.5)])
    assert core.pair_round_trips(st, prm)["pairs"] == []
    # a round trip that is only a sliver of both wallets' volume (intermediaries)
    rows = [(0, A, B, True, True, 100, 0.5), (60, B, A, True, True, 100, 0.5)]
    rows += [(100 + i, A, 1000 + i, True, True, 1000, 0.5) for i in range(5)]
    rows += [(200 + i, B, 2000 + i, True, True, 1000, 0.5) for i in range(5)]
    assert core.pair_round_trips(fills(rows), prm)["pairs"] == []


def test_round_trip_time_limit_and_tiers():
    f = fills([(0, A, B, True, True, 100, 0.5), (7200, B, A, True, True, 100, 0.5)])
    r = core.pair_round_trips(f, core.WashParams())
    assert r["pairs"] == [] and r["frac"].sum() == 0 and r["frac_long"].sum() == 2.0


def test_ring_flow_cancellation_on_toy_graph():
    prm = core.WashParams()
    ring = fills([(0, A, B, True, True, 100, 0.5),   # A -> B
                  (10, B, C, True, True, 100, 0.5),  # B -> C
                  (20, C, A, True, True, 100, 0.5)])  # C -> A
    r = core.find_rings(ring, np.ones(3), prm)
    assert len(r["rings"]) == 1
    g = r["rings"][0]
    assert g["n_wallets"] == 3 and g["cancellation"] == pytest.approx(1.0)
    assert g["share"] == pytest.approx(1.0) and g["member_net_shares"] == pytest.approx([0, 0, 0])
    assert r["frac"].tolist() == [1.0, 1.0, 1.0]
    # a chain A -> B -> C -> D never comes back: members B and C net to zero but A and D do not
    chain = fills([(0, A, B, True, True, 100, 0.5), (10, B, C, True, True, 100, 0.5),
                   (20, C, D, True, True, 100, 0.5)])
    assert core.find_rings(chain, np.ones(3), prm)["rings"] == []


def test_ring_member_with_outside_volume_is_peeled_off():
    prm = core.WashParams()
    rows = [(0, A, B, True, True, 100, 0.5), (10, B, C, True, True, 100, 0.5),
            (20, C, A, True, True, 100, 0.5),
            (30, A, 99, True, True, 5000, 0.5)]  # A also trades a lot outside the group
    r = core.find_rings(fills(rows), np.ones(4), prm)
    assert r["rings"] == []  # without A the rest is a chain, not a ring


def test_dedup_never_counts_a_fill_twice():
    s, r, g = core.allocate([1, 0, 0, 0], [1, 0.7, 0.2, 0], [1, 0.6, 0.9, 0.5])
    assert (s + r + g).max() <= 1.0 + 1e-12
    assert s.tolist() == [1, 0, 0, 0] and r.tolist() == [0, 0.7, 0.2, 0]
    assert g.tolist() == pytest.approx([0, 0.3, 0.8, 0.5])


def test_detect_total_never_exceeds_reported_volume():
    rows = [(0, A, B, True, True, 100, 0.5), (60, B, A, True, True, 100, 0.5),
            (70, C, C, True, True, 50, 0.5)]
    f = fills(rows)
    res = core.detect(f, core.WashParams())
    tot = res["self_frac"] + res["rt_frac"] + res["ring_frac"]
    assert (tot <= 1 + 1e-12).all()
    assert (tot * f.usd).sum() == pytest.approx(f.usd.sum())


# ---- co-trading null model ----------------------------------------------------------------

def events(rows):
    k, block, taker, d, ts = (np.array(c) for c in zip(*rows, strict=True))
    return links.order_events(k, block, taker.astype(np.uint64), d, ts)


def test_coincident_pairs_same_direction_within_one_block_and_crowd_cap():
    ev = events([(0, 100, A, 1, 0), (0, 101, B, 1, 0), (0, 100, C, -1, 0),  # A,B coincide
                 (0, 105, D, 1, 0)])
    cp = links.coincident_pairs(ev)
    assert list(zip(cp["u"].tolist(), cp["v"].tolist(), strict=True)) == [(A, B)]
    crowd = events([(0, 100, w, 1, 0) for w in range(1, 10)])
    assert len(links.coincident_pairs(crowd)["u"]) == 0  # 9 orders in one block: skipped


def test_collision_probability_and_shuffle_keeps_block_multiset():
    ev = events([(0, 100, A, 1, 0), (0, 101, B, 1, 0), (0, 500, C, 1, 0), (0, 900, D, -1, 0)])
    cs = links.collision_stats(ev)
    assert cs["n"].tolist() == [4] and cs["s"].tolist() == [1]  # one close pair out of C(4,2)=6
    sh = links.shuffle_blocks(ev, np.random.default_rng(1))
    assert sorted(sh["block"].tolist()) == sorted(ev["block"].tolist())
    assert sh["taker"].tolist() == ev["taker"].tolist()


def test_expected_coincidences_match_simulation():
    """The analytic expectation sum(n_u n_v P) agrees with the shuffled-data average."""
    rng = np.random.default_rng(0)
    n = 400
    blocks = rng.integers(0, 300, n)
    wallets = rng.integers(1, 40, n)
    ev = links.order_events(np.zeros(n, int), blocks, wallets.astype(np.uint64),
                            np.where(rng.random(n) < 0.5, 1, -1), np.zeros(n, int))
    cs = links.collision_stats(ev)
    p = cs["s"][0] / (cs["n"][0] * (cs["n"][0] - 1) / 2)
    wd = links.wallet_day_counts(ev)
    plus, minus = wd["n_plus"].astype(float), wd["n_minus"].astype(float)
    exp = ((plus.sum() ** 2 - (plus**2).sum()) + (minus.sum() ** 2 - (minus**2).sum())) / 2 * p
    sims = [len(links.coincident_pairs(links.shuffle_blocks(ev, np.random.default_rng(s)),
                                       max_crowd=10**6)["u"]) for s in range(30)]
    assert np.mean(sims) == pytest.approx(exp, rel=0.15)  # same wallet pairs are excluded: slight gap  # noqa: E501


def test_bh_poisson_and_link_group_splitting():
    p = np.array([1e-8, 0.5, 1e-6, 0.9])
    assert links.benjamini_hochberg(p, 0.01).tolist() == [True, False, True, False]
    assert links.poisson_sf(np.array([3]), np.array([0.001]))[0] < 1e-8
    # a chain of 5 wallets, weak links in the middle: cap of 3 wallets splits at weight 1
    u = np.array([1, 2, 3, 4], np.uint64)
    v = np.array([2, 3, 4, 5], np.uint64)
    lab, split = links.link_groups(u, v, np.array([9, 1, 1, 9]), max_size=3)
    assert split == 1 and lab[0] >= 0 and lab[3] >= 0 and lab[0] != lab[3]


def test_circular_shift_keeps_each_wallets_own_rhythm():
    rng = np.random.default_rng(5)
    # wallet 1 fires a burst of 3 orders 2 blocks apart, wallet 2 a single order; one market-day
    ev = events([(0, 100, 1, 1, 0), (0, 102, 1, 1, 0), (0, 104, 1, 1, 0), (0, 150, 2, 1, 0),
                 (0, 190, 3, -1, 0)])
    for seed in range(20):
        sh = links.shift_blocks(ev, np.random.default_rng(seed))
        w1 = sorted(sh["block"][sh["taker"] == 1].tolist())
        gaps = [(b - a) % 91 for a, b in zip(w1, w1[1:] + w1[:1], strict=True)]
        assert sorted(gaps) == [2, 2, 87]  # circular gaps of the burst are unchanged
        assert 100 <= sh["block"].min() and sh["block"].max() <= 190
    del rng


def test_expected_markets_statistic_is_bernoulli_sum():
    # two markets, equal chance 0.1 each: the expected number of markets with a hit is 0.2, not
    # the expected number of coincident order pairs (which would be larger when pairs repeat)
    lam = np.array([0.1, 0.1])
    mu = (1 - np.exp(-lam)).sum()
    assert mu == pytest.approx(0.19032, abs=1e-4)
    assert links.poisson_sf(np.array([2]), np.array([mu]))[0] == pytest.approx(0.0161, abs=1e-3)
