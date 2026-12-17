"""The central test: does a wallet's edge in p1 persist in p2?

What: take wallets active in both periods, rank them by p1 information only, and measure the mean
6 h markout the top of the ranking earns in p2, against the rest and against simpler rankings.

Why this is the right test: p1 results are "in sample" for any wallet-level number. A wallet that
looks skilled in p1 by luck has no reason to keep winning in p2, while a wallet with real skill
should. Because p2 starts a full day after p1 ends (no markout overlaps), nothing from p2 can leak
into the p1 ranking. Nothing here is tuned on p2: thresholds were fixed beforehand (see
docs/decisions/0008-trader-scores.md).

Rankings compared (all use p1 data only):
  shrunk  : empirical-Bayes shrunk 6 h markout (our edge score)
  raw     : plain USD-weighted mean 6 h markout, no shrinkage
  t       : cluster-robust t-statistic of the 6 h markout
  volume  : total USD traded
  hit     : share of orders with a positive 6 h markout
  roi     : hold-to-resolution return (only markets that had resolved before p1 ended)
Confidence intervals are bootstrap percentiles from resampling wallets (the top-decile cut is
recomputed inside every resample, so rank uncertainty is included).
"""

from __future__ import annotations

import numpy as np
from scipy import stats as sps

RANKINGS = ("shrunk", "raw", "t", "volume", "hit", "roi", "random")


def _topk_mask(score: np.ndarray, k: int) -> np.ndarray:
    """True for the k highest scores (ties broken by position, which is already random)."""
    mask = np.zeros(len(score), dtype=bool)
    mask[np.argsort(-score, kind="stable")[:k]] = True
    return mask


def _metrics(score: np.ndarray, y: np.ndarray, top_frac: float = 0.1, top_n: int = 100) -> dict:
    n = len(score)
    k = max(1, int(round(n * top_frac)))
    top = _topk_mask(score, k)
    t100 = _topk_mask(score, min(top_n, n - 1))
    rho = sps.spearmanr(score, y).statistic if n > 2 else float("nan")
    return {
        "n": n, "top_decile_mean": float(y[top].mean()), "rest_mean": float(y[~top].mean()),
        "top_decile_minus_rest": float(y[top].mean() - y[~top].mean()),
        "top100_mean": float(y[t100].mean()), "top100_minus_rest": float(
            y[t100].mean() - y[~t100].mean()),
        "spearman": float(rho),
    }


def decile_table(score: np.ndarray, y: np.ndarray) -> list[dict]:
    order = np.argsort(-score, kind="stable")
    rows = []
    for i, idx in enumerate(np.array_split(order, 10), 1):
        rows.append({"decile": i, "n": int(len(idx)), "mean_p1_score": float(score[idx].mean()),
                     "mean_p2_markout": float(y[idx].mean()),
                     "share_positive": float((y[idx] > 0).mean())})
    return rows


def bootstrap_metrics(score: np.ndarray, y: np.ndarray, n_boot: int = 500, seed: int = 11) -> dict:
    """95% percentile intervals of the headline metrics, resampling wallets with replacement."""
    rng = np.random.default_rng(seed)
    n = len(score)
    keys = ("top_decile_mean", "rest_mean", "top_decile_minus_rest", "top100_mean",
            "top100_minus_rest", "spearman")
    draws = {k: [] for k in keys}
    for _ in range(n_boot):
        i = rng.integers(0, n, n)
        m = _metrics(score[i], y[i])
        for k in keys:
            draws[k].append(m[k])
    return {k: [float(np.nanpercentile(v, 2.5)), float(np.nanpercentile(v, 97.5))]
            for k, v in draws.items()}


def evaluate_ranking(score: np.ndarray, y: np.ndarray, n_boot: int = 500) -> dict:
    ok = np.isfinite(score) & np.isfinite(y)
    s, t = score[ok], y[ok]
    out = _metrics(s, t)
    out["ci95"] = bootstrap_metrics(s, t, n_boot)
    out["deciles"] = decile_table(s, t)
    return out


def significant_persistence(q: np.ndarray, y: np.ndarray, eval_mask: np.ndarray,
                            n_boot: int = 500, seed: int = 5) -> dict:
    """Of the p1 wallets with q < 0.1 (and enough p2 activity), how many are still positive in p2?
    Compared with the same share among all evaluated wallets and among untested-or-insignificant
    ones, so 'half stayed positive' can be read against what chance would give."""
    sig = eval_mask & np.isfinite(q) & (q < 0.1)
    rest = eval_mask & ~sig
    rng = np.random.default_rng(seed)

    def share(m):
        return float((y[m] > 0).mean()) if m.sum() else float("nan")

    ys = y[sig]
    boots = [float((ys[rng.integers(0, len(ys), len(ys))] > 0).mean()) for _ in range(n_boot)
             ] if len(ys) else []
    return {
        "n_significant_in_p1_and_active_in_p2": int(sig.sum()),
        "share_positive_in_p2": share(sig),
        "share_positive_ci95": ([float(np.percentile(boots, 2.5)),
                                 float(np.percentile(boots, 97.5))] if boots else None),
        "mean_p2_markout": float(ys.mean()) if len(ys) else float("nan"),
        "share_positive_in_p2_all_evaluated": share(eval_mask),
        "share_positive_in_p2_not_significant": share(rest),
    }


def persistence(p1: dict[str, np.ndarray], p2: dict[str, np.ndarray], horizon: str = "6",
                min_p1: tuple[int, int] = (10, 5), min_p2: tuple[int, int] = (10, 3),
                n_boot: int = 500, seed: int = 3) -> dict:
    """Rank wallets by p1 data and measure their p2 markout.

    `p1` / `p2` hold aligned arrays for the wallets present in both periods (same order):
    p1 needs edge_{h}h, mo_{h}h, t_{h}h, usd, hit_{h}h, roi_res, q_value, n_obs_{h}h, n_mkts_{h}h;
    p2 needs mo_{h}h, n_obs_{h}h, n_mkts_{h}h.
    """
    h = horizon
    ok1 = (p1[f"n_obs_{h}h"] >= min_p1[0]) & (p1[f"n_mkts_{h}h"] >= min_p1[1])
    ok2 = (p2[f"n_obs_{h}h"] >= min_p2[0]) & (p2[f"n_mkts_{h}h"] >= min_p2[1]) & np.isfinite(
        p2[f"mo_{h}h"])
    use = np.flatnonzero(ok1 & ok2)
    rng = np.random.default_rng(seed)
    use = use[rng.permutation(len(use))]  # random order so ties break randomly, not by wallet id
    y = p2[f"mo_{h}h"][use]
    scores = {
        "shrunk": p1[f"edge_{h}h"][use], "raw": p1[f"mo_{h}h"][use],
        "t": np.nan_to_num(p1[f"t_{h}h"][use], nan=-1e9), "volume": p1["usd"][use],
        "hit": p1[f"hit_{h}h"][use], "roi": p1["roi_res"][use],
        "random": rng.random(len(use)),
    }
    res: dict = {
        "horizon_h": int(h), "min_p1_orders_markets": list(min_p1),
        "min_p2_orders_markets": list(min_p2), "n_wallets": int(len(use)),
        "p2_mean_markout_all_wallets": float(y.mean()) if len(y) else float("nan"),
        "rankings": {},
    }
    for name, sc in scores.items():
        res["rankings"][name] = evaluate_ranking(sc, y, n_boot) if len(use) > 20 else {}
    if len(use):
        full_y = np.full(len(ok1), np.nan)
        full_y[use] = y
        mask = np.zeros(len(ok1), dtype=bool)
        mask[use] = True
        res["significant_q_lt_0.1"] = significant_persistence(p1["q_value"], full_y, mask, n_boot)
    return res
