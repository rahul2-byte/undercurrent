"""Wash-like trading detectors: pure numpy/python functions on the fills of a set of markets.

What: given fills (who gave tokens to whom, how many, at what price), find three kinds of
"wash-like" volume and say, for every fill, which share of it is wash-like:

1. self-matched fills: maker == taker (no change of owner at all);
2. pair round trips: wallet a gives YES exposure to b and b gives it back within T at a
   similar price (FIFO quantity matching), for pairs whose position nets to about zero;
3. rings: groups of 3+ wallets that trade mostly with each other and whose net position
   change inside the group is about zero for every member (a -> b -> c -> a).

Why this design (the long version is docs/methods/wash.md and docs/decisions/0009):
* Token flow, not "BUY/SELL". A fill moves outcome tokens from the maker to the taker (taker
  BUY) or back (taker SELL). A round trip is "tokens of the SAME outcome go a -> b, then b -> a".
  (Buying YES and NO from the same wallet looks flat in YES-equivalent exposure but moves
  everything one way: it is a complete set, not a round trip, so legs are matched per token.)
  Direction for co-trading is on the YES scale: receiving YES or giving NO is "buy YES".
* Cancellation is the signal. Wash trading changes nobody's position: money and tokens go
  round and come back. A legitimate market maker also trades back and forth, but ends up
  with inventory. So every flagged pair or group must net to about zero (cancellation =
  1 - sum over tokens |net| / gross, in shares) and trade mostly with each other (a wallet
  that round-trips with 50 different counterparties is an intermediary, not a wash pair).
* Each fill is counted once. Detectors run in a fixed order (self, round trip, ring) and each
  one only gets the quantity the previous ones left, so the wash USD of a market never exceeds
  its reported USD and never double counts.
* No graph library. Connected components come from scipy; a ring is found by peeling: start
  from a connected component of the pruned graph and repeatedly drop members that break the
  conditions (net flow not ~0, or too much volume outside the group).

Wording: "wash-like", "self-matched", "linked". Nothing here says anything about intent.
"""

from __future__ import annotations

from collections import deque
from dataclasses import asdict, dataclass

import numpy as np
from scipy.sparse import coo_matrix
from scipy.sparse.csgraph import connected_components

EPS = 1e-9
DAY = 86400


@dataclass(frozen=True)
class WashParams:
    """Every tunable number in one place (written into wash_eval.json)."""

    # Pair round trips
    rt_window_s: int = 3600  # T: the way back must come within 1 h (the flagged tier)
    rt_window_long_s: int = 86400  # sensitivity tier: 24 h (reported, not in adjusted volume)
    price_tol: float = 0.01  # |delta YES price| of the two legs, one cent
    min_pair_usd: float = 20.0  # matched round-trip USD for a pair to count at all
    min_pair_cancel: float = 0.8  # 1 - sum_tokens |net| / gross over all fills of the pair
    min_pair_share: float = 0.5  # pair USD / own USD in the market, for BOTH wallets
    strong_matches: int = 3  # pairs with this many matched round trips are the "repeated" tier
    # Rings
    ring_min_edge_usd: float = 20.0  # weak edges (mutual USD below this) are pruned
    ring_min_members: int = 3
    ring_min_usd: float = 50.0  # USD inside the group
    ring_min_cancel: float = 0.8  # per member: 1 - |net| / gross inside the group
    ring_min_share: float = 0.7  # per member: in-group USD / own USD in that market-day

    def as_dict(self) -> dict:
        return asdict(self)


@dataclass
class Fills:
    """Fills of several markets in chain order inside each market. `k` is the market index."""

    k: np.ndarray  # int, market (or market-window) index
    ts: np.ndarray  # unix seconds
    maker: np.ndarray  # wallet ids (64-bit hash of the address; int64 or uint64)
    taker: np.ndarray
    taker_buys: np.ndarray  # bool: taker_direction == BUY (the taker RECEIVES the token)
    side1: np.ndarray  # bool: nonusdc_side == token1 (YES token), else token2 (NO token)
    q: np.ndarray  # tokens moved
    p: np.ndarray  # YES-scale price
    usd: np.ndarray  # reported USD of the fill (price of the token traded x tokens)
    block: np.ndarray | None = None
    log_index: np.ndarray | None = None

    def __len__(self) -> int:
        return len(self.k)

    @property
    def receiver(self) -> np.ndarray:
        """Wallet that receives the outcome token."""
        return np.where(self.taker_buys, self.taker, self.maker)

    @property
    def giver(self) -> np.ndarray:
        return np.where(self.taker_buys, self.maker, self.taker)

    @property
    def taker_gains_yes(self) -> np.ndarray:
        return taker_gains_yes(self.taker_buys, self.side1)

    @property
    def buyer(self) -> np.ndarray:
        """Wallet whose YES-equivalent exposure goes up in the fill."""
        return np.where(self.taker_gains_yes, self.taker, self.maker)

    @property
    def seller(self) -> np.ndarray:
        return np.where(self.taker_gains_yes, self.maker, self.taker)


def taker_gains_yes(direction_is_buy: np.ndarray, side_is_token1: np.ndarray) -> np.ndarray:
    """Token-flow mapping for every (taker_direction, nonusdc_side) combination.

    taker BUY  token1: taker receives YES  -> exposure +q  (maker gives YES)
    taker SELL token1: taker gives YES     -> exposure -q
    taker BUY  token2: taker receives NO   -> exposure -q  (owning NO = short YES)
    taker SELL token2: taker gives NO      -> exposure +q
    """
    return np.asarray(direction_is_buy, bool) == np.asarray(side_is_token1, bool)


def allocate(self_frac, rt_frac, ring_frac) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
    """Deduplicate the three detectors: a fill's quantity is given out in the order self ->
    round trip -> ring, each taking at most what is left. Inputs are the fractions of the fill
    each detector found on its own (rt_frac and ring_frac measured against the whole fill).
    Returns the disjoint fractions; they always add up to at most 1."""
    s = np.clip(np.asarray(self_frac, float), 0.0, 1.0)
    r = np.minimum(np.clip(np.asarray(rt_frac, float), 0.0, 1.0), 1.0 - s)
    g = np.minimum(np.clip(np.asarray(ring_frac, float), 0.0, 1.0), 1.0 - s - r)
    return s, r, g


# ------------------------------------------------------------------------------------------
# 1. Self-matched fills
# ------------------------------------------------------------------------------------------

def self_matched(f: Fills) -> np.ndarray:
    """maker == taker: tokens go from a wallet to itself. Wash by construction."""
    return f.maker == f.taker


# ------------------------------------------------------------------------------------------
# 2. Pair round trips
# ------------------------------------------------------------------------------------------

def match_round_trips(
    ts: list[float], d: list[int], q: list[float], p: list[float], window_s: float, tol: float
) -> list[tuple[int, int, float]]:
    """FIFO matching of opposite legs of ONE pair in ONE market (legs sorted by time).

    d is +1 when exposure moves lo -> hi and -1 when it moves hi -> lo. A leg is matched against
    the oldest still-open legs of the opposite direction that are at most `window_s` older and
    within `tol` in price; partial quantities leave the rest of the leg open. Returns
    (earlier_leg, later_leg, matched_tokens) triples. Legs that fail the price test are
    skipped, not consumed, so a mismatched old leg cannot block a later matching one.
    """
    rem = list(q)
    open_legs: dict[int, deque[int]] = {1: deque(), -1: deque()}
    out: list[tuple[int, int, float]] = []
    for i in range(len(ts)):
        opp = open_legs[-d[i]]
        while opp and ts[opp[0]] < ts[i] - window_s:
            opp.popleft()
        if opp and rem[i] > EPS:
            keep: deque[int] = deque()
            for j in opp:
                if rem[i] > EPS and rem[j] > EPS and abs(p[j] - p[i]) <= tol + 1e-9:
                    m = min(rem[i], rem[j])
                    rem[i] -= m
                    rem[j] -= m
                    out.append((j, i, m))
                if rem[j] > EPS:
                    keep.append(j)
            open_legs[-d[i]] = keep
        if rem[i] > EPS:
            open_legs[d[i]].append(i)
    return out


def _nodes(gid: np.ndarray, a: np.ndarray, b: np.ndarray, usd: np.ndarray) -> dict:
    """Node table of (group, wallet): node ids of the two ends of every fill, the group and
    wallet of each node and each node's total USD in its group (both roles)."""
    n = len(gid)
    g2 = np.concatenate([gid, gid])
    w2 = np.concatenate([a, b])
    order = np.lexsort((w2, g2))
    g_s, w_s = g2[order], w2[order]
    newnode = np.concatenate([[True], (g_s[1:] != g_s[:-1]) | (w_s[1:] != w_s[:-1])])
    node_of_sorted = np.cumsum(newnode) - 1
    node = np.empty(2 * n, np.int64)
    node[order] = node_of_sorted
    n_nodes = int(node_of_sorted[-1]) + 1
    na, nb = node[:n], node[n:]
    vol = np.bincount(na, weights=usd, minlength=n_nodes) + np.bincount(
        nb, weights=usd, minlength=n_nodes)
    return {"na": na, "nb": nb, "gid": g_s[newnode], "wallet": w_s[newnode], "vol": vol,
            "n": n_nodes}


def _group_starts(*keys: np.ndarray) -> np.ndarray:
    """Start index of every run of equal key tuples in arrays that are already sorted."""
    ch = np.zeros(len(keys[0]) - 1, bool)
    for kk in keys:
        ch |= kk[1:] != kk[:-1]
    return np.concatenate([[0], np.flatnonzero(ch) + 1])


def pair_round_trips(f: Fills, prm: WashParams, skip: np.ndarray | None = None) -> dict:
    """Find wash-like pair round trips in every (market, wallet pair).

    Legs are matched per outcome token. A pair is flagged when (1) tokens of one outcome went
    both ways, (2) its fills in the market net to about zero (cancellation), (3) the pair is
    most of both wallets' volume in that market (so an intermediary that round-trips with many
    counterparties is not flagged) and (4) the matched round-trip USD is at least a minimum.
    Returns {"pairs": [row dicts of flagged pairs], "frac": per-fill matched fraction (1 h
    tier), "frac_long": the 24 h tier, "frac_strong": the part of "frac" that belongs to
    pairs with at least `strong_matches` round trips}.
    `skip` marks fills already taken by an earlier detector.
    """
    n = len(f)
    frac, frac_long, frac_strong = np.zeros(n), np.zeros(n), np.zeros(n)
    pairs: list[dict] = []
    res = {"pairs": pairs, "frac": frac, "frac_long": frac_long, "frac_strong": frac_strong}
    if n == 0:
        return res
    recv, give = f.receiver, f.giver
    lo, hi = np.minimum(recv, give), np.maximum(recv, give)
    d = np.where(recv == hi, 1, -1)  # +1: tokens move lo -> hi
    side = (~f.side1).astype(np.int64)  # 0 = YES token, 1 = NO token
    ok = np.ones(n, bool) if skip is None else ~skip
    ok &= lo != hi
    idx = np.flatnonzero(ok)
    if len(idx) == 0:
        return res
    # (1) token-level candidates: some token went both ways
    o1 = idx[np.lexsort((idx, side[idx], hi[idx], lo[idx], f.k[idx]))]
    st1 = _group_starts(f.k[o1], lo[o1], hi[o1], side[o1])
    both = (np.add.reduceat((d[o1] > 0).astype(np.int64), st1) > 0) & (
        np.add.reduceat((d[o1] < 0).astype(np.int64), st1) > 0)
    if not both.any():
        return res
    cand_fill = np.zeros(n, bool)
    cand_fill[o1] = np.repeat(both, np.diff(np.concatenate([st1, [len(o1)]])))
    # (2) the same fills grouped by pair (both tokens together), candidate pairs only
    o2 = idx[np.lexsort((idx, hi[idx], lo[idx], f.k[idx]))]
    st2 = _group_starts(f.k[o2], lo[o2], hi[o2])
    en2 = np.concatenate([st2[1:], [len(o2)]])
    cand = np.flatnonzero(np.add.reduceat(cand_fill[o2].astype(np.int64), st2) > 0)
    nodes = _nodes(f.k, recv, give, f.usd)
    n_lo = np.where(recv == lo, nodes["na"], nodes["nb"])
    n_hi = np.where(recv == hi, nodes["na"], nodes["nb"])
    sel = np.concatenate([np.arange(st2[c], en2[c]) for c in cand])
    gi = o2[sel]
    ts_l, d_l, side_l = f.ts[gi].tolist(), d[gi].tolist(), side[gi].tolist()
    q_l, p_l, usd_l = f.q[gi].tolist(), f.p[gi].tolist(), f.usd[gi].tolist()
    lens = (en2[cand] - st2[cand]).tolist()
    pos = 0
    for ln in lens:
        a, b = pos, pos + ln
        pos = b
        q_s, d_s, sd_s, usd_s = q_l[a:b], d_l[a:b], side_l[a:b], usd_l[a:b]
        gross = sum(q_s)
        net = [sum(x * y for x, y, z in zip(q_s, d_s, sd_s, strict=True) if z == t)
               for t in (0, 1)]
        cancel = 1.0 - (abs(net[0]) + abs(net[1])) / gross if gross > EPS else 0.0
        if cancel < prm.min_pair_cancel:
            continue
        pair_usd = sum(usd_s)
        first = gi[a]
        share = min(pair_usd / max(nodes["vol"][n_lo[first]], EPS),
                    pair_usd / max(nodes["vol"][n_hi[first]], EPS))
        if share < prm.min_pair_share:
            continue
        for tier, window in (("short", prm.rt_window_s), ("long", prm.rt_window_long_s)):
            ms: list[tuple[int, int, float]] = []
            for t in (0, 1):
                loc = [i for i, z in enumerate(sd_s) if z == t]
                if len(loc) < 2:
                    continue
                sub = match_round_trips([ts_l[a + i] for i in loc], [d_s[i] for i in loc],
                                        [q_s[i] for i in loc], [p_l[a + i] for i in loc],
                                        window, prm.price_tol)
                ms += [(loc[i], loc[j], m) for i, j, m in sub]
            if not ms:
                continue
            m_usd = sum(m * (usd_s[i] / q_s[i] + usd_s[j] / q_s[j]) for i, j, m in ms
                        if q_s[i] > EPS and q_s[j] > EPS)
            if m_usd < prm.min_pair_usd:
                continue
            strong = len(ms) >= prm.strong_matches
            for i, j, m in ms:
                for x in (i, j):
                    v = m / q_s[x] if q_s[x] > EPS else 0.0
                    if tier == "short":
                        frac[gi[a + x]] += v
                        if strong:
                            frac_strong[gi[a + x]] += v
                    else:
                        frac_long[gi[a + x]] += v
            if tier == "short":
                lags = [ts_l[a + j] - ts_l[a + i] for i, j, _ in ms]
                pairs.append({
                    "k": int(f.k[first]), "w1": int(lo[first]), "w2": int(hi[first]),
                    "matched_usd": m_usd, "n_matches": len(ms),
                    "median_lag_s": float(np.median(lags)), "cancellation": cancel,
                    "share": share, "gross_usd": float(pair_usd),
                    "net_tokens_lo_to_hi": [net[0], net[1]], "gross_shares": gross,
                    "n_fills": ln, "first_ts": int(min(ts_l[a:b])), "last_ts": int(max(ts_l[a:b])),
                })
    for arr in (frac, frac_long, frac_strong):
        np.clip(arr, 0.0, 1.0, out=arr)
    np.maximum(frac_long, frac, out=frac_long)
    return res


# ------------------------------------------------------------------------------------------
# 3. Rings
# ------------------------------------------------------------------------------------------

def find_rings(f: Fills, rem: np.ndarray, prm: WashParams) -> dict:
    """Dense groups of wallets whose token flow inside the group nets to about zero.

    `rem` is the fraction of each fill still available (not taken by self or round-trip
    detection). Works per (market, UTC day): a ring that lives in one day is found whole,
    and groups of different days are joined later by shared wallets (clusters).
    Returns {"rings": [dicts], "frac": per-fill ring fraction (of the whole fill)}.
    """
    n = len(f)
    out_frac = np.zeros(n)
    rings: list[dict] = []
    avail = (rem > EPS) & (f.maker != f.taker)
    if not avail.any():
        return {"rings": rings, "frac": out_frac}
    fi = np.flatnonzero(avail)
    recv, give = f.receiver[fi], f.giver[fi]
    gid = f.k[fi].astype(np.int64) * 100_000 + (f.ts[fi] // DAY).astype(np.int64)
    qrem = f.q[fi] * rem[fi]
    usd_full = f.usd[fi]
    usd_rem = usd_full * rem[fi]
    sd = f.side1[fi]
    nt = _nodes(gid, recv, give, usd_full)
    nr, ng, n_nodes = nt["na"], nt["nb"], nt["n"]
    node_gid, node_wallet, node_vol = nt["gid"], nt["wallet"], nt["vol"]
    # edges: unique unordered node pairs
    elo, ehi = np.minimum(nr, ng), np.maximum(nr, ng)
    ukey, einv = np.unique(elo * n_nodes + ehi, return_inverse=True)
    ne = len(ukey)
    e_u, e_v = ukey // n_nodes, ukey % n_nodes
    e_usd = np.bincount(einv, weights=usd_rem, minlength=ne)
    dd = np.where(nr == ehi, 1.0, -1.0)  # +1: tokens move lo -> hi
    e_net1 = np.bincount(einv, weights=np.where(sd, dd * qrem, 0.0), minlength=ne)
    e_net2 = np.bincount(einv, weights=np.where(sd, 0.0, dd * qrem), minlength=ne)
    e_gross = np.bincount(einv, weights=qrem, minlength=ne)
    alive = e_usd >= prm.ring_min_edge_usd
    # 2-core: every member needs at least two partners
    while True:
        deg = np.bincount(e_u[alive], minlength=n_nodes) + np.bincount(e_v[alive], minlength=n_nodes)  # noqa: E501
        keep = alive & (deg[e_u] >= 2) & (deg[e_v] >= 2)
        if keep.sum() == alive.sum():
            break
        alive = keep
    if not alive.any():
        return {"rings": rings, "frac": out_frac}
    ea = np.flatnonzero(alive)
    groups: list[np.ndarray] = []  # edge index arrays of accepted rings
    stack = _components(e_u[ea], e_v[ea], ea, prm.ring_min_members)
    while stack:
        eidx = stack.pop()
        u, v = e_u[eidx], e_v[eidx]
        nodes = np.unique(np.concatenate([u, v]))
        lu, lv = np.searchsorted(nodes, u), np.searchsorted(nodes, v)
        m = len(nodes)
        gross = np.bincount(lu, e_gross[eidx], m) + np.bincount(lv, e_gross[eidx], m)
        net1 = np.bincount(lv, e_net1[eidx], m) - np.bincount(lu, e_net1[eidx], m)
        net2 = np.bincount(lv, e_net2[eidx], m) - np.bincount(lu, e_net2[eidx], m)
        usd_in = np.bincount(lu, e_usd[eidx], m) + np.bincount(lv, e_usd[eidx], m)
        deg = np.bincount(lu, minlength=m) + np.bincount(lv, minlength=m)
        net_abs = np.abs(net1) + np.abs(net2)
        with np.errstate(divide="ignore", invalid="ignore"):
            cancel = np.where(gross > EPS, 1.0 - net_abs / gross, 0.0)
            share = np.where(node_vol[nodes] > EPS, usd_in / node_vol[nodes], 0.0)
        bad = (cancel < prm.ring_min_cancel) | (share < prm.ring_min_share) | (deg < 2)
        if not bad.any():
            if e_usd[eidx].sum() >= prm.ring_min_usd:
                groups.append(eidx)
                tot_gross = float(gross.sum())
                cancel_g = float(1.0 - net_abs.sum() / tot_gross) if tot_gross else 0.0
                share_g = float(usd_in.sum() / node_vol[nodes].sum())
                rings.append({
                    "k": int(node_gid[nodes[0]] // 100_000),
                    "day": int(node_gid[nodes[0]] % 100_000),
                    "wallets": [int(node_wallet[x]) for x in nodes],
                    "n_wallets": m, "usd": float(e_usd[eidx].sum()),
                    "cancellation": cancel_g, "share": share_g, "score": cancel_g * share_g,
                    "member_cancel": cancel.tolist(), "member_net_shares": net_abs.tolist(),
                    "member_usd": usd_in.tolist(), "member_gross_shares": gross.tolist(),
                    "edges": [(int(node_wallet[a]), int(node_wallet[b]), float(c), float(x1),
                               float(x2), float(g_))
                              for a, b, c, x1, x2, g_ in zip(
                                  u, v, e_usd[eidx], e_net1[eidx], e_net2[eidx], e_gross[eidx],
                                  strict=True)],
                })
            continue
        good_node = np.ones(n_nodes, bool)
        good_node[nodes[bad]] = False
        sub = eidx[good_node[e_u[eidx]] & good_node[e_v[eidx]]]
        if len(sub):
            stack.extend(_components(e_u[sub], e_v[sub], sub, prm.ring_min_members))
    if groups:
        in_ring = np.zeros(ne, bool)
        for g in groups:
            in_ring[g] = True
        hit = in_ring[einv]
        out_frac[fi[hit]] = rem[fi[hit]]
    return {"rings": rings, "frac": out_frac}


def _components(u: np.ndarray, v: np.ndarray, eidx: np.ndarray, min_nodes: int
                ) -> list[np.ndarray]:
    """Split an edge list into connected components (as arrays of edge indices) with at least
    `min_nodes` nodes."""
    if len(u) == 0:
        return []
    ids, inv = np.unique(np.concatenate([u, v]), return_inverse=True)
    m = len(ids)
    lu, lv = inv[: len(u)], inv[len(u):]
    g = coo_matrix((np.ones(len(u)), (lu, lv)), shape=(m, m))
    _, lab = connected_components(g, directed=False)
    sizes = np.bincount(lab)
    elab = lab[lu]
    return [eidx[elab == c] for c in np.flatnonzero(sizes >= min_nodes)]


# ------------------------------------------------------------------------------------------
# All detectors together
# ------------------------------------------------------------------------------------------

def detect(f: Fills, prm: WashParams) -> dict:
    """Run self -> round trip -> ring and return disjoint per-fill fractions plus the evidence."""
    s = self_matched(f).astype(float)
    rt = pair_round_trips(f, prm, skip=s > 0)
    s_frac, rt_frac, _ = allocate(s, rt["frac"], np.zeros(len(f)))
    ring = find_rings(f, 1.0 - s_frac - rt_frac, prm)
    s_frac, rt_frac, ring_frac = allocate(s, rt["frac"], ring["frac"])
    # tiers kept for reporting only (not added to the disjoint split above)
    _, rt_long, _ = allocate(s, rt["frac_long"], np.zeros(len(f)))
    _, rt_strong, _ = allocate(s, rt["frac_strong"], np.zeros(len(f)))
    return {
        "self_frac": s_frac, "rt_frac": rt_frac, "ring_frac": ring_frac, "rt_long_frac": rt_long,
        "rt_strong_frac": rt_strong, "pairs": rt["pairs"], "rings": ring["rings"],
    }
