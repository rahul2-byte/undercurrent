"""Order markouts and hold-to-resolution returns: the pure maths (numpy, no I/O).

What: for every taker order, how far the YES price moved *in the order's own direction* in the
minutes and hours afterwards ("markout"), and what the position would have returned if it had
been held to resolution.

Why markouts: the trade anomaly model showed that "is this order followed by a price move" is
mostly a property of the market (hot markets move), not of the trader. A buyer and a seller at the
same moment get opposite markouts, so the market-wide effect cancels and only direction skill is
left. This is the standard way market-microstructure papers measure informed trading.

Definitions (written down because they are easy to get subtly wrong):
  * L(p) = logit(clip(p, 0.01, 0.99)). Logit makes a move from 5% to 10% count more than one from
    50% to 55%, which matches how much information it carries; the clip bounds resolved markets.
  * markout_h = direction * (L(p_{t+h}) - L(p_fill)); direction is +1 for "pushes YES up" (buy YES
    or sell NO), -1 otherwise. p_fill is the order's VWAP on the YES scale.
  * p_{t+h} is the last trade's yes_price at or before t+h, among trades strictly AFTER the order's
    own block (the order's own fills are all in its block, so they are excluded). With no such
    trade the markout is missing (NaN), not zero: we do not know the price at t+h.
  * If t+h reaches the end of the data window the horizon is unobserved: markout is NaN and the
    `cut` bit for that horizon is set, so "no trade" and "data ended" stay distinguishable.
  * Resolution return per $ staked: long YES at p pays (1-p)/p if YES wins and -1 if it loses; a
    -1 order is long NO at 1-p and pays p/(1-p) if NO wins, -1 otherwise. p is clipped to
    [0.01, 0.99] so a $1 stake never returns more than 99x.

Block timestamps are not strictly monotone in chain order (decision 0007, point 2), so "last trade
at or before t+h" uses the running maximum of timestamps, which is sorted and depends on the past
only.
"""

from __future__ import annotations

import numpy as np

CLIP_LO, CLIP_HI = 0.01, 0.99
HORIZONS_S: dict[str, int] = {"5m": 300, "1h": 3600, "6h": 6 * 3600, "24h": 24 * 3600}
HORIZON_NAMES = tuple(HORIZONS_S)  # bit i of `cut` belongs to HORIZON_NAMES[i]
_KEY_SHIFT = 32  # composite sort key = market_index << 32 | value (timestamps/blocks < 2**32)


def logit(p: np.ndarray) -> np.ndarray:
    p = np.clip(np.asarray(p, dtype=np.float64), CLIP_LO, CLIP_HI)
    return np.log(p / (1.0 - p))


def future_markouts(
    o_k: np.ndarray, o_ts: np.ndarray, o_block: np.ndarray, o_dir: np.ndarray,
    o_price: np.ndarray, o_end: np.ndarray,
    t_k: np.ndarray, t_ts: np.ndarray, t_block: np.ndarray, t_price: np.ndarray,
    horizons: dict[str, int] | None = None,
) -> tuple[dict[str, np.ndarray], np.ndarray]:
    """Markouts of a batch of orders against the trades of the same markets.

    `o_k` / `t_k` are the market index of each order / trade. Trades must be sorted by
    (k, block, log_index); `o_end` is the end of the data window of each order (unix seconds).
    Returns ({horizon: float64 array with NaN for unknown}, uint8 `cut` bitmask).
    """
    horizons = horizons or HORIZONS_S
    o_k = o_k.astype(np.int64)
    t_k = t_k.astype(np.int64)
    ts_key = np.maximum.accumulate((t_k << _KEY_SHIFT) | t_ts.astype(np.int64))
    blk_key = (t_k << _KEY_SHIFT) | t_block.astype(np.int64)
    first_after = np.searchsorted(blk_key, (o_k << _KEY_SHIFT) | o_block.astype(np.int64),
                                  side="right")
    lp0 = logit(o_price)
    lp_t = logit(t_price) if len(t_price) else np.zeros(0)
    out: dict[str, np.ndarray] = {}
    cut = np.zeros(len(o_k), dtype=np.uint8)
    for i, (name, h) in enumerate(horizons.items()):
        target = o_ts.astype(np.int64) + h
        j = np.searchsorted(ts_key, (o_k << _KEY_SHIFT) | target, side="right") - 1
        crossed = target >= o_end
        ok = (j >= first_after) & ~crossed
        m = np.full(len(o_k), np.nan)
        if len(t_price):
            m[ok] = o_dir[ok] * (lp_t[j[ok]] - lp0[ok])
        out[name] = m
        cut |= (crossed.astype(np.uint8) << i)
    return out, cut


def resolution_return(direction: np.ndarray, price: np.ndarray, yes_won: np.ndarray) -> np.ndarray:
    """Return per $ staked if held to resolution. `yes_won` is 1.0 / 0.0 / NaN (unknown)."""
    p = np.clip(np.asarray(price, dtype=np.float64), CLIP_LO, CLIP_HI)
    d = np.asarray(direction)
    yes = np.asarray(yes_won, dtype=np.float64)
    long_yes = np.where(yes == 1.0, (1.0 - p) / p, -1.0)
    long_no = np.where(yes == 0.0, p / (1.0 - p), -1.0)
    ret = np.where(d > 0, long_yes, long_no)
    return np.where(np.isnan(yes), np.nan, ret)
