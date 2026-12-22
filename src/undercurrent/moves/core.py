"""The price-move detector: pure numpy functions on one market's trades.

What: given the trades of one market in one window (sorted by time), find the sustained
price moves, say exactly which trade started each one, and describe it (size, volume,
wallets, how much of it stuck, and a kind).

Why this design (the short version; the long one is docs/methods/moves.md):
* Logit space. A YES price is a probability, so it is bounded. A 5-point move at 50% and one
  at 97% are very different events; in logit space, L = log(p / (1 - p)), moves become
  comparable and roughly additive. Prices are clipped to [0.01, 0.99] first so the logit
  stays finite.
* Robust z-score. A move is "big" relative to how much that market normally moves. The
  scale is 1.4826 x MAD (median absolute deviation) of the market's own recent changes:
  unlike a standard deviation, a few earlier jumps do not inflate it. A floor stops quiet
  markets from producing absurd z-scores out of tick noise.
* Optional second trigger (off by default, decision 0017): a plain change of 10 points within
  30 minutes that holds for 3 traded minutes needs a much smaller z-score (2 instead of 6).
* Several horizons (5, 30, 120 minutes). A sudden jump shows up at 5 minutes, a steady
  climb only over hours. Each horizon is tested separately, then overlapping hits in the
  same direction are merged into one move.
* Trade-level start. The minute series finds *that* something moved; the trades say *which
  trade* moved it. The start is the first trade after the last one that was still inside
  the pre-move price band. Block number and log index make it exact on the chain.
* Honest labels. Each move is tagged `resolution` (the market simply resolved),
  `reverted` (less than 30% of the move was still there 6 hours later) or `information`.

Everything here is a function of arrays, with no database, so tests can feed it synthetic
series with known answers.
"""

from __future__ import annotations

from dataclasses import asdict, dataclass

import numpy as np

CLIP_LO, CLIP_HI = 0.01, 0.99
MAD_TO_SIGMA = 1.4826  # makes MAD comparable to a standard deviation for normal data


@dataclass(frozen=True)
class MoveParams:
    """Every tunable number in one place (written into moves_eval.json)."""

    # Which markets are analysed (applied by the runner, kept here so it is recorded).
    min_trades: int = 200
    min_usd: float = 10_000.0
    # Candidates
    horizons_min: tuple[int, ...] = (5, 30, 120)
    z_min: float = 6.0
    min_pp: float = 5.0  # absolute probability change, percentage points
    min_horizon_usd: float = 300.0  # USD traded inside the horizon
    min_horizon_trades: int = 3
    max_gap_min: int = 30  # carry the last price forward at most this long
    sigma_window_min: int = 3 * 24 * 60  # trailing window for the robust scale
    sigma_refresh_min: int = 360  # the scale is recomputed on this grid (cost control)
    sigma_min_samples: int = 30
    sigma_floor: float = 0.04  # logit units
    merge_gap_min: int = 5  # candidates closer than this (same direction) are one move
    # Second trigger for plain large jumps (decision 0017). jump_pp = 0 switches it off.
    jump_pp: float = 0.0  # absolute change, percentage points, that this trigger needs
    jump_max_h: int = 30  # only horizons up to this many minutes
    jump_usd: float = 300.0  # USD traded inside the horizon
    jump_trades: int = 3
    jump_z_min: float = 3.0  # lower z bar than z_min, because the change itself is large
    jump_sigma_unknown: float = 0.0  # stand-in scale (logit) if history is too short; 0 = none
    jump_hold: int = 1  # observed minutes in a row, up to the trigger, that must show the change
    # Start refinement
    start_pad_min: int = 30
    band_lookback_min: int = 60
    band_min_trades: int = 5
    band_k: float = 3.0
    band_floor: float = 0.10  # logit units, minimum half-width of the pre-move band
    end_tolerance: float = 0.10  # the move ends when within this share of its peak change
    # Persistence and kinds
    min_move_usd: float = 50.0  # USD traded at the new level in the first 30 min (kills dust moves)
    revert_below: float = 0.3  # retained < this -> reverted
    resolution_hi: float = 0.95
    resolution_lo: float = 0.05
    resolution_near_h: float = 24.0

    def as_dict(self) -> dict:
        return asdict(self)


# The variant with the second trigger, chosen on the tune split (decision 0017). Not the default.
SECOND_TRIGGER = MoveParams(jump_pp=10.0, jump_z_min=2.0, jump_hold=3)


@dataclass
class Trades:
    """Trades of one (market, window), sorted by (ts, block, log_index)."""

    ts: np.ndarray  # int64 unix seconds
    block: np.ndarray  # int64
    log_index: np.ndarray  # int64
    p: np.ndarray  # float64 YES price
    usd: np.ndarray  # float64
    tok: np.ndarray  # float64 token amount (VWAP weight)
    wa: np.ndarray  # uint64 hash of maker
    wb: np.ndarray  # uint64 hash of taker

    def __len__(self) -> int:
        return len(self.ts)

    def slice(self, lo: int, hi: int) -> Trades:
        return Trades(*(a[lo:hi] for a in self._arrays()))

    def _arrays(self):
        return (self.ts, self.block, self.log_index, self.p, self.usd, self.tok, self.wa, self.wb)

    def with_prices(self, p: np.ndarray) -> Trades:
        return Trades(self.ts, self.block, self.log_index, p, self.usd, self.tok, self.wa, self.wb)


# --- small helpers --------------------------------------------------------------------


def logit(p):
    """Logit with the price clipped to [0.01, 0.99]: finite at p = 0 and p = 1."""
    p = np.clip(p, CLIP_LO, CLIP_HI)
    return np.log(p / (1.0 - p))


def sigmoid(x):
    return 1.0 / (1.0 + np.exp(-x))


def median3(x: np.ndarray) -> np.ndarray:
    """Running median of 3 (edges repeat): ignores one stray value, keeps steps sharp."""
    if len(x) < 3:
        return x.copy()
    pad = np.concatenate([x[:1], x, x[-1:]])
    return np.median(np.stack([pad[:-2], pad[1:-1], pad[2:]]), axis=0)


@dataclass
class MinuteSeries:
    """The 1-minute YES-price series, stored sparsely (only minutes that had trades).

    Carrying the price forward over quiet minutes is done on lookup (see `lookback`): the last
    price is reused for at most `max_gap_min` minutes, so a stale quote never fakes a move.
    """

    mm: np.ndarray  # minute index (unix seconds // 60), strictly increasing
    p: np.ndarray  # VWAP of YES price in that minute
    L: np.ndarray  # logit of p (clipped)
    usd: np.ndarray
    n: np.ndarray  # trades in the minute
    first: np.ndarray  # index of the minute's first trade
    last: np.ndarray  # index of the minute's last trade
    cum_usd: np.ndarray  # cum_usd[k] = usd of minutes < k
    cum_n: np.ndarray


def minute_series(tr: Trades) -> MinuteSeries:
    minute = tr.ts // 60
    mm, first, counts = np.unique(minute, return_index=True, return_counts=True)
    w = np.maximum(tr.tok, 0.0)
    den = np.add.reduceat(w, first)
    num = np.add.reduceat(w * tr.p, first)
    plain = np.add.reduceat(tr.p, first) / counts
    p = np.where(den > 0, num / np.where(den > 0, den, 1.0), plain)
    usd = np.add.reduceat(tr.usd, first)
    return MinuteSeries(
        mm=mm, p=p, L=logit(p), usd=usd, n=counts, first=first, last=first + counts - 1,
        cum_usd=np.concatenate([[0.0], np.cumsum(usd)]),
        cum_n=np.concatenate([[0], np.cumsum(counts)]),
    )


def lookback(s: MinuteSeries, h: int, max_gap: int) -> tuple[np.ndarray, np.ndarray]:
    """For each minute t: index j of the last observed minute <= t - h, and whether it is
    fresh enough (at most `max_gap` minutes before t - h)."""
    target = s.mm - h
    j = np.searchsorted(s.mm, target, side="right") - 1
    ok = (j >= 0) & (target - s.mm[np.maximum(j, 0)] <= max_gap)
    return j, ok


def robust_sigma(
    s: MinuteSeries, dl: np.ndarray, ok: np.ndarray, need: np.ndarray, h: int, prm: MoveParams
) -> np.ndarray:
    """Robust scale of the h-minute logit change, per minute, NaN where it cannot be trusted.

    For a point at minute t the scale is 1.4826 x MAD of the changes seen in the trailing
    window (3 days by default) that ends at the last grid time (every `sigma_refresh_min`)
    at or before t - h. That keeps the point being tested, and the move it belongs to, out of
    its own yardstick. Only grid cells that contain a point worth testing are computed.
    """
    sig = np.full(len(s.mm), np.nan)
    idx = np.flatnonzero(need)
    if len(idx) == 0:
        return sig
    g = prm.sigma_refresh_min
    cell = (s.mm - h) // g
    samples = np.flatnonzero(ok)
    st, sv = s.mm[samples], dl[samples]
    cells, inv = np.unique(cell[idx], return_inverse=True)
    vals = np.full(len(cells), np.nan)
    for c, r in enumerate(cells * g):
        lo = np.searchsorted(st, r - prm.sigma_window_min, side="right")
        hi = np.searchsorted(st, r, side="right")
        if hi - lo < prm.sigma_min_samples:
            continue
        x = sv[lo:hi]
        mad = np.median(np.abs(x - np.median(x)))
        vals[c] = max(MAD_TO_SIGMA * mad, prm.sigma_floor)
    sig[idx] = vals[inv]
    return sig


@dataclass
class Candidates:
    """Points where the price changed unusually fast, over some horizon."""

    i: np.ndarray  # minute-series index of the end of the change
    h: np.ndarray  # horizon in minutes
    z: np.ndarray  # signed robust z
    sign: np.ndarray  # +1 / -1

    @staticmethod
    def empty() -> Candidates:
        e = np.array([], dtype=np.int64)
        return Candidates(e, e, np.array([], dtype=float), e)


def _conditions(
    s: MinuteSeries, h: int, prm: MoveParams
) -> tuple[np.ndarray, np.ndarray, np.ndarray, np.ndarray]:
    """For one horizon: (ok, logit change, need, jump) per minute. `need` and `jump` are every
    condition of the main and the second trigger except the z-score. Only data up to the minute
    itself is used."""
    j, ok = lookback(s, h, prm.max_gap_min)
    jj = np.maximum(j, 0)
    dl = s.L - s.L[jj]
    dp = s.p - s.p[jj]
    idx = np.arange(len(s.mm))
    vol = s.cum_usd[idx + 1] - s.cum_usd[jj + 1]
    ntr = s.cum_n[idx + 1] - s.cum_n[jj + 1]
    need = ok & (np.abs(dp) >= prm.min_pp / 100) & (vol >= prm.min_horizon_usd) \
        & (ntr >= prm.min_horizon_trades)
    jump = np.zeros(len(s.mm), dtype=bool)
    if prm.jump_pp > 0 and h <= prm.jump_max_h:
        jump = ok & (np.abs(dp) >= prm.jump_pp / 100) & (vol >= prm.jump_usd) \
            & (ntr >= prm.jump_trades)
        for k in range(1, prm.jump_hold):
            # the k-th observed minute before this one, inside the horizon, showed it already
            prev = np.maximum(idx - k, 0)
            jump &= (idx - k > j) & (np.sign(dp) * (s.p[prev] - s.p[jj]) >= prm.jump_pp / 100)
    return ok, dl, need, jump


def horizon_changes(
    s: MinuteSeries, h: int, prm: MoveParams
) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
    """For one horizon: (ok, logit change, need) per minute. `need` is every condition of a
    candidate (of either trigger) except the z-score, so it is a cheap necessary test (the live
    engine screens with it before it pays for the 3-day volatility scale)."""
    ok, dl, need, jump = _conditions(s, h, prm)
    return ok, dl, need | jump


def find_candidates(s: MinuteSeries, prm: MoveParams) -> Candidates:
    """Step 2: |z| >= z_min, |change| >= min_pp, and enough USD/trades inside the horizon.

    With `jump_pp` > 0 a second trigger adds points where the change is at least that large
    within `jump_max_h` minutes, with |z| >= jump_z_min. Where the market has too little history
    for a scale, `jump_sigma_unknown` stands in for it (second trigger only)."""
    parts = []
    for h in prm.horizons_min:
        ok, dl, need, jump = _conditions(s, h, prm)
        sig = robust_sigma(s, dl, ok, need | jump, h, prm)
        known = ~np.isnan(sig)  # the main trigger never uses the stand-in scale
        if prm.jump_sigma_unknown > 0:
            sig = np.where(jump & ~known, prm.jump_sigma_unknown, sig)
        with np.errstate(invalid="ignore"):
            z = dl / sig
            hit = (need & known & (np.abs(z) >= prm.z_min)) \
                | (jump & (np.abs(z) >= prm.jump_z_min))
        hi = np.flatnonzero(hit)
        parts.append(Candidates(hi, np.full(len(hi), h), z[hi], np.sign(z[hi]).astype(np.int64)))
    if not parts:
        return Candidates.empty()
    return Candidates(*(np.concatenate([getattr(p, f) for p in parts])
                        for f in ("i", "h", "z", "sign")))


def merge_intervals(start: np.ndarray, end: np.ndarray, sign: np.ndarray, gap: int) -> np.ndarray:
    """Step 3: group intervals that overlap or lie within `gap` of each other, per direction.

    A candidate at minute t with horizon h covers [t - h, t]. Sorting by start and keeping a
    running maximum of the ends chains them: a new group starts only when an interval begins
    after everything before it has ended (plus the gap). Returns a group id per interval.
    """
    group = np.zeros(len(start), dtype=np.int64)
    next_id = 0
    for sgn in (1, -1):
        idx = np.flatnonzero(sign == sgn)
        if len(idx) == 0:
            continue
        o = idx[np.argsort(start[idx], kind="stable")]
        s, e = start[o], end[o]
        run = np.maximum.accumulate(e)
        brk = np.ones(len(o), dtype=bool)
        brk[1:] = s[1:] > run[:-1] + gap
        group[o] = np.cumsum(brk) - 1 + next_id
        next_id += int(brk.sum())
    return group


# --- describing one move --------------------------------------------------------------


def price_at(tr: Trades, t: int) -> float:
    """YES price at time t: VWAP of the 5 minutes up to t, or the last trade before it.

    After the last trade in the window we use the last trade ("last trade available")."""
    tc = min(t, int(tr.ts[-1]))
    hi = int(np.searchsorted(tr.ts, tc, side="right"))
    lo = int(np.searchsorted(tr.ts, tc - 300, side="right"))
    if hi > lo:
        w = np.maximum(tr.tok[lo:hi], 0.0)
        if w.sum() > 0:
            return float(np.sum(w * tr.p[lo:hi]) / w.sum())
        return float(tr.p[lo:hi].mean())
    return float(tr.p[hi - 1])


def settle_index(tr: Trades, prm: MoveParams) -> int | None:
    """Index of the first trade of the final *sustained* crossing beyond 95c (or 5c), or None.

    Every trade from this index to the last trade of the window is beyond the threshold, and
    the trade before it is not: the index is one past the LAST trade that was inside. So a price
    that reaches 96c, falls back to 90c and closes at 97c settles at the 97c trade, not the 96c
    one. After that point the price is the outcome, not discovery."""
    last = float(tr.p[-1])
    if last >= prm.resolution_hi:
        inside = np.flatnonzero(tr.p < prm.resolution_hi)
    elif last <= prm.resolution_lo:
        inside = np.flatnonzero(tr.p > prm.resolution_lo)
    else:
        return None
    return int(inside[-1]) + 1 if len(inside) else 0


def refine_start(
    tr: Trades, lt: np.ndarray, anchor_ts: int, end_idx: int, sign: int, prm: MoveParams
) -> tuple[int, float, str]:
    """Step 4: the trade index where the move starts, the pre-move logit level, and how it
    was found: "band", "anchor_level" or "fallback" (first trade after the anchor).

    Pre-move band: median +- max(k x 1.4826 x MAD, band_floor) of the trade logits in the hour
    before `anchor_ts` (the first firing window's start, moved back by start_pad_min). The
    start is the first trade after the last trade that was still inside the band (or beyond it
    the wrong way), looking at 3-trade running medians so one stray tiny trade cannot end or
    restart a move. The band is capped at half the move so the end of the move is always
    outside it. If the hour before the anchor does not describe the pre-move level (for
    example the move is the reversal of a spike that happened inside that hour), the same
    test is repeated around the price at the anchor itself ("anchor_level").
    """
    i_a = int(np.searchsorted(tr.ts, anchor_ts, side="left"))
    lo = int(np.searchsorted(tr.ts, anchor_ts - prm.band_lookback_min * 60, side="left"))
    if i_a - lo < prm.band_min_trades:  # quiet hour: use the last 20 trades instead
        lo = max(0, i_a - 20)
    if i_a >= end_idx:
        return min(i_a, end_idx), float(lt[min(i_a, end_idx)]), "fallback"
    seg = median3(lt[i_a:end_idx + 1])

    def first_out(med: float, half: float) -> int | None:
        half = min(half, 0.5 * sign * (float(seg[-1]) - med))
        if half <= 0:
            return None
        out = sign * (seg - med) > half
        if not out[-1]:
            return None
        inside = np.flatnonzero(~out)
        return i_a + (0 if len(inside) == 0 else int(inside[-1]) + 1)

    if i_a - lo >= prm.band_min_trades:
        ref = lt[lo:i_a]
        med = float(np.median(ref))
        mad = float(np.median(np.abs(ref - med)))
        k = first_out(med, max(prm.band_k * MAD_TO_SIGMA * mad, prm.band_floor))
        if k is not None:
            return k, med, "band"
    med = float(np.median(seg[:5]))
    k = first_out(med, prm.band_floor)
    if k is not None:
        return k, med, "anchor_level"
    return i_a, med, "fallback"


def classify(
    tr: Trades, end_idx: int, sign: int, p_end: float, retained: float,
    end_date_ts: int | None, prm: MoveParams,
) -> str:
    """Step 5: `resolution`, `reverted` or `information` (in that order of precedence)."""
    end_ts = int(tr.ts[end_idx])
    near = prm.resolution_near_h * 3600
    near_end = (int(tr.ts[-1]) - end_ts <= near) or (
        end_date_ts is not None and abs(end_ts - end_date_ts) <= near
    )
    beyond = p_end >= prm.resolution_hi if sign > 0 else p_end <= prm.resolution_lo
    if near_end and beyond:
        hi = int(np.searchsorted(tr.ts, end_ts + near, side="right"))
        after = tr.p[end_idx + 1:hi]
        thr = prm.resolution_hi if sign > 0 else prm.resolution_lo
        # "Stays": the typical (median) later trade is still beyond the threshold. Near a
        # resolution prices wobble around 2-6c, so requiring every trade to stay out is too strict.
        stays = len(after) == 0 or (
            float(np.median(after)) >= thr if sign > 0 else float(np.median(after)) <= thr
        )
        if stays:
            return "resolution"
    if retained < prm.revert_below:
        return "reverted"
    return "information"


def _peak_minute(s: MinuteSeries, S: int, Ec: int, sign: int, prm: MoveParams) -> int:
    """Index of the minute where the move ends: the first minute (3-minute-median smoothed)
    within `end_tolerance` of the peak change. On a plateau the exact maximum is just noise, so
    taking the first time the price got (nearly) there says when the move was done."""
    lo = int(np.searchsorted(s.mm, S, side="left"))
    hi = int(np.searchsorted(s.mm, Ec, side="right"))
    seg = sign * median3(s.L[lo:hi])
    top = seg.max()
    reach = top - prm.end_tolerance * (top - seg[0])
    return lo + int(np.flatnonzero(seg >= reach)[0])


def detect(
    tr: Trades, prm: MoveParams = MoveParams(), end_date_ts: int | None = None
) -> list[dict]:
    """Find and describe the moves in one market's trades. Returns one dict per move."""
    if len(tr) < 20:
        return []
    s = minute_series(tr)
    cand = find_candidates(s, prm)
    if len(cand.i) == 0:
        return []
    c_start = s.mm[cand.i] - cand.h
    c_end = s.mm[cand.i]
    group = merge_intervals(c_start, c_end, cand.sign, prm.merge_gap_min)
    lt = logit(tr.p)
    settle = settle_index(tr, prm)
    moves = []
    for g in np.unique(group):
        sel = np.flatnonzero(group == g)
        sign = int(cand.sign[sel[0]])
        S, Ec = int(c_start[sel].min()), int(c_end[sel].max())
        # The move began inside the window of the candidate that fired first, so that window
        # (not the earliest start of a long-horizon window fired later) anchors the band.
        first = sel[np.lexsort((cand.h[sel], c_end[sel]))[0]]
        top = sel[np.argmax(np.abs(cand.z[sel]))]
        peak = _peak_minute(s, S, Ec, sign, prm)
        end_idx = int(s.last[peak])
        end_ts = int(tr.ts[end_idx])
        p_end = float(s.p[peak])

        start_idx, level, method = refine_start(
            tr, lt, int(c_start[first]) * 60 - prm.start_pad_min * 60, end_idx, sign, prm
        )
        p_before = float(sigmoid(level))
        delta_pp = (p_end - p_before) * 100
        if sign * delta_pp < prm.min_pp:  # the refined "before" level no longer supports a move
            continue
        sl = slice(start_idx, end_idx + 1)
        # Dust filter: the new level must have been traded, not just printed once. USD traded
        # from the start to the end of the move, or 30 minutes after the start if longer.
        hi30 = int(np.searchsorted(tr.ts, int(tr.ts[start_idx]) + 1800, side="right"))
        if tr.usd[start_idx:max(hi30, end_idx + 1)].sum() < prm.min_move_usd:
            continue
        n_wallets = int(len(np.unique(np.concatenate([tr.wa[sl], tr.wb[sl]]))))
        # Follow-up prices stop where the market settles (price pinned at 98c/2c to the end):
        # a game that ends 3 hours after a swing would otherwise look like a "revert".
        cap = end_ts + 6 * 3600
        settled_cut = False
        if settle is not None and end_idx < settle <= len(tr) - 1 and tr.ts[settle - 1] < cap:
            cap, settled_cut = int(tr.ts[settle - 1]), True
        # "observed": the full 6 hours of follow-up exist, or the market settled before that.
        observed = settled_cut or int(tr.ts[-1]) >= end_ts + 6 * 3600
        p_1h = price_at(tr, min(end_ts + 3600, max(cap, end_ts)))
        p_6h = price_at(tr, max(cap, end_ts))
        retained = (p_6h - p_before) / (p_end - p_before)
        moves.append({
            "direction": "up" if sign > 0 else "down",
            "start_idx": start_idx,
            "start_ts": int(tr.ts[start_idx]),
            "start_block": int(tr.block[start_idx]),
            "start_log_index": int(tr.log_index[start_idx]),
            "end_idx": end_idx,
            "end_ts": end_ts,
            "cand_start_ts": int(c_start[first]) * 60,  # minute-level estimate (no trades used)
            # the span covered by the group's candidates; later data can only widen it
            "group_start_ts": S * 60,
            "group_end_ts": (Ec + 1) * 60,
            "start_method": method,
            "p_before": p_before,
            "p_end": p_end,
            "delta_pp": delta_pp,
            "delta_logit": float(logit(p_end) - level),
            "z": float(abs(cand.z[top])),
            "horizon_min": int(cand.h[top]),
            "usd_volume": float(tr.usd[sl].sum()),
            "n_trades": end_idx - start_idx + 1,
            "n_wallets": n_wallets,
            "p_1h": p_1h,
            "p_6h": p_6h,
            "p_6h_observed": observed,
            "retained": float(retained),
            "kind": classify(tr, end_idx, sign, p_end, float(retained), end_date_ts, prm),
        })
    # Two merged groups can refine to the same start trade: that is one move, keep the bigger.
    best: dict[tuple, dict] = {}
    for m in moves:
        key = (m["direction"], m["start_idx"])
        if key not in best or abs(m["delta_pp"]) > abs(best[key]["delta_pp"]):
            best[key] = m
    return sorted(best.values(), key=lambda m: m["start_ts"])


# --- the baseline detector ------------------------------------------------------------

BASELINE_HORIZONS = (2, 5, 10, 15, 20, 30)
BASELINE_PP = 10.0


def detect_baseline(tr: Trades, prm: MoveParams = MoveParams()) -> list[dict]:
    """Baseline for the evaluation: |change in YES price| >= 10 points within 30 minutes.

    Same minute series and same merge step; no logit, no volatility scaling, no volume
    floor, no start refinement (its start is the start of the first firing window)."""
    if len(tr) < 20:
        return []
    s = minute_series(tr)
    ii, hh, sg = [], [], []
    for h in BASELINE_HORIZONS:
        j, ok = lookback(s, h, prm.max_gap_min)
        dp = s.p - s.p[np.maximum(j, 0)]
        hit = np.flatnonzero(ok & (np.abs(dp) >= BASELINE_PP / 100))
        ii.append(hit)
        hh.append(np.full(len(hit), h))
        sg.append(np.sign(dp[hit]).astype(np.int64))
    i, h, sign = np.concatenate(ii), np.concatenate(hh), np.concatenate(sg)
    if len(i) == 0:
        return []
    start, end = s.mm[i] - h, s.mm[i]
    group = merge_intervals(start, end, sign, prm.merge_gap_min)
    out = []
    for g in np.unique(group):
        sel = np.flatnonzero(group == g)
        sgn = int(sign[sel[0]])
        S, Ec = int(start[sel].min()), int(end[sel].max())
        lo = int(np.searchsorted(s.mm, S, side="left"))
        hi = int(np.searchsorted(s.mm, Ec, side="right"))
        peak = lo + int(np.argmax(sgn * s.p[lo:hi]))
        out.append({
            "direction": "up" if sgn > 0 else "down",
            "start_ts": S * 60,
            "end_ts": int(tr.ts[s.last[peak]]),
            "start_idx": int(np.searchsorted(tr.ts, S * 60, side="left")),
        })
    return out
