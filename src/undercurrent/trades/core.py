"""The trade anomaly model, part 1: orders, leakage-free features, the weak label and the reasons.

What: pure numpy functions on the orders of ONE market (sorted by time). They compute, for every
taker order, features that describe how unusual it is, the weak label "an information move in
the same direction started within the next 6 hours", and a short plain-language list of reasons.
No database in here, so tests can feed synthetic orders with known answers.

Why this design (the long version is docs/methods/trade-anomaly.md):
* Unit = taker order, not fill. One order sweeping five price levels is five rows in the data;
  scoring rows would flag every sweep five times. Orders are grouped by (market, block, taker,
  direction on the YES scale) in `run.py`.
* No lookahead, by construction. Every feature of order i is a function of orders 0..i-1 and of
  order i itself. The rolling windows are built from *prior* indices only (the window of order i
  ends at i-1), cumulative sums are read at index i (exclusive), and `searchsorted` is only used on
  the time array to find where a trailing window starts. The test-suite changes a later order and
  checks that no earlier feature moves.
* Market-relative size. A $5,000 order is routine in a presidential market and extraordinary in a
  thin one, so size is compared with the market's own trailing orders (the last 500 within 7 days).
* Prices in logit units, like the move detector, so a 2-point change near 97% is not "small".
"""

from __future__ import annotations

from dataclasses import dataclass

import numpy as np
from numpy.lib.stride_tricks import sliding_window_view

CLIP_LO, CLIP_HI = 0.01, 0.99
LOG_SHIFT = 20  # okey = block_number << 20 | log_index (log_index < 2**20; (block, log) is unique)
HORIZON_S = 6 * 3600  # the label looks this far ahead
V2_FROM_TS = 1_795_651_200  # 26 Nov 2026: later than all orders model v2 was made with

# Trailing windows (all strictly in the past of the order)
WINDOW_ORDERS = 500  # the market's last N orders ...
WINDOW_SECONDS = 7 * 86400  # ... that are also at most this old
MIN_HISTORY = 20  # fewer prior orders in the market: size baselines are undefined (NaN)
VOL_SECONDS = 3600  # trailing volatility / price change
VOLUME_SECONDS = 86400  # trailing volume

# Wallet features are blank right after a data window opens: a wallet that traded the day before
# the window started looks brand new. This burn-in removes that artefact (docs, "Limitations").
WALLET_BURN_IN_S = 3 * 86400

# Features. Model A (unsupervised) uses FEATURES_A; model B adds `is_buy`.
FEATURES_A = [
    "log_usd", "size_rel", "size_pct", "share_24h",          # size
    "log_fills", "slip_logit",                               # execution
    "log_age", "log_prior_orders", "log_prior_markets",      # wallet so far
    "log_prior_usd", "wallet_mkt_share", "is_fresh",
    "log_mins_prev", "vol_1h", "abs_chg_1h", "align_1h",     # market state
    "side_price_logit",                                      # odds level
]
# Model B adds the order's side (opening vs closing) and two market-activity features. They were
# added after looking at VALIDATION average precision only (docs/decisions/0007).
FEATURES_B = [*FEATURES_A, "is_buy", "log_orders_1h", "log_vol_24h"]
# Ablation: market-state features only, no property of the order itself or of its wallet.
FEATURES_MARKET_ONLY = ["log_mins_prev", "vol_1h", "abs_chg_1h", "align_1h", "log_orders_1h",
                        "log_vol_24h", "side_price_logit"]


def yes_direction(taker_direction: str, nonusdc_side: str) -> int:
    """+1 when the taker order pushes the YES price up (buys YES or sells NO), else -1."""
    return 1 if (taker_direction == "BUY") == (nonusdc_side == "token1") else -1


# The same rule in SQL (used by the warehouse queries); a test checks both agree.
SQL_YES_DIR = "CASE WHEN (taker_direction = 'BUY') = (nonusdc_side = 'token1') THEN 1 ELSE -1 END"


def logit(p: np.ndarray) -> np.ndarray:
    p = np.clip(np.asarray(p, dtype=np.float64), CLIP_LO, CLIP_HI)
    return np.log(p / (1.0 - p))


@dataclass
class Orders:
    """Orders of one market, sorted by okey (= chain order). All arrays have the same length."""

    ts: np.ndarray  # int64 unix seconds of the first fill
    okey: np.ndarray  # int64 block << 20 | first log_index
    usd: np.ndarray  # total USD of the order
    vwap: np.ndarray  # token-weighted YES price over its fills
    last_price: np.ndarray  # YES price of its last fill (the market price after the order)
    n_fills: np.ndarray  # fills (price levels / maker orders swept)
    direction: np.ndarray  # +1 / -1 on the YES scale
    is_buy: np.ndarray  # bool, the taker bought (rather than sold) the token it traded

    def __len__(self) -> int:
        return len(self.ts)


def _trailing_size_stats(
    ts: np.ndarray, usd: np.ndarray, n_window: int = WINDOW_ORDERS,
    seconds: int = WINDOW_SECONDS, block: int = 8192, first: int = 0,
) -> dict[str, np.ndarray]:
    """For each order: median, p99 and percentile rank of its USD among the *prior* orders of the
    market (the last `n_window`, at most `seconds` old).

    Window of order i = orders i-n_window .. i-1. `sliding_window_view` over the array padded in
    front with NaN gives exactly that, so order i itself and everything after it never enter.
    Blocks of rows keep the (rows x window) matrix small. Only orders from index `first` on are
    computed (the others stay NaN); the live engine needs the newest ones only.
    """
    n = len(usd)
    med = np.full(n, np.nan)
    p99 = np.full(n, np.nan)
    pct = np.full(n, np.nan)
    cnt = np.zeros(n, dtype=np.int32)
    if n == 0:
        return {"median": med, "p99": p99, "pct": pct, "count": cnt}
    pad_usd = np.concatenate([np.full(n_window, np.nan, np.float32), usd.astype(np.float32)])
    pad_ts = np.concatenate([np.full(n_window, np.iinfo(np.int64).min // 2, np.int64), ts])
    win_usd = sliding_window_view(pad_usd, n_window)  # row i: orders i-n_window .. i-1
    win_ts = sliding_window_view(pad_ts, n_window)
    for a in range(first, n, block):
        b = min(a + block, n)
        ok = win_ts[a:b] >= (ts[a:b, None] - seconds)
        vals = np.where(ok, win_usd[a:b], np.float32(np.nan))
        c = ok.sum(axis=1)
        v = usd[a:b, None].astype(np.float32)
        lt = (vals < v).sum(axis=1)
        eq = (vals == v).sum(axis=1)
        srt = np.sort(vals, axis=1)  # NaN sorts to the end, so the first c entries are valid
        rows = np.arange(b - a)
        good = c >= 1
        for q, out in ((0.5, med), (0.99, p99)):
            pos = np.maximum(c - 1, 0) * q
            lo = np.floor(pos).astype(np.int64)
            hi = np.minimum(lo + 1, np.maximum(c - 1, 0))
            frac = pos - lo
            res = srt[rows, lo] * (1 - frac) + srt[rows, hi] * frac
            out[a:b] = np.where(good, res, np.nan)
        pct[a:b] = np.where(good, (lt + 0.5 * eq) / np.maximum(c, 1), np.nan)
        cnt[a:b] = c
    return {"median": med, "p99": p99, "pct": pct, "count": cnt}


def market_features(o: Orders, first: int = 0) -> dict[str, np.ndarray]:
    """Size, execution, market-state and odds features of every order of one market.

    Returns float64 arrays keyed by name (the model features plus a few raw helper columns used
    for the baselines and the reasons). Every value of order i depends on orders <= i only.
    With `first` > 0 the size-rank features of earlier orders are left NaN (they are the costly
    part); everything from `first` on is the same as in a full run.
    """
    n = len(o)
    idx = np.arange(n)
    # Block timestamps are not perfectly monotone in chain order in the data (up to ~3 minutes
    # backwards in a few dozen orders). Time windows use the running maximum, which is sorted (so
    # `searchsorted` is valid) and depends on earlier orders only.
    ts = np.maximum.accumulate(o.ts.astype(np.int64)) if n else o.ts.astype(np.int64)
    usd = o.usd.astype(np.float64)
    out: dict[str, np.ndarray] = {}

    # --- size ---------------------------------------------------------------------------------
    st = _trailing_size_stats(ts, usd, first=first)
    warm = idx >= MIN_HISTORY
    ok = warm & (st["count"] >= MIN_HISTORY) & (st["median"] > 0)
    out["log_usd"] = np.log1p(usd)
    out["size_rel"] = np.where(ok, np.log(np.maximum(usd, 1e-9) / np.where(ok, st["median"], 1)),
                               np.nan)
    out["size_pct"] = np.where(ok, st["pct"], np.nan)
    out["size_ratio_p99"] = np.where(ok & (st["p99"] > 0), usd / np.where(ok, st["p99"], 1), np.nan)
    out["window_count"] = st["count"].astype(np.float64)
    cum = np.concatenate([[0.0], np.cumsum(usd)])  # cum[i] = USD of orders 0..i-1
    lo24 = np.minimum(np.searchsorted(ts, ts - VOLUME_SECONDS, side="left"), idx)
    prior_vol = cum[idx] - cum[lo24]
    out["share_24h"] = np.where(warm, usd / (prior_vol + usd + 1e-9), np.nan)

    # --- execution ----------------------------------------------------------------------------
    out["log_fills"] = np.log1p(o.n_fills.astype(np.float64))
    prev_last = np.concatenate([[np.nan], o.last_price[:-1]]) if n else np.zeros(0)
    vw = np.clip(o.vwap.astype(np.float64), CLIP_LO, CLIP_HI)
    out["slip_logit"] = np.abs(logit(vw) - logit(np.where(np.isnan(prev_last), 0.5, prev_last)))
    out["slip_logit"][0:1] = np.nan
    out["slip_pp"] = np.abs(vw - prev_last) * 100.0

    # --- market state -------------------------------------------------------------------------
    prev_ts = np.concatenate([[ts[0]], ts[:-1]]) if n else ts
    mins = (ts - prev_ts) / 60.0
    mins[0:1] = np.nan
    out["mins_prev"] = mins
    out["log_mins_prev"] = np.log1p(mins)
    lp = logit(o.last_price.astype(np.float64))
    d = np.diff(lp, prepend=lp[:1]) if n else lp
    cd2 = np.concatenate([[0.0], np.cumsum(d * d)])  # cd2[i] = sum of d_j^2 for j < i
    lo1 = np.searchsorted(ts, ts - VOL_SECONDS, side="left")  # first order within the last hour
    start = np.minimum(lo1 + 1, idx)  # price changes j = lo1+1 .. i-1 lie inside the hour
    out["vol_1h"] = np.sqrt(np.maximum(cd2[idx] - cd2[start], 0.0))
    ref = lo1 - 1  # last order older than one hour: the price "one hour ago"
    last_before = np.concatenate([[np.nan], lp[:-1]]) if n else lp
    chg = np.where((ref >= 0) & (idx >= 1), last_before - lp[np.maximum(ref, 0)], np.nan)
    out["chg_1h"] = chg
    out["abs_chg_1h"] = np.abs(chg)
    out["align_1h"] = o.direction * chg  # > 0: goes with the last hour's move, < 0: against it

    # --- odds level ---------------------------------------------------------------------------
    side_price = np.where(o.direction > 0, vw, 1.0 - vw)  # price of the side the order pushes
    out["side_price"] = side_price
    out["side_price_logit"] = logit(side_price)
    out["log_orders_1h"] = np.log1p((idx - lo1).astype(np.float64))  # prior orders in the last hour
    out["log_vol_24h"] = np.log1p(prior_vol)
    out["is_buy"] = o.is_buy.astype(np.float64)
    return out


# --- weak label -------------------------------------------------------------------------------

def label_orders(
    ts: np.ndarray, okey: np.ndarray, direction: np.ndarray,
    mv_start_key: np.ndarray, mv_start_ts: np.ndarray, mv_end_ts: np.ndarray,
    mv_up: np.ndarray, mv_information: np.ndarray, censor_after: int | None = None,
) -> np.ndarray:
    """Weak label per order: 1, 0, or -1 (undefined, excluded from training and evaluation).

    1  an `information` move in the same direction as the order *starts* strictly after the order
       and at most 6 h later: start key > order key and start_ts <= order ts + 6 h.
    -1 the order lies inside the [start, end] of ANY detected move of the market (information,
       reverted or resolution, either direction): it is part of the move's own flow, not
       "before" it, and counting it as a negative would teach the model that move flow is normal.
       Also -1: orders in the last 6 h of the data (`censor_after`), whose future we cannot see.
    0  everything else.
    A move's `start` is the start trade's (block, log_index); `end_ts` is a timestamp.
    """
    n = len(ts)
    label = np.zeros(n, dtype=np.int8)
    if n == 0:
        return label
    for sign, sel_dir in ((1, mv_up), (-1, ~mv_up)):
        sel = mv_information & sel_dir
        if not sel.any():
            continue
        keys, sts = mv_start_key[sel], mv_start_ts[sel]
        srt = np.argsort(keys, kind="stable")
        keys, sts = keys[srt], sts[srt]
        mine = direction == sign
        j = np.searchsorted(keys, okey[mine], side="right")  # first start strictly after the order
        jj = np.minimum(j, len(keys) - 1)
        hit = (j < len(keys)) & (sts[jj] <= ts[mine] + HORIZON_S)
        lab = label[mine]
        lab[hit] = 1
        label[mine] = lab
    if len(mv_start_key):
        srt = np.argsort(mv_start_key, kind="stable")
        keys = mv_start_key[srt]
        pm = np.maximum.accumulate(mv_end_ts[srt])  # prefix max of end times
        j = np.searchsorted(keys, okey, side="right")  # moves that started at or before the order
        in_move = (j > 0) & (pm[np.maximum(j - 1, 0)] >= ts)
        label[in_move] = -1
    if censor_after is not None:
        label[ts > censor_after] = -1
    return label


# --- reasons ----------------------------------------------------------------------------------

MAX_REASONS = 4
MIN_REASON_USD = 50.0  # size, price and timing reasons need at least this much money


def build_reasons(f: dict[str, np.ndarray]) -> tuple[np.ndarray, list[str]]:
    """Plain-language reasons from the feature values of each order.

    `f` holds arrays: size_pct, size_ratio (usd / market median), share_24h, n_fills, slip_pp,
    prior_orders, age_s, is_fresh, wallet_mkt_share, side_price, direction, is_buy, mins_prev,
    align_1h, window_count, usd, wallet_known (bool). Returns (offsets, values): the reasons of
    order i are values[offsets[i]:offsets[i+1]], at most MAX_REASONS, most informative first.
    Thresholds are percentile-style cut-offs, chosen so that a reason is rare: about one order in
    ten has any reason at all.
    """
    n = len(f["direction"])
    nan = lambda k: np.nan_to_num(f[k], nan=-1.0)  # noqa: E731  (NaN means "not defined")
    reasons: list[tuple[np.ndarray, list[str]]] = []

    def add(mask, fn):
        idx = np.flatnonzero(mask)
        reasons.append((idx, [fn(i) for i in idx]))

    pct, ratio, share = nan("size_pct"), nan("size_ratio"), nan("share_24h")
    wc = f["window_count"]
    meaningful = f["usd"] >= MIN_REASON_USD  # relative-size reasons only for real money
    add(meaningful & (pct >= 0.995), lambda i: (
        (f"larger than every one of this market's last {int(wc[i])} orders" if pct[i] >= 0.999
         else f"larger than {pct[i] * 100:.1f}% of this market's last {int(wc[i])} orders")
        + (f" ({ratio[i]:.0f}x the typical order)" if ratio[i] >= 5 else "")))
    add(meaningful & (pct < 0.995) & (ratio >= 20),
        lambda i: f"{ratio[i]:.0f}x the typical order size in this market")
    add(meaningful & (share >= 0.2), lambda i: (
        f"{share[i] * 100:.0f}% of the market's last 24 h of volume in one order"))
    known = f["wallet_known"].astype(bool)
    first = known & (f["prior_orders"] == 0)
    add(first, lambda i: "wallet's first order in our data")
    add(known & ~first & (f["is_fresh"] > 0), lambda i: (
        f"new wallet: {int(f['prior_orders'][i])} earlier orders, first seen "
        f"{f['age_s'][i] / 3600:.1f} h ago"))
    add(known & (f["prior_orders"] >= 3) & (f["wallet_mkt_share"] >= 0.9),
        lambda i: f"{f['wallet_mkt_share'][i] * 100:.0f}% of the wallet's earlier volume was "
                  f"in this market")
    add(f["n_fills"] >= 8, lambda i: f"swept {int(f['n_fills'][i])} price levels")
    add(meaningful & (f["slip_pp"] >= 8),
        lambda i: f"filled {f['slip_pp'][i]:.0f} points away from the last price")
    cheap = meaningful & f["is_buy"].astype(bool) & (f["side_price"] <= 0.05)
    add(cheap, lambda i: (
        f"bought {'YES' if f['direction'][i] > 0 else 'NO'} at {f['side_price'][i] * 100:.0f}¢ "
        f"(longshot)"))
    mp = f["mins_prev"]
    add(meaningful & (np.nan_to_num(mp, nan=0.0) >= 360),
        lambda i: f"first trade in {mp[i] / 60:.0f} h in a quiet market")
    al = f["align_1h"]
    add(meaningful & (np.nan_to_num(al, nan=0.0) <= -1.0),
        lambda i: "traded against the last hour's price move")

    counts = np.zeros(n, dtype=np.int64)
    per_row: dict[int, list[str]] = {}
    for idx, texts in reasons:
        for i, t in zip(idx, texts, strict=True):
            if counts[i] < MAX_REASONS:
                per_row.setdefault(int(i), []).append(t)
                counts[i] += 1
    offsets = np.zeros(n + 1, dtype=np.int64)
    offsets[1:] = np.cumsum(counts)
    values = [t for i in sorted(per_row) for t in per_row[i]]  # row order = offsets order
    return offsets, values
