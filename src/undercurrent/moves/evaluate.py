"""Evaluate the move detector against a baseline, with two honest proxies for ground truth.

There are no labels saying "this price move was real", so the evaluation builds two proxies
and always puts the baseline (|change| >= 10 points within 30 minutes, no logit, no volatility
scaling) next to the detector:

1. Synthetic jump injection. Take real trade series, pick a quiet stretch, shift every price
   after a random trade by a known amount (in logit units, ramped in over 0-15 minutes) and
   check whether the detector finds it, how fast, and how close its start is to the truth.
   Real trade times and sizes are kept, so liquidity and noise are realistic. Alarm rates
   ("false positives per market-day") come from two control arms: untouched real slices (an
   upper bound, because real news also fires) and a no-jump null (constant level plus
   heavy-tailed noise with the real series' own volatility pattern; anything found there is
   false by construction).
2. Resolution-direction check. For markets that closed with a known winner, how often does an
   `information` move point toward the eventual winner, compared with a null where move
   directions are shuffled. A sanity check only: prices drift toward the winner anyway.

Tuning never uses the evaluation sample: markets are split by a hash of their id, parameters
are chosen on the `tune` split with another random seed, and numbers are reported on `eval`.
"""

from __future__ import annotations

import json
import multiprocessing as mp
import os
import time
import zlib
from concurrent.futures import ProcessPoolExecutor, as_completed
from datetime import UTC, datetime, timedelta, timezone
from pathlib import Path

import duckdb
import numpy as np

from undercurrent import config
from undercurrent.moves import run
from undercurrent.moves.core import (
    MoveParams,
    Trades,
    detect,
    detect_baseline,
    logit,
    price_at,
    sigmoid,
)

SIZE_EDGES = (0.2, 0.4, 0.7, 1.2, 2.0, 3.5)  # injected jump size buckets, logit units
PP_EDGES = (5, 10, 20, 40, 100)  # realised size in percentage points (for the baseline)
PRE_S = int(3.5 * 86400)  # history given to the detector before the injection
POST_S = 12 * 3600
CTRL_POST_S = 2 * 86400
MIN_HISTORY_S = 2 * 86400
MIN_PAIR_TRADES = 2000
MIN_PAIR_SPAN_S = 4 * 86400
MIN_SITE_USD = 500.0  # an injection site must carry at least this much USD in the next hour
MIN_NEXT30_USD = 50.0  # ... and the next 30 minutes >= the detector's min_move_usd
MATCH_BEFORE_S = 1800
MATCH_AFTER_S = 3600
IST = timezone(timedelta(hours=5, minutes=30))


def split_of(market_id: str) -> str:
    """Deterministic 20/80 split by market id: `tune` (parameters) and `eval` (reported)."""
    return "tune" if zlib.crc32(market_id.encode()) % 5 == 0 else "eval"


def eligible_pairs(pairs: list[dict], split: str) -> list[dict]:
    return [r for r in pairs if split_of(r["market_id"]) == split
            and r["n"] >= MIN_PAIR_TRADES and r["last_ts"] - r["first_ts"] >= MIN_PAIR_SPAN_S]


# --- series manipulation ----------------------------------------------------------------


def inject_jump(tr: Trades, i: int, delta: float, tau: float) -> Trades:
    """Shift logit prices after trade i by `delta`, ramping in linearly over `tau` seconds.

    tau = 0 is a step at trade i itself. Trade times, sizes and wallets are untouched."""
    lt = logit(tr.p)
    dt = (tr.ts - tr.ts[i]).astype(float)
    ramp = np.ones(len(tr)) if tau <= 0 else np.clip(dt / tau, 0.0, 1.0)
    ramp[:i] = 0.0
    return tr.with_prices(np.clip(sigmoid(lt + delta * ramp), 0.001, 0.999))


def null_series(tr: Trades, rng: np.random.Generator) -> Trades:
    """A no-jump copy: constant level + Student-t(3) noise at the real series' local scale.

    Local scale = robust dispersion (1.4826 x MAD) of the real trade logits in blocks of 100
    trades, so volatility bursts and quiet spells are the real ones, but the level never moves.
    Any move found in this series is a false alarm by construction."""
    lt = logit(tr.p)
    n = len(lt)
    block = 100
    scale = np.empty(n)
    for a in range(0, n, block):
        x = lt[a:a + block]
        scale[a:a + block] = 1.4826 * np.median(np.abs(x - np.median(x)))
    noise = rng.standard_t(3, n) / np.sqrt(3.0)  # unit variance
    return tr.with_prices(np.clip(sigmoid(lt[0] + scale * noise), 0.001, 0.999))


def _bucket(x: float, edges) -> int | None:
    for k in range(len(edges) - 1):
        if edges[k] <= x < edges[k + 1]:
            return k
    return None


def _match(moves: list[dict], direction: str, t0: int, tau: float) -> dict | None:
    cand = [m for m in moves if m["direction"] == direction
            and t0 - MATCH_BEFORE_S <= m["start_ts"] <= t0 + tau + MATCH_AFTER_S]
    return min(cand, key=lambda m: abs(m["start_ts"] - t0)) if cand else None


# --- per-pair trials --------------------------------------------------------------------


def _draw_site(tr: Trades, rng, real_starts: np.ndarray, need_quiet: bool, need_active: bool):
    """A random trade index to inject at (or start a control slice from); None if unlucky."""
    lo_t = tr.ts[0] + MIN_HISTORY_S
    hi_t = tr.ts[-1] - (3 * 3600 if need_active else 86400)
    if hi_t <= lo_t:
        return None
    for _ in range(40):
        t = rng.uniform(lo_t, hi_t)  # uniform in time, so busy hours are not over-sampled
        i = int(np.searchsorted(tr.ts, t))
        if i < 10 or i >= len(tr) - 1:
            continue
        if need_active:
            before = i - int(np.searchsorted(tr.ts, tr.ts[i] - 3600))
            after = int(np.searchsorted(tr.ts, tr.ts[i] + 3600, side="right")) - i
            usd_after = float(tr.usd[i:i + after].sum())
            if before < 10 or after < 10 or usd_after < MIN_SITE_USD \
                    or tr.usd[i:int(np.searchsorted(tr.ts, tr.ts[i] + 1800, side="right"))].sum() \
                    < MIN_NEXT30_USD:
                continue
            p_site = float(np.median(tr.p[i - 4:i + 1]))
            if not 0.1 <= p_site <= 0.9:
                continue
        if need_quiet and len(real_starts):
            near = (real_starts >= tr.ts[i] - 6 * 3600) & (real_starts <= tr.ts[i] + POST_S)
            if near.any():
                continue
        return i
    return None


def _slice(tr: Trades, i: int, post_s: int) -> tuple[Trades, int]:
    lo = int(np.searchsorted(tr.ts, tr.ts[i] - PRE_S))
    hi = int(np.searchsorted(tr.ts, tr.ts[i] + post_s, side="right"))
    return tr.slice(lo, hi), i - lo


def eval_pair(tr: Trades, pair: dict, configs: dict[str, MoveParams], real_starts: np.ndarray,
              n_inject: int, n_control: int, seed: int) -> dict:
    """All trials on one (market, window): injections, real controls and nulls."""
    rng = np.random.default_rng([seed, zlib.crc32(pair["market_id"].encode()),
                                 0 if pair["win"] == "election_2024" else 1])
    inj, ctrl = [], []
    first_bucket = int(rng.integers(len(SIZE_EDGES) - 1))
    for k in range(n_inject):
        i = _draw_site(tr, rng, real_starts, need_quiet=True, need_active=True)
        if i is None:
            continue
        b = (first_bucket + k) % (len(SIZE_EDGES) - 1)
        delta = float(rng.uniform(SIZE_EDGES[b], SIZE_EDGES[b + 1]))
        l_site = float(logit(np.median(tr.p[i - 4:i + 1])))
        sign = 1 if rng.random() < 0.5 else -1
        if abs(l_site + sign * delta) > 4.0:  # would saturate at the 1c/99c clip
            sign = -sign
        tau = float(rng.uniform(0, 900)) if rng.random() < 0.8 else 0.0
        sl, i_loc = _slice(tr, i, POST_S)
        tr_inj = inject_jump(sl, i_loc, sign * delta, tau)
        p_after = float(sigmoid(l_site + sign * delta))
        row = {
            "market_id": pair["market_id"], "bucket": b, "delta": delta, "sign": sign, "tau": tau,
            "delta_pp": abs(p_after - float(sigmoid(l_site))) * 100,
            "trades_next_hr": int(np.searchsorted(tr.ts, tr.ts[i] + 3600, side="right")) - i,
        }
        direction = "up" if sign > 0 else "down"
        t0 = int(tr.ts[i])
        for name, prm in configs.items():
            m = _match(detect(tr_inj, prm, pair["end_ts"]), direction, t0, tau)
            row[f"ours:{name}"] = None if m is None else {
                "err_s": m["start_ts"] - t0, "err_tr": m["start_idx"] - i_loc,
                "err_norefine_s": m["cand_start_ts"] - t0,
            }
        b_m = _match(detect_baseline(tr_inj, next(iter(configs.values()))), direction, t0, tau)
        row["baseline"] = None if b_m is None else {
            "err_s": b_m["start_ts"] - t0, "err_tr": b_m["start_idx"] - i_loc}
        inj.append(row)
    for _ in range(n_control):
        i = _draw_site(tr, rng, real_starts, need_quiet=False, need_active=False)
        if i is None:
            continue
        t0 = int(tr.ts[i])
        days = (min(t0 + CTRL_POST_S, int(tr.ts[-1])) - t0) / 86400
        sl, i_loc = _slice(tr, i, CTRL_POST_S)
        null_sl = null_series(sl, rng)
        for arm, series in (("real", sl), ("null", null_sl)):
            row = {"arm": arm, "days": days, "market_id": pair["market_id"]}
            for name, prm in configs.items():
                mv = [m for m in detect(series, prm, pair["end_ts"]) if m["start_ts"] > t0]
                row[f"ours:{name}"] = {k: sum(1 for m in mv if m["kind"] == k)
                                       for k in ("information", "reverted", "resolution")}
            bm = [m for m in detect_baseline(series, next(iter(configs.values())))
                  if m["start_ts"] > t0]
            row["baseline"] = len(bm)
            ctrl.append(row)
    return {"inject": inj, "control": ctrl}


def eval_chunk(args: tuple) -> dict:
    chunk, cfg_dicts, real_starts, n_inject, n_control, seed, spill = args
    configs = {n: MoveParams(**{**d, "horizons_min": tuple(d["horizons_min"])})
               for n, d in cfg_dicts.items()}
    con = run.open_reader(spill=Path(spill) / f"e{os.getpid()}")
    try:
        trades = run.load_trades(con, chunk)
    finally:
        con.close()
    out = {"inject": [], "control": []}
    for k, pair in enumerate(chunk):
        tr = trades.get(k)
        if tr is None:
            continue
        rs = real_starts.get((pair["market_id"], pair["win"]), np.array([], dtype=np.int64))
        r = eval_pair(tr, pair, configs, rs, n_inject, n_control, seed)
        out["inject"] += r["inject"]
        out["control"] += r["control"]
    return out


def collect(pairs, configs, real_starts, n_inject, n_control, seed, workers, log=print,
            spill_root: Path | None = None, chunk_trades: int = 1_500_000) -> dict:
    """Run eval_chunk over all chunks in worker processes and concatenate the trial rows.

    `spill_root` puts DuckDB's temporary files somewhere else than the data folder."""
    spill = (spill_root or config.derived_dir()) / "duckdb_tmp_eval"
    spill.mkdir(parents=True, exist_ok=True)
    chunks = run.make_chunks(pairs, chunk_trades)
    cfg_dicts = {n: p.as_dict() for n, p in configs.items()}
    out = {"inject": [], "control": []}
    t0 = time.time()
    try:
        with ProcessPoolExecutor(max_workers=min(workers, run.MAX_WORKERS),
                                 mp_context=mp.get_context("spawn")) as pool:
            futs = []
            for c in chunks:
                rs = {(r["market_id"], r["win"]): real_starts.get((r["market_id"], r["win"]),
                      np.array([], dtype=np.int64)) for r in c}
                futs.append(pool.submit(eval_chunk, (c, cfg_dicts, rs, n_inject, n_control,
                                                     seed, str(spill))))
            for d, f in enumerate(as_completed(futs), 1):
                r = f.result()
                out["inject"] += r["inject"]
                out["control"] += r["control"]
                log(f"  eval chunk {d}/{len(chunks)}: {len(out['inject'])} injections, "
                    f"{len(out['control'])} control slices, {time.time() - t0:.0f} s")
    finally:
        import shutil
        shutil.rmtree(spill, ignore_errors=True)
    return out


def _null_chunk(args: tuple) -> list[dict]:
    """Worker: moves found in a whole no-jump copy of each (market, window)."""
    chunk, cfg_dicts, seed, spill = args
    configs = {n: MoveParams(**{**d, "horizons_min": tuple(d["horizons_min"])})
               for n, d in cfg_dicts.items()}
    con = run.open_reader(spill=Path(spill) / f"n{os.getpid()}")
    try:
        trades = run.load_trades(con, chunk)
    finally:
        con.close()
    out = []
    for k, pair in enumerate(chunk):
        tr = trades.get(k)
        if tr is None:
            continue
        rng = np.random.default_rng([seed, zlib.crc32(pair["market_id"].encode()),
                                     zlib.crc32(pair["win"].encode())])
        null = null_series(tr, rng)
        row = {"market_id": pair["market_id"], "days": (pair["last_ts"] - pair["first_ts"]) / 86400,
               "baseline": len(detect_baseline(null, next(iter(configs.values()))))}
        for name, prm in configs.items():
            mv = detect(null, prm, pair["end_ts"])
            row[name] = [len(mv), sum(m["kind"] == "information" for m in mv)]
        out.append(row)
    return out


def whole_market_nulls(pairs: list[dict], configs: dict[str, MoveParams], seed: int, workers: int,
                       spill_root: Path | None = None,
                       chunk_trades: int = 1_500_000) -> list[dict]:
    """False alarms over EVERY market, one row per (market, window).

    The control slices only come from long, busy markets (injection needs that). The detector also
    runs on short and thin ones, where a setting about missing history matters most."""
    spill = (spill_root or config.derived_dir()) / "duckdb_tmp_null"
    spill.mkdir(parents=True, exist_ok=True)
    cfg_dicts = {n: p.as_dict() for n, p in configs.items()}
    try:
        with ProcessPoolExecutor(max_workers=min(workers, run.MAX_WORKERS),
                                 mp_context=mp.get_context("spawn")) as pool:
            parts = list(pool.map(_null_chunk, [(c, cfg_dicts, seed, str(spill))
                                                for c in run.make_chunks(pairs, chunk_trades)]))
    finally:
        import shutil
        shutil.rmtree(spill, ignore_errors=True)
    return [r for part in parts for r in part]


# --- summaries --------------------------------------------------------------------------


def wilson(k: int, n: int) -> tuple[float, float]:
    if n == 0:
        return (float("nan"), float("nan"))
    z = 1.96
    p = k / n
    d = 1 + z * z / n
    c = (p + z * z / (2 * n)) / d
    h = z * np.sqrt(p * (1 - p) / n + z * z / (4 * n * n)) / d
    return (float(c - h), float(c + h))


def _recall(rows: list[dict], key: str) -> dict:
    n = len(rows)
    k = sum(1 for r in rows if r[key] is not None)
    lo, hi = wilson(k, n)
    return {"n": n, "found": k, "recall": k / n if n else None, "ci95": [lo, hi]}


def _err_stats(rows: list[dict], key: str, field: str) -> dict:
    v = np.array([r[key][field] for r in rows if r[key] is not None], dtype=float)
    if len(v) == 0:
        return {"n": 0}
    a = np.abs(v)
    return {"n": int(len(v)), "median_abs": float(np.median(a)),
            "p90_abs": float(np.percentile(a, 90)), "median_signed": float(np.median(v)),
            "share_exact": float(np.mean(a == 0))}


def summarise_injection(rows: list[dict], name: str) -> dict:
    ours = f"ours:{name}"
    steps = [r for r in rows if r["tau"] == 0]
    by_size = {}
    for b in range(len(SIZE_EDGES) - 1):
        sub = [r for r in rows if r["bucket"] == b]
        by_size[f"{SIZE_EDGES[b]}-{SIZE_EDGES[b + 1]}"] = {
            "ours": _recall(sub, ours), "baseline": _recall(sub, "baseline")}
    by_pp = {}
    for b in range(len(PP_EDGES) - 1):
        sub = [r for r in rows if _bucket(r["delta_pp"], PP_EDGES) == b]
        by_pp[f"{PP_EDGES[b]}-{PP_EDGES[b + 1]}pp"] = {
            "ours": _recall(sub, ours), "baseline": _recall(sub, "baseline")}
    by_liq = {}
    if rows:
        cuts = np.percentile([r["trades_next_hr"] for r in rows], [33.3, 66.7])
        tiers = {"low": lambda x: x < cuts[0], "mid": lambda x: cuts[0] <= x < cuts[1],
                 "high": lambda x: x >= cuts[1]}
        for t, f in tiers.items():
            sub = [r for r in rows if f(r["trades_next_hr"])]
            by_liq[t] = {"trades_next_hour_range": [min((r["trades_next_hr"] for r in sub),
                                                        default=0),
                                                    max((r["trades_next_hr"] for r in sub),
                                                        default=0)],
                         "ours": _recall(sub, ours), "baseline": _recall(sub, "baseline")}
    return {
        "n_injections": len(rows),
        "n_markets_with_injections": len({r["market_id"] for r in rows}),
        "recall_overall": {"ours": _recall(rows, ours), "baseline": _recall(rows, "baseline")},
        "recall_by_logit_size": by_size,
        "recall_by_realised_pp": by_pp,
        "recall_by_liquidity": by_liq,
        "start_error_seconds": {
            "ours": _err_stats(rows, ours, "err_s"),
            "ours_without_start_refinement": _err_stats(rows, ours, "err_norefine_s"),
            "baseline": _err_stats(rows, "baseline", "err_s")},
        "start_error_trades": {
            "ours": _err_stats(rows, ours, "err_tr"),
            "baseline": _err_stats(rows, "baseline", "err_tr")},
        # Instant steps (no ramp) are the clean test of "which trade started it": with a
        # ramp, the true start is when the ramp begins but the price only leaves its band later.
        "start_error_instant_steps": {
            "n_injections": len(steps),
            "recall_ours": _recall(steps, ours)["recall"],
            "seconds_ours": _err_stats(steps, ours, "err_s"),
            "trades_ours": _err_stats(steps, ours, "err_tr"),
            "seconds_baseline": _err_stats(steps, "baseline", "err_s"),
            "trades_baseline": _err_stats(steps, "baseline", "err_tr")},
    }


def summarise_control(rows: list[dict], name: str) -> dict:
    out = {}
    for arm in ("real", "null"):
        sub = [r for r in rows if r["arm"] == arm]
        days = sum(r["days"] for r in sub)
        kinds = {k: sum(r[f"ours:{name}"][k] for r in sub)
                 for k in ("information", "reverted", "resolution")}
        total = sum(kinds.values())
        base = sum(r["baseline"] for r in sub)
        out[arm] = {
            "slices": len(sub), "market_days": round(days, 1),
            "ours_moves": total, "ours_by_kind": kinds,
            "ours_per_market_day": total / days if days else None,
            "baseline_moves": base, "baseline_per_market_day": base / days if days else None,
        }
    return out


def paired_difference(market: np.ndarray, a: np.ndarray, b_or_mask_a: np.ndarray,
                      mask_b: np.ndarray | None = None, rng=None, n_boot: int = 4000) -> dict:
    """A difference of two shares with a 95% range from resampling whole markets.

    Two forms. (market, a, b): two yes/no outcomes of the same trials (paired: share of a minus
    share of b). (market, outcome, mask_a, mask_b): the same outcome on two groups of rows."""
    if rng is None:
        rng = np.random.default_rng(0)
    one = np.ones(len(market))
    if mask_b is None:
        na, da, nb, db = a, one, b_or_mask_a, one
    else:
        na, da, nb, db = a * b_or_mask_a, b_or_mask_a, a * mask_b, mask_b
    _, inv = np.unique(market, return_inverse=True)
    na, da, nb, db = (np.bincount(inv, weights=np.asarray(x, float)) for x in (na, da, nb, db))
    m = len(na)
    diffs = []
    for _ in range(n_boot):
        k = rng.integers(0, m, m)
        diffs.append(na[k].sum() / max(da[k].sum(), 1) - nb[k].sum() / max(db[k].sum(), 1))
    return {"diff": float(na.sum() / max(da.sum(), 1) - nb.sum() / max(db.sum(), 1)),
            "ci95_by_market": _ci(np.array(diffs)), "n": int(len(market)), "n_markets": int(m)}


# --- resolution-direction check ----------------------------------------------------------


def _placebo_chunk(args: tuple) -> list[dict]:
    """Worker: random-time placebo windows for the `information` moves of some pairs."""
    chunk, moves_by_key, k_windows, seed, spill = args
    con = run.open_reader(spill=Path(spill) / f"p{os.getpid()}")
    try:
        trades = run.load_trades(con, chunk)
    finally:
        con.close()
    out = []
    for k, pair in enumerate(chunk):
        tr = trades.get(k)
        mv = moves_by_key[(pair["market_id"], pair["win"])]
        if tr is None or len(tr) < 20:
            continue
        rng = np.random.default_rng([seed, zlib.crc32(pair["market_id"].encode()),
                                     0 if pair["win"] == "election_2024" else 1])
        # placebo windows must not touch ANY detected move (30 min margin)
        busy = np.array([(m["start"] - 1800, m["end"] + 1800) for m in mv])
        for m in mv:
            if m["kind"] != "information":
                continue
            d = max(60, m["end"] - m["start"])
            lo, hi = int(tr.ts[0]), int(tr.ts[-1]) - d
            tow = n = 0
            if hi > lo:
                for _ in range(k_windows):
                    for _try in range(10):
                        t = int(rng.uniform(lo, hi))
                        if not ((busy[:, 0] < t + d) & (busy[:, 1] > t)).any():
                            dp = price_at(tr, t + d) - price_at(tr, t)
                            if abs(dp) >= 0.05:
                                n += 1
                                tow += int((dp > 0) == m["yes"])
                            break
            out.append({"market_id": pair["market_id"], "plac_toward": tow, "plac_n": n,
                        "start": m["start"]})
    return out


def _boot_share(num: np.ndarray, den: np.ndarray, rng, n_boot: int = 2000):
    """Pooled share sum(num)/sum(den) with a bootstrap over markets (rows), not moves."""
    m = len(num)
    idx = rng.integers(0, m, (n_boot, m))
    d = den[idx].sum(1)
    return num[idx].sum(1) / np.where(d > 0, d, np.nan)


def _ci(x: np.ndarray) -> list[float]:
    return [float(np.nanpercentile(x, 2.5)), float(np.nanpercentile(x, 97.5))]


def direction_stats(market: np.ndarray, toward: np.ndarray, rng, n_boot: int = 2000,
                    n_null: int = 2000, plac_toward: np.ndarray | None = None,
                    plac_n: np.ndarray | None = None) -> dict:
    """Share of moves toward the winner, with market-level resampling and market-level nulls.

    * observed: pooled share; CI from resampling whole markets (moves in one market are not
      independent).
    * market-flip null: among markets with >= 2 moves, flip ALL directions of a market together
      with probability 1/2 (equivalent to giving the market a random winner). A within-market
      shuffle of directions would leave the share unchanged by construction (it only moves
      labels between moves of the same market), so it cannot be a null.
    * placebo (if given): pooled share of toward-winner changes among random same-length
      windows of the same markets, away from detected moves; excess = observed - placebo with a
      paired market bootstrap.
    """
    uniq, inv = np.unique(market, return_inverse=True)
    n_m = len(uniq)
    n = np.bincount(inv).astype(float)
    t = np.bincount(inv, weights=toward.astype(float))
    out = {"n_moves": int(len(market)), "n_markets": int(n_m), "observed": float(t.sum() / n.sum())}
    boot = _boot_share(t, n, rng, n_boot)
    out["ci95_by_market"] = _ci(boot)
    multi = n >= 2
    nm, tm = n[multi], t[multi]
    if multi.sum() > 0:
        flip = rng.random((n_null, len(nm))) < 0.5
        null = np.where(flip, nm - tm, tm).sum(1) / nm.sum()
        obs_multi = float(tm.sum() / nm.sum())
        out["market_flip_null"] = {
            "n_markets_2plus": int(multi.sum()), "n_moves": int(nm.sum()),
            "observed": obs_multi, "observed_ci95_by_market": _ci(_boot_share(tm, nm, rng, n_boot)),
            "null_mean": float(null.mean()), "null_95": _ci(null),
            "p_value": float((np.sum(null >= obs_multi) + 1) / (n_null + 1))}
    if plac_toward is not None:
        pt = np.bincount(inv, weights=plac_toward.astype(float))
        pn = np.bincount(inv, weights=plac_n.astype(float))
        have = pn > 0
        idx = rng.integers(0, n_m, (n_boot, n_m))
        pd_, od_ = pn[idx].sum(1), n[idx].sum(1)
        pshare = pt[idx].sum(1) / np.where(pd_ > 0, pd_, np.nan)
        oshare = t[idx].sum(1) / od_
        ex = oshare - pshare
        out["placebo"] = {
            "n_windows": int(pn.sum()), "n_markets_with_windows": int(have.sum()),
            "share": float(pt.sum() / pn.sum()) if pn.sum() else None,
            "ci95_by_market": _ci(pshare),
            "excess_over_placebo": float(t.sum() / n.sum() - pt.sum() / pn.sum())
            if pn.sum() else None,
            "excess_ci95_by_market": _ci(ex),
            "significant_at_5pct": bool(np.nanpercentile(ex, 2.5) > 0)}
    return out


def resolution_check(con: duckdb.DuckDBPyConnection, moves_path: Path, baseline_path: Path,
                     prm: MoveParams, seed: int = 7, k_windows: int = 50, workers: int = 3,
                     log=print, subset: set[tuple[str, str, int]] | None = None,
                     spill_root: Path | None = None, chunk_trades: int = 1_500_000) -> dict:
    """Do moves point toward the eventual winner more than chance, and than drift alone?

    YES wins when the winner is `answer1` (the token1 / YES side). Results are reported
    against (a) a market-level flip null and (b) a random-time placebo (see direction_stats);
    the baseline detector is shown with the same observed share and market-flip null.
    With `subset` (market_id, window, start_ts of some moves), the `information` moves in it are
    also reported apart from the others."""
    rng = np.random.default_rng(seed)

    def fetch(path: Path, kind: str) -> dict:
        rows = con.execute(f"""
            SELECT mv.market_id, mv."window", mv.direction = 'up', m.winner = m.answer1, {kind},
                   mv.start_ts, mv.end_ts, s.last_ts
            FROM read_parquet('{path}') mv
            JOIN markets m ON m.id = mv.market_id AND m.closed = 1 AND m.winner IS NOT NULL
                 AND m.answer1 <> m.answer2
            JOIN market_stats s ON s.market_id = mv.market_id
            ORDER BY mv.market_id, mv.start_ts
        """).fetchall()
        return {"market": np.array([r[0] for r in rows]), "win": [r[1] for r in rows],
                "up": np.array([r[2] for r in rows], dtype=bool),
                "yes": np.array([r[3] for r in rows], dtype=bool),
                "kind": np.array([r[4] for r in rows]),
                "start": np.array([r[5] for r in rows]), "end": np.array([r[6] for r in rows]),
                "gap": np.array([r[7] - r[6] for r in rows], dtype=float)}

    ours, base = fetch(moves_path, "mv.kind"), fetch(baseline_path, "'-'")
    ours["toward"], base["toward"] = ours["up"] == ours["yes"], base["up"] == base["yes"]

    # placebo windows for every `information` move (workers read trades from the warehouse)
    by_key: dict = {}
    for i in range(len(ours["market"])):
        by_key.setdefault((ours["market"][i], ours["win"][i]), []).append(
            {"start": int(ours["start"][i]), "end": int(ours["end"][i]),
             "kind": str(ours["kind"][i]), "yes": bool(ours["yes"][i])})
    pairs = [r for r in run.universe(con, prm) if (r["market_id"], r["win"]) in by_key
             and any(m["kind"] == "information" for m in by_key[(r["market_id"], r["win"])])]
    spill = (spill_root or config.derived_dir()) / "duckdb_tmp_placebo"
    spill.mkdir(parents=True, exist_ok=True)
    recs = []
    try:
        with ProcessPoolExecutor(max_workers=min(workers, run.MAX_WORKERS),
                                 mp_context=mp.get_context("spawn")) as pool:
            futs = [pool.submit(_placebo_chunk, (c, {(r["market_id"], r["win"]): by_key[
                (r["market_id"], r["win"])] for r in c}, k_windows, seed, str(spill)))
                for c in run.make_chunks(pairs, chunk_trades)]
            for f in as_completed(futs):
                recs += f.result()
    finally:
        import shutil
        shutil.rmtree(spill, ignore_errors=True)
    log(f"  placebo: {len(recs)} information moves, {sum(r['plac_n'] for r in recs)} windows")
    # align placebo records to the information moves (market, start)
    plac = {(r["market_id"], r["start"]): r for r in recs}
    info = ours["kind"] == "information"
    keys = [(m, int(s)) for m, s in zip(ours["market"][info], ours["start"][info], strict=True)]
    pt = np.array([plac[k]["plac_toward"] if k in plac else 0 for k in keys])
    pn = np.array([plac[k]["plac_n"] if k in plac else 0 for k in keys])

    def sub(d, mask, **kw):
        return direction_stats(d["market"][mask], d["toward"][mask], rng, **kw)

    day = 86400
    far = ours["gap"][info] > day
    out = {
        "ours_information": sub(ours, info, plac_toward=pt, plac_n=pn),
        "ours_information_24h_before_end": sub(
            ours, info & (ours["gap"] > day), plac_toward=pt[far], plac_n=pn[far]),
        "ours_all_kinds": sub(ours, np.ones(len(info), dtype=bool)),
        "baseline_all": sub(base, np.ones(len(base["up"]), dtype=bool)),
        "baseline_24h_before_end": sub(base, base["gap"] > day),
        "placebo_design": {
            "windows_per_move": k_windows,
            "rule": "same length as the move (min 60 s), uniform in time in the same market and "
                    "window, at least 30 min from any detected move; counted only if the price "
                    "change is >= 5 pp; share = changes toward the winner",
            "bootstrap": "markets resampled with replacement, 2000 draws"},
    }
    if subset is not None:
        mine = np.array([(m, w, int(s)) in subset for m, w, s in zip(
            ours["market"], ours["win"], ours["start"], strict=True)], dtype=bool)[info]
        if mine.any() and (~mine).any():
            for label, part in (("subset", mine), ("rest", ~mine)):
                out[f"ours_information_{label}"] = direction_stats(
                    ours["market"][info][part], ours["toward"][info][part], rng,
                    plac_toward=pt[part], plac_n=pn[part])
            out["subset_minus_rest"] = paired_difference(
                ours["market"][info], ours["toward"][info], mine, ~mine, rng)
    return out


# --- top level --------------------------------------------------------------------------


def real_move_starts(moves_path: Path) -> dict:
    con = duckdb.connect()
    rows = con.execute(f"""SELECT market_id, "window", list(start_ts ORDER BY start_ts)
                           FROM read_parquet('{moves_path}') GROUP BY ALL""").fetchall()
    con.close()
    return {(m, w): np.array(s, dtype=np.int64) for m, w, s in rows}


def evaluate(prm: MoveParams | None = None, seed: int = 20260101, n_pairs: int = 2500,
             n_inject: int = 10, n_control: int = 3, workers: int = 3, log=print) -> dict:
    """Full evaluation on the `eval` split; writes derived/eval/moves_eval.json."""
    prm = prm or MoveParams()
    t_start = time.time()
    moves_path = config.moves_path()
    if not moves_path.exists():
        raise FileNotFoundError(f"{moves_path} not found; run `undercurrent detect-moves` first")
    con = run.open_reader()
    pairs = run.universe(con, prm)
    rng = np.random.default_rng(seed)
    elig = eligible_pairs(pairs, "eval")
    if len(elig) > n_pairs:
        elig = [elig[k] for k in sorted(rng.choice(len(elig), n_pairs, replace=False))]
    log(f"eval: {len(elig)} eligible (market, window) pairs sampled of "
        f"{len(eligible_pairs(pairs, 'eval'))}; universe {len(pairs)}")
    real = real_move_starts(moves_path)
    with run.PeakMemory() as mem:
        res = collect(elig, {"final": prm}, real, n_inject, n_control, seed, workers, log)
    rdir = resolution_check(con, moves_path, config.baseline_moves_path(), prm, seed,
                            workers=workers, log=log)
    con.close()
    now = datetime.now(UTC)
    result = {
        "generated_at": now.isoformat(timespec="seconds"),
        "generated_at_ist": now.astimezone(IST).isoformat(timespec="seconds"),
        "seed": seed, "split": "eval (80% of markets by crc32(market_id) % 5 != 0)",
        "params": prm.as_dict(),
        "eval_design": {
            "pairs_sampled": len(elig), "min_pair_trades": MIN_PAIR_TRADES,
            "min_pair_span_days": MIN_PAIR_SPAN_S / 86400,
            "size_buckets_logit": list(SIZE_EDGES), "pp_buckets": list(PP_EDGES),
            "ramp_seconds": "uniform 0-900 (20% instant steps)",
            "history_days": PRE_S / 86400, "follow_hours": POST_S / 3600,
            "match_window_s": [-MATCH_BEFORE_S, MATCH_AFTER_S],
            "baseline": "|change in YES price| >= 10 points within 30 minutes",
        },
        "injection": summarise_injection(res["inject"], "final"),
        "alarm_rates": summarise_control(res["control"], "final"),
        "resolution_direction": rdir,
        "runtime_seconds": round(time.time() - t_start),
        "peak_rss_mb": round(mem.peak_mb),
    }
    path = config.moves_eval_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(result, indent=2))
    return result


def tune(grid: dict[str, MoveParams], seed: int = 777, n_pairs: int = 500, n_inject: int = 3,
         n_control: int = 2, workers: int = 3, log=print,
         spill_root: Path | None = None) -> dict:
    """Compare parameter sets on the `tune` split (different markets and seed from `evaluate`).

    All sets see the same sites, so the comparison is paired."""
    moves_path = config.moves_path()
    con = run.open_reader()
    base_prm = next(iter(grid.values()))
    pairs = run.universe(con, base_prm)
    con.close()
    rng = np.random.default_rng(seed)
    elig = eligible_pairs(pairs, "tune")
    if len(elig) > n_pairs:
        elig = [elig[k] for k in sorted(rng.choice(len(elig), n_pairs, replace=False))]
    res = collect(elig, grid, real_move_starts(moves_path), n_inject, n_control, seed, workers, log,
                  spill_root)
    out = {"seed": seed, "pairs": len(elig), "n_injections": len(res["inject"]), "configs": {}}
    for name in grid:
        inj = summarise_injection(res["inject"], name)
        ctl = summarise_control(res["control"], name)
        out["configs"][name] = {
            "params": grid[name].as_dict(),
            "recall_by_size": {k: v["ours"]["recall"] for k, v in
                               inj["recall_by_logit_size"].items()},
            "recall_overall": inj["recall_overall"]["ours"]["recall"],
            "recall_by_realised_pp": {k: v["ours"]["recall"] for k, v in
                                      inj["recall_by_realised_pp"].items()},
            "baseline_recall_overall": inj["recall_overall"]["baseline"]["recall"],
            "start_error_s": inj["start_error_seconds"]["ours"],
            "null_per_market_day": ctl["null"]["ours_per_market_day"],
            "null_moves": ctl["null"]["ours_moves"],
            "null_by_kind": ctl["null"]["ours_by_kind"],
            "real_by_kind": ctl["real"]["ours_by_kind"],
            "market_days": ctl["real"]["market_days"],
            "real_per_market_day": ctl["real"]["ours_per_market_day"],
            "baseline_null_per_market_day": ctl["null"]["baseline_per_market_day"],
            "baseline_real_per_market_day": ctl["real"]["baseline_per_market_day"],
        }
    return out
