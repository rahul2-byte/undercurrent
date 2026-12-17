"""Linked wallets by co-trading: the null models and the pair statistics.

What: two wallets are "linked" when they repeatedly place same-direction taker orders in the
same or the adjacent block (a window of +-1 block) of the same market, in more distinct markets
than chance explains.

Why this design:
* Wallets that are run by the same person or bot often fire orders together: same side, same
  moment. One coincidence means nothing (a crowd reacting to news does it all the time); the same
  pair coinciding in many different markets does. The evidence is therefore a COUNT OF MARKETS
  (at least one coincidence in the market), not of coincidences.
* One statistic everywhere. Observed X = number of markets with at least one coincidence.
  Expected under the null: for each market-day g, the expected number of coincident order pairs of
  the two wallets is lam_g = P_g (n_u+ n_v+ + n_u- n_v-), n+ / n- being their buy-YES / sell-YES
  orders that day and P_g the null probability that two given orders land within +-1 block. A
  market's probability of at least one coincidence is 1 - exp(-sum of lam_g over its days), and the
  expected X is mu = the sum of that over markets. The test is the Poisson tail P(Poisson(mu) >= X):
  the number of markets is a sum of independent Bernoulli variables, whose variance is at most mu,
  so the Poisson tail is conservative (too large) and never too optimistic. Lift = X / mu.
* Two nulls, because a null that is too easy makes bursty bots look "linked":
  - permutation: block numbers are permuted among the orders of each market-day (keeps who traded
    and how busy the day was; breaks who traded when). P_g = S / C(N, 2), S = order pairs of that
    day already within +-1 block. This is the null behind mu. It also destroys each wallet's OWN
    timing pattern, so two independent bots that both trade in bursts coincide more often than mu.
  - circular shift: each wallet's orders of a market-day are shifted together, circularly, by a
    random amount within the day's block range. Each wallet keeps its own rhythm (bursts stay
    bursts) and only the alignment between wallets is broken. It is used to measure the false-link
    rate: pairs that pass the test on shifted data are false links by construction.
* Crowds are excluded: an order with more than MAX_CROWD same-direction orders within +-1 block
  is skipped (bots reacting to the same price tick are not evidence of a shared operator).
* The decision is the Poisson tail, a Benjamini-Hochberg cut and a minimum lift. The same
  pipeline runs on both nulls to measure the false-link rate.
* Funding links (USDC transfers between wallets) are not in the dataset; they are the obvious
  next step with a Polygon RPC.
"""

from __future__ import annotations

import numpy as np

MAX_CROWD = 6  # same-direction orders within +-1 block above which an order is skipped
BLOCK_BITS = 40
GID_MULT = 100_000


def order_events(k, block, taker, direction, ts) -> dict[str, np.ndarray]:
    """Unique taker orders: one row per (market, taker, block, YES direction), sorted by
    (market, direction, block, taker). `direction` is +1 when the taker's YES exposure goes up."""
    k = np.asarray(k, np.int64)
    block = np.asarray(block, np.int64)
    taker = np.asarray(taker)
    dbit = (np.asarray(direction) > 0).astype(np.int64)
    ts = np.asarray(ts, np.int64)
    order = np.lexsort((taker, block, dbit, k))
    k, block, taker, dbit, ts = k[order], block[order], taker[order], dbit[order], ts[order]
    first = np.ones(len(k), bool)
    if len(k) > 1:
        first[1:] = (k[1:] != k[:-1]) | (block[1:] != block[:-1]) | (taker[1:] != taker[:-1]) | (
            dbit[1:] != dbit[:-1])
    return {"k": k[first], "block": block[first], "taker": taker[first], "dbit": dbit[first],
            "ts": ts[first]}


def _gid(ev: dict) -> np.ndarray:
    return ev["k"] * GID_MULT + ev["ts"] // 86400


def coincident_pairs(ev: dict, max_crowd: int = MAX_CROWD) -> dict[str, np.ndarray]:
    """Pairs of different wallets with same-direction orders at most one block apart in the same
    market. Returns u < v (wallet ids), the market index and the market-day id of each pair."""
    n = len(ev["k"])
    empty = {"u": np.zeros(0, np.uint64), "v": np.zeros(0, np.uint64),
             "k": np.zeros(0, np.int64), "gid": np.zeros(0, np.int64)}
    if n < 2:
        return empty
    order = np.lexsort((ev["taker"], ev["block"], ev["dbit"], ev["k"]))
    ev = {key: val[order] for key, val in ev.items()}
    key = ((ev["k"] * 2 + ev["dbit"]) << BLOCK_BITS) + ev["block"]
    lo = np.searchsorted(key, key - 1, "left")
    hi = np.searchsorted(key, key + 1, "right")
    crowd = hi - lo
    ok = crowd <= max_crowd
    count = np.where(ok, hi - np.arange(n) - 1, 0)
    total = int(count.sum())
    if total == 0:
        return empty
    ii = np.repeat(np.arange(n), count)
    offs = np.arange(total) - np.repeat(np.cumsum(count) - count, count)
    jj = ii + 1 + offs
    keep = ok[jj] & (ev["taker"][ii] != ev["taker"][jj])
    ii, jj = ii[keep], jj[keep]
    a, b = ev["taker"][ii], ev["taker"][jj]
    gid = ev["k"][ii] * GID_MULT + ev["ts"][ii] // 86400
    return {"u": np.minimum(a, b), "v": np.maximum(a, b), "k": ev["k"][ii], "gid": gid}


def shuffle_blocks(ev: dict, rng: np.random.Generator) -> dict[str, np.ndarray]:
    """The null: permute the block numbers among the orders of each market-day."""
    gid = _gid(ev)
    n = len(gid)
    s1 = np.argsort(gid, kind="stable")
    s2 = np.lexsort((rng.random(n), gid))
    block = ev["block"].copy()
    block[s1] = ev["block"][s2]
    return {**ev, "block": block}


def shift_blocks(ev: dict, rng: np.random.Generator) -> dict[str, np.ndarray]:
    """The second null: shift each wallet's orders of a market-day together, circularly, by a
    random amount inside the market-day's block range. A wallet's own timing pattern survives."""
    n = len(ev["k"])
    if n == 0:
        return ev
    gid = _gid(ev)
    ug, ginv = np.unique(gid, return_inverse=True)
    bmin = np.full(len(ug), np.iinfo(np.int64).max, np.int64)
    bmax = np.zeros(len(ug), np.int64)
    np.minimum.at(bmin, ginv, ev["block"])
    np.maximum.at(bmax, ginv, ev["block"])
    span = (bmax - bmin + 1)[ginv]
    # one shift per (market-day, wallet)
    order = np.lexsort((ev["taker"], gid))
    g, w = gid[order], ev["taker"][order]
    first = np.concatenate([[True], (g[1:] != g[:-1]) | (w[1:] != w[:-1])])
    grp = np.empty(n, np.int64)
    grp[order] = np.cumsum(first) - 1
    shift = rng.integers(0, 1 << 40, int(first.sum()))[grp] % span
    block = bmin[ginv] + (ev["block"] - bmin[ginv] + shift) % span
    return {**ev, "block": block}


def collision_stats(ev: dict) -> dict[str, np.ndarray]:
    """Per market-day: number of orders N and number of order pairs S within one block
    (any direction). The null probability that two given orders coincide is S / C(N, 2)."""
    if len(ev["k"]) == 0:
        z = np.zeros(0, np.int64)
        return {"gid": z, "n": z, "s": z}
    gid = _gid(ev)
    order = np.lexsort((ev["block"], gid))
    g, b = gid[order], ev["block"][order]
    new = np.concatenate([[True], (g[1:] != g[:-1]) | (b[1:] != b[:-1])])
    idx = np.flatnonzero(new)
    cnt = np.diff(np.concatenate([idx, [len(g)]]))
    ug, ub = g[idx], b[idx]
    same = cnt * (cnt - 1) // 2
    adj = np.zeros(len(ug), np.int64)
    nxt = (ug[1:] == ug[:-1]) & (ub[1:] == ub[:-1] + 1)
    adj[:-1] = np.where(nxt, cnt[:-1] * cnt[1:], 0)
    gids, inv = np.unique(ug, return_inverse=True)
    s = np.bincount(inv, weights=(same + adj).astype(float), minlength=len(gids))
    n = np.bincount(inv, weights=cnt.astype(float), minlength=len(gids))
    return {"gid": gids, "n": n.astype(np.int64), "s": s.astype(np.int64)}


def wallet_day_counts(ev: dict) -> dict[str, np.ndarray]:
    """Orders per (wallet, market-day) split into buy-YES and sell-YES, for the expectation."""
    gid = _gid(ev)
    order = np.lexsort((ev["taker"], gid))
    g, w, d = gid[order], ev["taker"][order], ev["dbit"][order]
    if len(g) == 0:
        z = np.zeros(0, np.int64)
        return {"wallet": np.zeros(0, np.uint64), "gid": z, "n_plus": z, "n_minus": z}
    start = np.concatenate([[True], (g[1:] != g[:-1]) | (w[1:] != w[:-1])])
    idx = np.flatnonzero(start)
    plus = np.add.reduceat(d, idx)
    tot = np.diff(np.concatenate([idx, [len(g)]]))
    return {"wallet": w[idx], "gid": g[idx], "n_plus": plus, "n_minus": tot - plus}


def poisson_sf(x: np.ndarray, lam: np.ndarray) -> np.ndarray:
    """P(Poisson(lam) >= x), vectorised."""
    from scipy.stats import poisson

    return poisson.sf(np.asarray(x) - 1, np.maximum(lam, 1e-12))


def benjamini_hochberg(p: np.ndarray, q: float) -> np.ndarray:
    """Boolean mask of the hypotheses rejected at false-discovery rate q."""
    n = len(p)
    if n == 0:
        return np.zeros(0, bool)
    order = np.argsort(p)
    thresh = q * (np.arange(1, n + 1) / n)
    passed = p[order] <= thresh
    if not passed.any():
        return np.zeros(n, bool)
    cut = np.flatnonzero(passed).max()
    out = np.zeros(n, bool)
    out[order[: cut + 1]] = True
    return out


def link_groups(u: np.ndarray, v: np.ndarray, weight: np.ndarray, max_size: int = 50
                ) -> tuple[np.ndarray, int]:
    """Connected components of the significant pairs, with a guard against chaining.

    Plain connected components can chain a whole swarm of bots that react to the same signals
    into one giant "group" (seen in the data: hundreds of wallets). A component with more than
    `max_size` wallets is therefore split by dropping its weakest edges (fewest coincident
    markets, `weight`) until every piece is small enough; edges that can never be placed in a
    small enough piece stay ungrouped (label -1). Returns (label per pair, number of components
    that needed splitting)."""
    from scipy.sparse import coo_matrix
    from scipy.sparse.csgraph import connected_components

    n = len(u)
    labels = np.full(n, -1, np.int64)
    if n == 0:
        return labels, 0

    def components(idx: np.ndarray) -> list[np.ndarray]:
        ids, inv = np.unique(np.concatenate([u[idx], v[idx]]), return_inverse=True)
        m = len(ids)
        g = coo_matrix((np.ones(len(idx)), (inv[: len(idx)], inv[len(idx):])), shape=(m, m))
        _, lab = connected_components(g, directed=False)
        sizes = np.bincount(lab)
        return [idx[lab[inv[: len(idx)]] == c] for c in range(len(sizes))], sizes

    next_label, split = 0, 0
    stack = [np.arange(n)]
    first = True
    while stack:
        idx = stack.pop()
        comps, sizes = components(idx)
        for comp, size in zip(comps, sizes, strict=True):
            if size <= max_size:
                labels[comp] = next_label
                next_label += 1
                continue
            if first:
                split += 1
            w = weight[comp]
            stronger = comp[w > w.min()]
            if len(stronger):
                stack.append(stronger)
        first = False
    return labels, split
