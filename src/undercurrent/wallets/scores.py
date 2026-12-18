"""From per-wallet sums to scores: markout means, cluster-robust t, shrunk edge, permutation p and
BH q-values, and the unusual-trader model (Isolation Forest) with plain-language reasons.

Everything for one period uses that period's rows only. The one cross-period object is the
Isolation Forest: fitted on p1 (the past) and applied to every period, as in the trade
anomaly model.

Choices (see docs/decisions/0008-trader-scores.md):
  * primary horizon 6 h, fixed before any result was looked at (it is also the trade anomaly label
    horizon); 1 h and 24 h are computed as a sensitivity check;
  * tested wallets: at least 30 orders and 20 markets with an observed 6 h markout. 20 markets
    gives the sign-flip test 2**20 distinct outcomes (exact minimum p 9.5e-7). The test is Monte
    Carlo, with three stages (2,000 / 100,000 / 2,000,000 draws as p falls), so its smallest
    reportable p is 5e-7: below the Benjamini-Hochberg threshold for ~26,000 tests
    (0.1 / 26,000 = 3.8e-6). With 10 markets (p >= 1e-3) no wallet could ever be significant at
    that many tests;
  * the shrinkage prior is estimated on the broader group of wallets with 10 orders and 5 markets.
"""

from __future__ import annotations

import numpy as np

from undercurrent.config import WINDOW_BOUNDS
from undercurrent.wallets import stats
from undercurrent.wallets.periods import FRESH_AFTER_S, PERIODS, period_start_end

HORIZONS = ("1", "6", "24")
PRIMARY = "6"
PRIOR_MIN_ORDERS, PRIOR_MIN_MARKETS = 10, 5
MIN_ANOMALY_ORDERS = 5
FRESH_BIG_QUANTILE = 0.999
BASE_SEED = 20260102


def _nan_div(a: np.ndarray, b: np.ndarray) -> np.ndarray:
    a, b = np.asarray(a, dtype=np.float64), np.asarray(b, dtype=np.float64)
    with np.errstate(divide="ignore", invalid="ignore"):
        return np.where(b > 0, a / np.where(b > 0, b, 1.0), np.nan)


def horizon_stats(c: dict[str, np.ndarray], h: str, prior_min: tuple[int, int] | None = None
                  ) -> dict[str, np.ndarray | float]:
    """Mean, standard errors, t and shrunk edge of one horizon for every wallet of a period.

    `c` has the SQL sums: n{h}, w{h}, s{h}, q{h}, ss{h}, h{h}, g{h}, u{h}.
    """
    prior_min = prior_min or (PRIOR_MIN_ORDERS, PRIOR_MIN_MARKETS)
    n, w, s, q, ss, g, u = (
        c[f"n{h}"].astype(np.float64), c[f"w{h}"], c[f"s{h}"], c[f"q{h}"], c[f"ss{h}"],
        c[f"g{h}"].astype(np.float64), c[f"u{h}"])
    mean = _nan_div(s, w)
    n_eff = _nan_div(w * w, q)
    # population spread of a markout (USD-weighted), the floor for small-sample standard errors
    tot_w = w.sum()
    pooled = s.sum() / tot_w if tot_w > 0 else 0.0
    sigma0 = float(np.sqrt(max(ss.sum() / tot_w - pooled ** 2, 1e-12))) if tot_w > 0 else 1.0
    se_cl = stats.se_from_cluster_sums(u, w, g)
    se = stats.conservative_se(se_cl, sigma0, np.nan_to_num(n_eff, nan=1.0), g)
    with np.errstate(divide="ignore", invalid="ignore"):
        t = np.where(np.isfinite(se_cl) & (se_cl > 0), mean / se_cl, np.nan)
    in_prior = (n >= prior_min[0]) & (g >= prior_min[1]) & np.isfinite(mean)
    mu0, tau2 = stats.eb_prior(mean[in_prior], se[in_prior])
    edge, post_sd = stats.shrink(np.where(np.isfinite(mean), mean, mu0), se, mu0, tau2)
    edge = np.where(np.isfinite(mean), edge, np.nan)
    return {
        "mean": mean, "se": se, "t": t, "edge": edge,
        "edge_lo": edge - 1.96 * post_sd, "edge_hi": edge + 1.96 * post_sd,
        "hit": _nan_div(c[f"h{h}"], c[f"n{h}"]), "mu0": mu0, "tau2": tau2, "sigma0": sigma0,
        "n_prior": int(in_prior.sum()),
    }


def permutation_stage(takers: np.ndarray, cell_takers: np.ndarray, cell_s: np.ndarray,
                      seed: int, n_perm: int = 2000, n_perm_refine: int = 100_000,
                      n_perm_final: int = 2_000_000,
                      ) -> tuple[np.ndarray, np.ndarray]:
    """Sign-flip p-values for the wallets in `takers` (sorted by wallet, as the cell file is).
    Returns (p aligned with `takers`, BH q aligned with `takers`)."""
    if len(takers) == 0:
        return np.zeros(0), np.zeros(0)
    starts = np.concatenate([[0], np.flatnonzero(cell_takers[1:] != cell_takers[:-1]) + 1])
    owners = cell_takers[starts]
    offsets = np.concatenate([starts, [len(cell_takers)]])
    p_cells = stats.sign_flip_pvalues(cell_s, offsets, seed=seed, n_perm=n_perm,
                                      n_perm_refine=n_perm_refine,
                                      n_perm_final=n_perm_final)
    where = {w: i for i, w in enumerate(owners)}
    p = np.array([p_cells[where[w]] if w in where else np.nan for w in takers])
    q = np.full(len(p), np.nan)
    ok = np.isfinite(p)
    q[ok] = stats.bh_qvalues(p[ok])
    return p, q


def period_scores(c: dict[str, np.ndarray], cells: tuple[np.ndarray, np.ndarray] | None,
                  period: str, n_perm: int = 2000, n_perm_refine: int = 100_000,
                  eligible_n: int = 30, eligible_m: int = 20,
                  n_perm_final: int = 2_000_000) -> dict[str, np.ndarray]:
    """All edge statistics of one period. `c` are the wallet sums of that period's rows;
    `cells` = (wallet array, cluster sums) of the wallets that pass the eligibility rule."""
    out: dict[str, np.ndarray] = {}
    prior: dict[str, float] = {}
    for h in HORIZONS:
        hs = horizon_stats(c, h)
        out[f"mo_{h}h"], out[f"se_{h}h"], out[f"t_{h}h"] = hs["mean"], hs["se"], hs["t"]
        out[f"edge_{h}h"], out[f"edge_{h}h_lo"], out[f"edge_{h}h_hi"] = (
            hs["edge"], hs["edge_lo"], hs["edge_hi"])
        out[f"hit_{h}h"] = hs["hit"]
        out[f"n_obs_{h}h"], out[f"n_mkts_{h}h"] = c[f"n{h}"], c[f"g{h}"]
        prior.update({f"mu0_{h}h": hs["mu0"], f"tau2_{h}h": hs["tau2"],
                      f"sigma0_{h}h": hs["sigma0"], f"n_prior_{h}h": hs["n_prior"]})
    elig = (c[f"n{PRIMARY}"] >= eligible_n) & (c[f"g{PRIMARY}"] >= eligible_m)
    out["eligible"] = elig
    p = np.full(len(elig), np.nan)
    q = np.full(len(elig), np.nan)
    if elig.any() and cells is not None:
        idx = np.flatnonzero(elig)
        order = np.argsort(c["taker"][idx], kind="stable")
        idx = idx[order]
        seed = BASE_SEED + PERIODS.index(period)
        p[idx], q[idx] = permutation_stage(c["taker"][idx], cells[0], cells[1], seed,
                                           n_perm, n_perm_refine, n_perm_final)
    out["p_perm"], out["q_value"] = p, q
    out["roi_res"] = _nan_div(c["sr"], c["wr"])
    out["n_roi"] = c["nr"]
    out["_prior"] = prior  # type: ignore[assignment]
    return out


# ------------------------------------------------------------------------------------------
# Unusual-trader model
# ------------------------------------------------------------------------------------------

ANOMALY_FEATURES = [
    "log_orders", "log_markets", "log_usd", "log_mean_order", "hhi", "top_share", "log_age_days",
    "pre_move_share", "maker_share", "mo_6h_clip", "hit_6h", "log_first_usd_fresh",
]
IF_PARAMS = dict(n_estimators=300, max_samples=256, contamination="auto", random_state=7)
IF_FIT_ROWS = 200_000


def anomaly_matrix(f: dict[str, np.ndarray]) -> np.ndarray:
    """Standardisable wallet features, NaN-free. All heavy-tailed counts are log-scaled."""
    def fill(a, v):
        return np.where(np.isfinite(a), a, v)
    cols = [
        np.log1p(f["n_orders"]), np.log1p(f["n_markets"]), np.log1p(f["usd"]),
        np.log1p(f["usd"] / np.maximum(f["n_orders"], 1)), f["hhi"], f["top_share"],
        np.log1p(np.maximum(f["age_days"], 0)), fill(f["pre_move_share"], 0.0),
        fill(f["maker_share"], 0.0), np.clip(fill(f["mo_6h"], 0.0), -2.0, 2.0),
        fill(f["hit_6h"], 0.5),
        np.log1p(np.where(f["fresh"], f["first_order_usd"], 0.0)),
    ]
    return np.column_stack(cols).astype(np.float64)


def top_phrase(pct: float) -> str | None:
    """'top 0.1%' ... for a percentile in [0, 1] (1 = most extreme); None when not extreme."""
    share = (1.0 - pct) * 100.0
    for cut in (0.1, 0.5, 1.0, 5.0):
        if share <= cut:
            return f"top {cut:g}%"
    return None


class ReasonBook:
    """Reference distributions (the p1 wallets) that turn a feature value into a percentile."""

    def __init__(self, ref: dict[str, np.ndarray]):
        self.ref = {k: np.sort(v[np.isfinite(v)]) for k, v in ref.items()}

    def pct(self, name: str, v: np.ndarray) -> np.ndarray:
        r = self.ref[name]
        return np.searchsorted(r, v, side="right") / max(len(r), 1)


REASON_FEATURES = ("usd", "mean_order", "top_share", "pre_move_share", "mo_6h", "first_usd")


def reason_reference(f: dict[str, np.ndarray]) -> dict[str, np.ndarray]:
    return {
        "usd": f["usd"], "mean_order": f["usd"] / np.maximum(f["n_orders"], 1),
        "top_share": f["top_share"], "pre_move_share": f["pre_move_share"], "mo_6h": f["mo_6h"],
        "first_usd": f["first_order_usd"][f["fresh"]],
    }


def build_reasons(f: dict[str, np.ndarray], book: ReasonBook, max_reasons: int = 3
                  ) -> list[list[str]]:
    """Up to three plain statements per wallet, each backed by a percentile or a test result.
    Wording is descriptive ("unusual"), never an accusation."""
    n = len(f["n_orders"])
    out: list[list[tuple[float, str]]] = [[] for _ in range(n)]
    pct = {k: book.pct(k, v) for k, v in {
        "usd": f["usd"], "mean_order": f["usd"] / np.maximum(f["n_orders"], 1),
        "top_share": np.nan_to_num(f["top_share"]), "pre_move_share": np.nan_to_num(
            f["pre_move_share"]), "mo_6h": np.nan_to_num(f["mo_6h"], nan=-9),
        "first_usd": np.nan_to_num(f["first_order_usd"])}.items()}
    big = f["n_orders"] >= MIN_ANOMALY_ORDERS
    for i in np.flatnonzero(big):
        r = out[i]
        if f["fresh_big_first"][i] and (ph := top_phrase(pct["first_usd"][i])):
            r.append((pct["first_usd"][i] + 0.5, f"first trade was in the {ph} for size "
                      "among wallets new to the data"))
        if f["top_share"][i] >= 0.5 and f["n_markets"][i] >= 3 and top_phrase(pct["top_share"][i]):
            share = f["top_share"][i] * 100
            r.append((pct["top_share"][i], f"{share:.0f}% of volume in one market"))
        if (ph := top_phrase(pct["usd"][i])):
            r.append((pct["usd"][i] - 0.001, f"total volume in the {ph} of wallets"))
        if (ph := top_phrase(pct["mean_order"][i])) and f["n_orders"][i] >= 10:
            r.append((pct["mean_order"][i] - 0.002, f"average order size in the {ph}"))
        pm = f["pre_move_share"][i]
        if np.isfinite(pm) and pm >= 0.2 and (ph := top_phrase(pct["pre_move_share"][i])):
            r.append((pct["pre_move_share"][i], f"{pm * 100:.0f}% of volume came before a "
                      f"same-direction price move ({ph})"))
        if (ph := top_phrase(pct["mo_6h"][i])) and f["n_obs_6h"][i] >= 10:
            q = f["q_value"][i]
            tail = f" (q = {q:.2g})" if np.isfinite(q) else " (too few markets to test)"
            r.append((pct["mo_6h"][i] + 0.001, f"6 h markout in the {ph}{tail}"))
    return [[t for _, t in sorted(r, key=lambda x: -x[0])[:max_reasons]] for r in out]


def fit_anomaly(x_p1: np.ndarray, seed: int = 7):
    """StandardScaler + Isolation Forest fitted on a sample of p1 wallets, and the sorted p1 scores
    (the reference distribution that turns a score into a percentile)."""
    from sklearn.ensemble import IsolationForest
    from sklearn.preprocessing import StandardScaler

    rng = np.random.default_rng(seed)
    fit_idx = rng.choice(len(x_p1), size=min(IF_FIT_ROWS, len(x_p1)), replace=False)
    scaler = StandardScaler().fit(x_p1[fit_idx])
    forest = IsolationForest(**{**IF_PARAMS, "n_jobs": 3}).fit(scaler.transform(x_p1[fit_idx]))
    ref = np.sort(-forest.score_samples(scaler.transform(x_p1)))
    return scaler, forest, ref


def anomaly_scores(scaler, forest, ref: np.ndarray, x: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
    """(raw score, percentile among the p1 wallets). Higher means more unusual."""
    s = -forest.score_samples(scaler.transform(x))
    return s, np.searchsorted(ref, s, side="right") / len(ref)


def fresh_threshold(first_usd: np.ndarray, fresh: np.ndarray) -> float:
    """First-order size that counts as 'big': the 99.9th percentile among p1's fresh wallets."""
    v = first_usd[fresh]
    return float(np.quantile(v, FRESH_BIG_QUANTILE)) if len(v) else float("inf")


def is_fresh(first_seen: np.ndarray, first_order_ts: np.ndarray, period: str) -> np.ndarray:
    """New to the data inside this period: the first fill (any role, any market) is inside the
    period and not in the first 3 days after its window opened, and the first taker order is
    within an hour of that first fill."""
    a, b = period_start_end(period)
    w0 = WINDOW_BOUNDS["election_2024" if period == "election_2024" else "recent_2026"][0]
    return ((first_seen >= max(a, w0 + FRESH_AFTER_S)) & (first_seen < b)
            & (first_order_ts - first_seen <= 3600))
