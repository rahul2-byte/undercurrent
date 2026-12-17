"""Statistics for "is this wallet's edge luck?": cluster-robust t, empirical-Bayes shrinkage, a
sign-flip permutation test and Benjamini-Hochberg FDR. Pure numpy, no I/O.

Why each piece (the interview answers):
  * Orders in the same market are not independent (they react to the same news and move the same
    price), so a plain t-test on orders overstates the evidence. Treating each MARKET as one
    cluster and using a cluster-robust standard error fixes that without modelling the dependence.
  * A wallet with 12 orders and a lucky streak has a huge raw mean and almost no information.
    Empirical-Bayes shrinkage pulls every wallet's mean toward the population mean by exactly as
    much as its standard error says it should be (a "James-Stein"-style estimator), so ranks
    reward evidence, not noise.
  * Thousands of wallets are tested, so some will look good by chance. The sign-flip test gives a
    p-value that needs no distribution assumption (only that, with no skill, a market's net markout
    is as likely to be positive as negative), and Benjamini-Hochberg controls the expected share
    of false discoveries among the wallets we call significant.
"""

from __future__ import annotations

import numpy as np


def weighted_mean_and_cluster_se(
    values: np.ndarray, weights: np.ndarray, clusters: np.ndarray
) -> tuple[float, float, float]:
    """USD-weighted mean, cluster-robust standard error and t, for one wallet's orders.

    theta = sum(w x) / sum(w). With cluster scores u_c = sum_{i in c} w_i (x_i - theta), the
    CR1 estimator is Var(theta) = G/(G-1) * sum_c u_c^2 / (sum w)^2, G = number of clusters.
    Returns (theta, se, t); se and t are NaN when there is a single cluster.
    """
    values = np.asarray(values, dtype=np.float64)
    weights = np.asarray(weights, dtype=np.float64)
    _, inv = np.unique(clusters, return_inverse=True)
    w_tot = weights.sum()
    theta = float((weights * values).sum() / w_tot)
    u = np.bincount(inv, weights=weights * (values - theta))
    g = len(u)
    if g < 2:
        return theta, float("nan"), float("nan")
    se = float(np.sqrt(g / (g - 1) * (u ** 2).sum()) / w_tot)
    return theta, se, (theta / se if se > 0 else float("nan"))


def se_from_cluster_sums(u2_sum: np.ndarray, w_tot: np.ndarray, g: np.ndarray) -> np.ndarray:
    """The same CR1 standard error from pre-aggregated sums (what the SQL stage produces)."""
    u2_sum, w_tot, g = (np.asarray(a, dtype=np.float64) for a in (u2_sum, w_tot, g))
    with np.errstate(divide="ignore", invalid="ignore"):
        se = np.sqrt(g / (g - 1) * u2_sum) / w_tot
    return np.where(g >= 2, se, np.nan)


SE_MIN = 0.05  # logit units: no wallet's edge is known better than this


def conservative_se(se_cluster: np.ndarray, sigma0: float, n_eff: np.ndarray,
                    n_clusters: np.ndarray, min_clusters: int = 5) -> np.ndarray:
    """Cluster-robust se, except for wallets with fewer than `min_clusters` markets, which get
    max(cluster se, iid se with the population's own spread).

    Cluster-robust errors are unreliable with few clusters (and undefined with one), and such a
    wallet can by chance have near-identical markouts. For those the floor sigma0/sqrt(n_eff)
    (n_eff = Kish effective sample size of the USD weights) stops it from looking certain. It is
    NOT applied to wallets with enough markets: a first version applied it to everyone, and
    since sigma0 (the USD-weighted spread of all markouts, ~3 logit) is far larger than a typical
    wallet's own spread, every se was inflated, the estimated skill variance tau^2 fell to 0 and
    all wallets shrank to one value. A global floor SE_MIN stops wallets whose markouts are all
    identical (zero variance) from looking certain.
    """
    floor = sigma0 / np.sqrt(np.maximum(np.asarray(n_eff, dtype=np.float64), 1.0))
    se = np.asarray(se_cluster, dtype=np.float64)
    few = np.asarray(n_clusters) < min_clusters
    se = np.where(np.isnan(se), floor, np.where(few, np.maximum(se, floor), se))
    return np.maximum(se, SE_MIN)  # zero-variance wallets (all markouts identical) look certain


def eb_prior(theta: np.ndarray, se: np.ndarray) -> tuple[float, float]:
    """Prior mean mu0 and variance tau2 of true wallet edge, by the method of moments:
    observed theta_i ~ N(edge_i, se_i^2), edge_i ~ N(mu0, tau2), so Var(theta) = tau2 + mean(se^2)
    and tau2 = max(0, Var(theta) - mean(se^2)).

    Unweighted on purpose. The usual precision-weighted DerSimonian-Laird estimator was tried
    first and collapsed to tau2 = 0 on the real data: a few wallets have a (cluster) standard
    error of almost zero, which gives them an enormous weight and pins the mean to them."""
    theta, se = np.asarray(theta, dtype=np.float64), np.asarray(se, dtype=np.float64)
    ok = np.isfinite(theta) & np.isfinite(se)
    theta, se = theta[ok], se[ok]
    if len(theta) < 3:
        return float(np.mean(theta)) if len(theta) else 0.0, 0.0
    return float(theta.mean()), float(max(0.0, theta.var(ddof=1) - (se ** 2).mean()))


def shrink(theta: np.ndarray, se: np.ndarray, mu0: float, tau2: float
           ) -> tuple[np.ndarray, np.ndarray]:
    """Posterior mean and sd of the true edge: mu0 + B (theta - mu0) with B = tau2/(tau2 + se^2)."""
    theta, se = np.asarray(theta, dtype=np.float64), np.asarray(se, dtype=np.float64)
    b = tau2 / (tau2 + se ** 2)
    post_sd = np.sqrt(b) * se  # sqrt(tau2 se2 / (tau2 + se2))
    return mu0 + b * (theta - mu0), post_sd


def sign_flip_exceed(
    s_pad: np.ndarray, obs: np.ndarray, n_perm: int, rng: np.random.Generator, batch: int = 2000
) -> np.ndarray:
    """For each wallet (row of `s_pad`, cluster sums padded with zeros) count the sign-flip draws
    whose total sum(eps_c * s_c) is >= the observed sum(s_c). One shared set of random signs per
    call: every wallet's p-value is valid on its own (same draws do not bias a single test)."""
    counts = np.zeros(len(obs), dtype=np.int64)
    tol = 1e-9 * (np.abs(s_pad).sum(axis=1) + 1e-300)
    done = 0
    while done < n_perm:
        b = min(batch, n_perm - done)
        eps = rng.integers(0, 2, size=(b, s_pad.shape[1]), dtype=np.int8).astype(np.float64)
        eps = 2.0 * eps - 1.0
        counts += ((eps @ s_pad.T) >= (obs - tol)).sum(axis=0)
        done += b
    return counts


def _pad_blocks(sizes: np.ndarray, block: int) -> list[np.ndarray]:
    """Index blocks of wallets, sorted by cluster count so padding stays small."""
    order = np.argsort(sizes, kind="stable")
    return [order[i:i + block] for i in range(0, len(order), block)]


def sign_flip_pvalues(
    cluster_sums: np.ndarray, offsets: np.ndarray, seed: int = 0,
    n_perm: int = 2000, n_perm_refine: int = 100_000, refine_below: float = 0.01,
    n_perm_final: int = 2_000_000, final_below: float = 1e-4,
    block: int = 256, max_elems: int = 20_000_000,
) -> np.ndarray:
    """One-sided permutation p-values (H1: positive edge) for many wallets at once.

    `cluster_sums` holds each wallet's per-market sums s_c = sum_i usd_i * markout_i, concatenated;
    wallet w owns cluster_sums[offsets[w]:offsets[w+1]]. Under H0 (no skill) a market's net
    markout is equally likely to be positive or negative, so we flip each market's sign at random
    and ask how often the flipped total reaches the real total. Stage 1 uses `n_perm` draws; any
    wallet with p < `refine_below` is redone with `n_perm_refine` fresh draws, so small p-values
    have the resolution Benjamini-Hochberg needs, and any with p < `final_below` is redone once more
    with `n_perm_final` draws. p = (1 + exceed) / (1 + draws), so the smallest p-value is
    1 / (1 + n_perm_final) = 5e-7 by default: below the smallest BH cutoff that matters
    (0.1 / 26,000 = 3.8e-6) and of the same order as the exact minimum 2**-20 = 9.5e-7 that a wallet
    with 20 markets can reach (the draws are random sign patterns, not an enumeration).
    """
    sizes = np.diff(offsets)
    n = len(sizes)
    totals = np.add.reduceat(cluster_sums, offsets[:-1]) if len(cluster_sums) else np.zeros(n)
    totals = np.where(sizes > 0, totals, 0.0)
    rng = np.random.default_rng(seed)
    p = np.ones(n)

    def run(idx: np.ndarray, draws: int) -> np.ndarray:
        out = np.zeros(len(idx))
        for blk in _pad_blocks(sizes[idx], block):
            # keep the padded block small enough for memory
            for sub in np.array_split(blk, max(1, int(np.ceil(
                    len(blk) * sizes[idx[blk]].max() / max_elems)))):
                if len(sub) == 0:
                    continue
                ids = idx[sub]
                width = int(sizes[ids].max())
                pad = np.zeros((len(ids), width))
                for r, w in enumerate(ids):
                    pad[r, :sizes[w]] = cluster_sums[offsets[w]:offsets[w + 1]]
                cnt = sign_flip_exceed(pad, totals[ids], draws, rng,
                                       batch=max(100, min(2000, max_elems // max(width, 1) // 8)))
                out[sub] = (1.0 + cnt) / (1.0 + draws)
        return out

    all_idx = np.flatnonzero(sizes > 0)
    p[all_idx] = run(all_idx, n_perm)
    redo = all_idx[p[all_idx] < refine_below]
    if len(redo) and n_perm_refine > n_perm:
        p[redo] = run(redo, n_perm_refine)
    final = all_idx[p[all_idx] < final_below]
    if len(final) and n_perm_final > n_perm_refine:
        p[final] = run(final, n_perm_final)
    return p


def bh_qvalues(p: np.ndarray) -> np.ndarray:
    """Benjamini-Hochberg adjusted p-values (q-values): the smallest FDR level at which each
    wallet would be called significant. q_(i) = min_{j >= i} p_(j) * m / j."""
    p = np.asarray(p, dtype=np.float64)
    m = len(p)
    if m == 0:
        return p.copy()
    order = np.argsort(p, kind="stable")
    scaled = p[order] * m / np.arange(1, m + 1)
    q_sorted = np.minimum.accumulate(scaled[::-1])[::-1]
    q = np.empty(m)
    q[order] = np.minimum(q_sorted, 1.0)
    return q
