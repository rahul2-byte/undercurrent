"""Evaluation of the trade anomaly models on the TEST split only.

What: ranking metrics (PR-AUC, ROC-AUC, precision@k, lift) with bootstrap confidence intervals,
calibration, permutation importance and breakdowns, for Model B and for the baselines.

Why these choices:
* PR-AUC is the headline because positives are rare (a fraction of a percent of orders); ROC-AUC
  is reported too but flatters rare-event models. Precision@k answers "if I read the top k orders,
  how many preceded a move".
* The bootstrap resamples MARKETS, not orders. Orders in one market share their label (a move
  labels dozens of orders at once) and their market, so treating them as independent would give
  intervals far too narrow. Each replicate is a vector of market multiplicities used as row
  weights, which makes one replicate a single pass over the sorted scores.
* No tuning happens here: every threshold and hyperparameter was fixed on train/validation.
"""

from __future__ import annotations

import re
from dataclasses import dataclass

import numpy as np

CATEGORIES = [
    ("sports", r"\bvs\.?\b|\bnba\b|\bnfl\b|\bnhl\b|\bmlb\b|\bufc\b|champion|super bowl|league|"
               r"premier|stanley cup|ballon|\bmvp\b|world series|tennis|grand slam|"
               r"lol:|dota|counter-strike|valorant|esports|\bbo[35]\b|playoffs|open winner"),
    ("crypto", r"bitcoin|\bbtc\b|ethereum|\beth\b|solana|\bxrp\b|crypto|satoshi|dogecoin|token|"
               r"\bcoin\b"),
    ("economy", r"\bfed\b|interest rate|inflation|\bcpi\b|\bgdp\b|recession|rate cut|\bipo\b|"
               r"market cap|stock|nvidia|tesla|jobs report|unemployment"),
    ("politics", r"election|president|senate|\bhouse\b|congress|governor|mayor|midterm|"
                 r"prime minister|\bparty\b|nominee|trump|biden|harris|vote|popular vote|"
                 r"electoral|cabinet|speaker"),
    ("geopolitics", r"israel|iran|ukraine|russia|china|taiwan|ceasefire|\bwar\b|invade|invasion|"
                    r"strike|hezbollah|hamas|gaza|nato|sanction|blockade|military"),
]


def categorize(text: str) -> str:
    """Broad topic from keywords in the event title and question; first matching rule wins.
    Approximate by design (reported as such)."""
    t = text.lower()
    for name, pat in CATEGORIES:
        if re.search(pat, t):
            return name
    return "other"


# --- ranking metrics with row weights ----------------------------------------------------------

@dataclass
class Ranked:
    """Scores sorted once (descending); metrics for any row weights are then one cumulative pass."""

    order: np.ndarray
    ends: np.ndarray  # True at the last row of each group of tied scores

    @classmethod
    def from_scores(cls, score: np.ndarray) -> Ranked:
        order = np.argsort(-score, kind="stable")
        s = score[order]
        ends = np.concatenate([s[1:] != s[:-1], [True]])
        return cls(order, ends)


def curve_metrics(r: Ranked, y: np.ndarray, w: np.ndarray | None = None,
                  ks: tuple[int, ...] = ()) -> dict:
    """PR-AUC (average precision, step-wise like scikit-learn), ROC-AUC and precision@k, all
    computed from the same weighted cumulative counts. Ties are treated as one threshold."""
    yy = y[r.order].astype(np.float64)
    ww = np.ones_like(yy) if w is None else w[r.order].astype(np.float64)
    tp_row = np.cumsum(yy * ww)
    seen = np.cumsum(ww)
    tp = tp_row[r.ends]
    fp = seen[r.ends] - tp
    p_tot, n_tot = tp[-1], fp[-1]
    out: dict = {"n_pos": float(p_tot), "n": float(seen[-1])}
    if p_tot <= 0 or n_tot <= 0:
        return {**out, "pr_auc": float("nan"), "roc_auc": float("nan"),
                **{f"p_at_{k}": float("nan") for k in ks}}
    prec = tp / np.maximum(tp + fp, 1e-12)
    rec = tp / p_tot
    out["pr_auc"] = float(np.sum(np.diff(rec, prepend=0.0) * prec))
    fpr = np.concatenate([[0.0], fp / n_tot])
    tpr = np.concatenate([[0.0], rec])
    out["roc_auc"] = float(np.sum(np.diff(fpr) * (tpr[1:] + tpr[:-1]) / 2))
    for k in ks:
        i = int(np.searchsorted(seen, k, side="right"))
        out[f"p_at_{k}"] = float(tp_row[i - 1] / seen[i - 1]) if i > 0 else float("nan")
    return out


def bootstrap_by_group(
    scores: dict[str, np.ndarray], y: np.ndarray, group: np.ndarray, n_boot: int = 200,
    seed: int = 20260101, ks: tuple[int, ...] = (100, 1000, 10000),
) -> dict[str, dict]:
    """Point estimates and 95% percentile intervals for several score vectors, resampling groups
    (markets) with replacement. The same resamples are used for all scores (paired)."""
    codes, inv = np.unique(group, return_inverse=True)
    m = len(codes)
    rng = np.random.default_rng(seed)
    ranked = {k: Ranked.from_scores(v) for k, v in scores.items()}
    base = {k: curve_metrics(ranked[k], y, None, ks) for k in scores}
    reps: dict[str, list[dict]] = {k: [] for k in scores}
    base_rates = []
    for _ in range(n_boot):
        counts = np.bincount(rng.integers(0, m, m), minlength=m).astype(np.float64)
        w = counts[inv]
        base_rates.append(float((y * w).sum() / w.sum()))
        for k in scores:
            reps[k].append(curve_metrics(ranked[k], y, w, ks))
    out: dict[str, dict] = {}
    br = np.array(base_rates)
    for k in scores:
        res: dict = {}
        for metric in ("pr_auc", "roc_auc", *[f"p_at_{x}" for x in ks]):
            vals = np.array([r[metric] for r in reps[k]])
            lo, hi = np.nanpercentile(vals, [2.5, 97.5])
            res[metric] = {"value": base[k][metric], "ci_low": float(lo), "ci_high": float(hi)}
        pr = np.array([r["pr_auc"] for r in reps[k]])
        res["lift_pr_auc"] = {
            "value": base[k]["pr_auc"] / (base[k]["n_pos"] / base[k]["n"]),
            "ci_low": float(np.nanpercentile(pr / br, 2.5)),
            "ci_high": float(np.nanpercentile(pr / br, 97.5)),
        }
        out[k] = res
    return out


def bootstrap_difference(
    old: np.ndarray, new: np.ndarray, y: np.ndarray, group: np.ndarray, n_boot: int = 200,
) -> dict:
    """PR-AUC of both and of their difference, resampling markets (the same draws for both)."""
    codes, inverse = np.unique(group, return_inverse=True)
    rng = np.random.default_rng(20261219)
    ranked = {"current": Ranked.from_scores(old), "challenger": Ranked.from_scores(new)}
    point = {k: curve_metrics(r, y) for k, r in ranked.items()}
    reps: dict[str, list[float]] = {k: [] for k in ranked}
    for _ in range(n_boot):
        counts = np.bincount(rng.integers(0, len(codes), len(codes)), minlength=len(codes))
        w = counts[inverse].astype(np.float64)
        for k, r in ranked.items():
            reps[k].append(curve_metrics(r, y, w)["pr_auc"])
    a, b = np.array(reps["current"]), np.array(reps["challenger"])
    interval = lambda v: [float(np.nanpercentile(v, q)) for q in (2.5, 97.5)]  # noqa: E731
    out = {k: {"pr_auc": point[k]["pr_auc"], "pr_auc_ci95": interval(np.array(reps[k])),
               "roc_auc": point[k]["roc_auc"]} for k in ranked}
    diff = point["challenger"]["pr_auc"] - point["current"]["pr_auc"]
    out["difference"] = {"pr_auc": diff, "ci95": interval(b - a),
                         "relative": diff / max(point["current"]["pr_auc"], 1e-12)}
    return out


def lift_at(r: Ranked, y: np.ndarray, ks: tuple[int, ...]) -> dict[str, float]:
    base = float(y.mean())
    m = curve_metrics(r, y, None, ks)
    return {f"lift_at_{k}": (m[f"p_at_{k}"] / base if base > 0 else float("nan")) for k in ks}


def within_group_auc(score: np.ndarray, y: np.ndarray, group: np.ndarray, min_pos: int = 3) -> dict:
    """ROC-AUC computed inside each market separately, then averaged over markets that have at
    least `min_pos` positives and at least one negative. It asks "does the score tell the
    orders that preceded a move from the other orders of the *same* market", which removes the
    easy part of the task (hot markets vs quiet ones)."""
    from scipy.stats import rankdata

    order = np.argsort(group, kind="stable")
    g = group[order]
    bounds = np.flatnonzero(np.diff(g)) + 1
    aucs, weights = [], []
    for sl in np.split(np.arange(len(g)), bounds):
        idx = order[sl]
        yy = y[idx]
        npos = int(yy.sum())
        nneg = len(yy) - npos
        if npos < min_pos or nneg < 1:
            continue
        r = rankdata(score[idx])
        aucs.append((r[yy == 1].sum() - npos * (npos + 1) / 2) / (npos * nneg))
        weights.append(npos)
    if not aucs:
        return {"markets": 0, "mean": None, "median": None, "weighted_by_positives": None}
    a, w = np.array(aucs), np.array(weights, dtype=np.float64)
    return {"markets": len(a), "mean": float(a.mean()), "median": float(np.median(a)),
            "weighted_by_positives": float((a * w).sum() / w.sum())}


# --- calibration -------------------------------------------------------------------------------

CAL_EDGES = [0, 0.0005, 0.001, 0.002, 0.005, 0.01, 0.02, 0.05, 0.1, 0.2, 0.5, 1.0000001]


def calibration_table(p: np.ndarray, y: np.ndarray, edges: list[float] = CAL_EDGES) -> dict:
    """Reliability: for bins of predicted probability, mean prediction vs observed positive rate."""
    b = np.digitize(p, edges[1:-1])
    rows = []
    ece = 0.0
    for i in range(len(edges) - 1):
        sel = b == i
        n = int(sel.sum())
        if n == 0:
            continue
        mp, obs = float(p[sel].mean()), float(y[sel].mean())
        ece += n / len(p) * abs(mp - obs)
        rows.append({"bin": f"{edges[i]:g}-{min(edges[i + 1], 1):g}", "n": n,
                     "n_pos": int(y[sel].sum()), "mean_pred": mp, "observed": obs})
    return {
        "bins": rows, "ece": ece, "brier": float(np.mean((p - y) ** 2)),
        "brier_base_rate_only": float(np.mean((y.mean() - y) ** 2)),
    }


# --- permutation importance ------------------------------------------------------------------

def permutation_importance(
    predict, x: np.ndarray, y: np.ndarray, names: list[str], n_repeats: int = 3, seed: int = 0,
) -> list[dict]:
    """Drop in PR-AUC when one feature column is shuffled (rows are permuted, so the feature
    keeps its distribution but loses its link to the order). Computed on test rows."""
    rng = np.random.default_rng(seed)
    base = curve_metrics(Ranked.from_scores(predict(x)), y)["pr_auc"]
    res = []
    for j, name in enumerate(names):
        drops = []
        keep = x[:, j].copy()
        for _ in range(n_repeats):
            x[:, j] = keep[rng.permutation(len(keep))]
            drops.append(base - curve_metrics(Ranked.from_scores(predict(x)), y)["pr_auc"])
        x[:, j] = keep
        res.append({"feature": name, "pr_auc_drop": float(np.mean(drops)),
                    "pr_auc_drop_sd": float(np.std(drops))})
    res.sort(key=lambda r: -r["pr_auc_drop"])
    return res
