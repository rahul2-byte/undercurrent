"""Which past-only wallet ranking best predicts later edge, and how much of it is just price level?

What: score wallets on an earlier period, measure them on a later one. Candidates: the ones of
decision 0008 (shrunk edge, raw, t, hit rate), robust ones (winsorised, trimmed, ranked,
equal-order, equal-market), price-adjusted ones, blends of horizons, and a small learned ranker.

Why price adjustment: a wallet that buys near 95c sees a small rise far more often than a fall, so
its hit rate is high whatever it knows. Each order is therefore compared with the average order of
the SAME period at the same side price (the price of the outcome the order is long) and the same
direction; what is left is the "excess". The same baseline splits a later-period result into the
part the price level alone would give and the rest.

Why a learned ranker is chosen by cross-validation over wallets: it is fitted on one pair of
periods, so its score on that pair must come from wallets it did not see. The honest test is
then one run on a pair of periods nobody has used (decisions 0016 and 0018).

The functions that rank and measure are pure (numpy); DuckDB only sums orders per wallet and
market. A period's scores are computed from that period's orders only, baseline included.
"""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

import duckdb
import numpy as np
import pyarrow as pa
import pyarrow.parquet as pq
from scipy import stats as sps
from sklearn.ensemble import HistGradientBoostingRegressor
from sklearn.linear_model import Ridge

from undercurrent import config
from undercurrent.moves.core import MoveParams
from undercurrent.moves.run import make_chunks, universe
from undercurrent.trades.core import SQL_YES_DIR
from undercurrent.wallets import stages, stats

MIN_SCORE = (10, 5)  # orders, markets with a 6 h markout to be ranked (decision 0008)
MIN_OUTCOME = (10, 3)  # the same for the later period
PRICE_EDGES = (0.01, 0.02, 0.05, 0.1, 0.2, 0.3, 0.4, 0.5, 0.6, 0.7, 0.8, 0.9, 0.95, 0.98, 0.99)
WINSOR_Q = (0.05, 0.95)
TRIM = 0.1
COSTS_CENTS = (1, 2)
TOP_NS = (100, 500)


# ------------------------------------------------------------------------------------------
# Orders of one period, summed per wallet
# ------------------------------------------------------------------------------------------

def connect(spill: Path, memory: str = "1200MB", threads: int = 4) -> duckdb.DuckDBPyConnection:
    con = duckdb.connect()
    con.execute(f"SET memory_limit = '{memory}'")
    con.execute(f"SET threads = {threads}")
    spill.mkdir(parents=True, exist_ok=True)
    con.execute(f"SET temp_directory = '{spill}'")
    con.execute("SET max_temp_directory_size = '20GB'")
    con.execute("SET preserve_insertion_order = false")
    return con


def _bucket_sql(col: str) -> str:
    return " + ".join(f"({col} >= {e})::INT" for e in PRICE_EDGES)


def load_period(con: duckdb.DuckDBPyConnection, path: Path, window: str, start: int, end: int,
                min_obs: tuple[int, int], taker_prefix: str = "") -> dict[str, float]:
    """Temp tables `o` (orders of ranked wallets, with excess columns) for one period.

    Only orders with window = `window` and start <= ts < end are read, so nothing outside the
    period can reach a score. The price baseline uses ALL of the period's orders, not only those
    of the ranked wallets. Returns the period's global figures.
    """
    for t in ("a", "o", "base", "who", "rk"):
        con.execute(f"DROP TABLE IF EXISTS {t}")
    clip = "least(greatest(price::DOUBLE, 0.01), 0.99)"
    side = "CASE WHEN direction > 0 THEN price::DOUBLE ELSE 1 - price::DOUBLE END"
    con.execute(f"""
        CREATE TEMP TABLE a AS
        SELECT taker, market_id, direction::INTEGER AS d, usd::DOUBLE AS usd,
               ({side}) AS side, ({_bucket_sql(f'({side})')})::UTINYINT AS bk, {clip} AS c,
               mo_5m::DOUBLE AS mo_5m, mo_1h::DOUBLE AS mo_1h, mo_6h::DOUBLE AS mo_6h,
               mo_24h::DOUBLE AS mo_24h
        FROM read_parquet('{path}')
        WHERE "window" = ? AND ts >= ? AND ts < ? AND starts_with(taker, ?)""",
                [window, start, end, taker_prefix])
    lo, hi, zero, n = con.execute(
        f"SELECT quantile_cont(mo_6h, {WINSOR_Q[0]}), quantile_cont(mo_6h, {WINSOR_Q[1]}), "
        "avg((mo_6h = 0)::INT), count(mo_6h) FROM a").fetchone()
    if not n:
        raise ValueError(f"no orders with a 6 h markout in {window} [{start}, {end})")
    win = f"least(greatest(mo_6h, {lo}), {hi})"
    con.execute(f"""
        CREATE TEMP TABLE base AS
        SELECT d, bk,
               avg((mo_1h > 0)::INT) FILTER (WHERE mo_1h IS NOT NULL) AS e_hit1,
               avg((mo_6h > 0)::INT) FILTER (WHERE mo_6h IS NOT NULL) AS e_hit6,
               avg((mo_24h > 0)::INT) FILTER (WHERE mo_24h IS NOT NULL) AS e_hit24,
               avg(mo_6h) AS e_mo6, avg({win}) FILTER (WHERE mo_6h IS NOT NULL) AS e_win6
        FROM a GROUP BY d, bk""")
    # mid-rank of every markout value among the period's orders, ties shared
    con.execute("""
        CREATE TEMP TABLE rk AS
        SELECT v, (sum(n) OVER (ORDER BY v) - n / 2.0) / sum(n) OVER () AS r
        FROM (SELECT round(mo_6h, 3) AS v, count(*) AS n FROM a WHERE mo_6h IS NOT NULL
              GROUP BY 1)""")
    con.execute(f"""
        CREATE TEMP TABLE who AS
        SELECT taker FROM a WHERE mo_6h IS NOT NULL GROUP BY taker
        HAVING count(*) >= {min_obs[0]} AND count(DISTINCT market_id) >= {min_obs[1]}""")
    lp = "ln(c / (1 - c))"
    p5 = f"1 / (1 + exp(-({lp} + d * mo_5m)))"
    p6 = f"1 / (1 + exp(-({lp} + d * mo_6h)))"
    con.execute(f"""
        CREATE TEMP TABLE o AS
        SELECT a.taker, market_id, usd, side, mo_6h, mo_1h, mo_24h,
               (mo_6h > 0)::INT AS hit6, (mo_1h > 0)::INT AS hit1, (mo_24h > 0)::INT AS hit24,
               e_hit6, e_mo6,
               (mo_6h > 0)::INT - e_hit6 AS xhit6,
               CASE WHEN mo_1h IS NOT NULL THEN (mo_1h > 0)::INT - e_hit1 END AS xhit1,
               CASE WHEN mo_24h IS NOT NULL THEN (mo_24h > 0)::INT - e_hit24 END AS xhit24,
               mo_6h - e_mo6 AS xmo6, {win} AS win6, {win} - e_win6 AS xwin6, rk.r AS rank6,
               100 * d * ({p6} - c) AS cents6,
               100 * d * ({p6} - {p5}) AS follow6, mo_6h - mo_5m AS follow_logit
        FROM a JOIN who USING (taker) JOIN base USING (d, bk)
        LEFT JOIN rk ON rk.v = round(a.mo_6h, 3)""")
    con.execute("DROP TABLE a")
    return {"orders_with_6h": int(n), "share_zero_markout": float(zero),
            "winsor_lo": float(lo), "winsor_hi": float(hi)}


# name: (order column, weighting). "usd" = dollar-weighted, "order" = every order counts once,
# "market" = the wallet's mean per market, every market counts once.
METRICS: dict[str, tuple[str, str]] = {
    "raw": ("mo_6h", "usd"), "raw_1h": ("mo_1h", "usd"), "raw_24h": ("mo_24h", "usd"),
    "winsor": ("win6", "usd"), "excess": ("xmo6", "usd"), "excess_winsor": ("xwin6", "usd"),
    "order": ("mo_6h", "order"), "winsor_order": ("win6", "order"),
    "ranked": ("rank6", "order"), "excess_order": ("xmo6", "order"),
    "excess_winsor_order": ("xwin6", "order"), "hit": ("hit6", "order"),
    "hit_1h": ("hit1", "order"), "hit_24h": ("hit24", "order"), "xhit": ("xhit6", "order"),
    "xhit_1h": ("xhit1", "order"), "xhit_24h": ("xhit24", "order"),
    "market": ("mo_6h", "market"), "winsor_market": ("win6", "market"),
    "xhit_market": ("xhit6", "market"), "excess_winsor_market": ("xwin6", "market"),
    "cents": ("cents6", "order"), "follow": ("follow6", "order"),  # price cents, not log-odds
}


def cluster_stats(owner: np.ndarray, n_owners: int, sw: np.ndarray, w: np.ndarray
                  ) -> tuple[np.ndarray, np.ndarray, np.ndarray, np.ndarray]:
    """Weighted mean per wallet, its market-cluster standard error, the number of markets and the
    effective market count, from per (wallet, market) sums `sw` = sum(weight x), `w` = sum(weight).
    `owner` is the wallet index of each row."""
    tot = np.bincount(owner, weights=w, minlength=n_owners)
    total = np.bincount(owner, weights=sw, minlength=n_owners)
    with np.errstate(divide="ignore", invalid="ignore"):
        mean = total / tot
        u = sw - np.where(np.isfinite(mean), mean, 0.0)[owner] * w
        u2 = np.bincount(owner, weights=u * u, minlength=n_owners)
        g = np.bincount(owner, weights=(w > 0).astype(np.float64), minlength=n_owners)
        n_eff = tot * tot / np.bincount(owner, weights=w * w, minlength=n_owners)
    return mean, stats.se_from_cluster_sums(u2, tot, g), g, n_eff


def shrunk_mean(mean: np.ndarray, se_cl: np.ndarray, g: np.ndarray, n_eff: np.ndarray,
                sigma0: float) -> np.ndarray:
    """Empirical-Bayes posterior mean, as in decision 0008 (same floor, same prior estimator)."""
    se = stats.conservative_se(se_cl, sigma0, np.nan_to_num(n_eff, nan=1.0), g)
    ok = np.isfinite(mean)
    mu0, tau2 = stats.eb_prior(mean[ok], se[ok])
    edge, _ = stats.shrink(np.where(ok, mean, mu0), se, mu0, tau2)
    return np.where(ok, edge, np.nan)


def wallet_features(con: duckdb.DuckDBPyConnection) -> dict[str, np.ndarray]:
    """Every candidate score of every ranked wallet, from the temp table `o` of `load_period`.
    Rows are sorted by wallet address."""
    cols = sorted({c for c, _ in METRICS.values()})
    sums = ", ".join(
        f"coalesce(sum(usd * {c}), 0)::DOUBLE AS us_{c}, "
        f"coalesce(sum(usd) FILTER (WHERE {c} IS NOT NULL), 0)::DOUBLE AS uw_{c}, "
        f"coalesce(sum({c}), 0)::DOUBLE AS os_{c}, count({c})::DOUBLE AS ow_{c}" for c in cols)
    con.execute("CREATE OR REPLACE TEMP TABLE ids AS SELECT taker, "
                "(row_number() OVER (ORDER BY taker) - 1)::INTEGER AS i FROM who")
    wallets = con.execute("SELECT taker FROM ids ORDER BY i").fetchnumpy()["taker"]
    n = len(wallets)
    con.execute(f"""CREATE OR REPLACE TEMP TABLE cell AS
                    SELECT i, market_id, {sums} FROM o JOIN ids USING (taker)
                    GROUP BY i, market_id""")
    owner = np.asarray(con.execute("SELECT i FROM cell ORDER BY i, market_id").fetchnumpy()["i"])
    order_sd = dict(zip(cols, con.execute(
        "SELECT " + ", ".join(f"stddev_pop({c})" for c in cols) + " FROM o").fetchone(),
        strict=True))
    out: dict[str, np.ndarray] = {"wallet": np.asarray(wallets)}
    cache: dict[str, dict] = {}

    def cell(col: str) -> dict:
        if col not in cache:
            cache.clear()
            got = con.execute(f"SELECT us_{col}, uw_{col}, os_{col}, ow_{col} FROM cell "
                              "ORDER BY i, market_id").fetchnumpy()
            cache[col] = {k.split("_", 1)[0]: np.asarray(v) for k, v in got.items()}
        return cache[col]

    for name, (col, how) in sorted(METRICS.items(), key=lambda kv: kv[1][0]):
        c = cell(col)
        if how == "usd":
            sw, w = c["us"], c["uw"]
        elif how == "order":
            sw, w = c["os"], c["ow"]
        else:
            w = (c["ow"] > 0).astype(np.float64)
            sw = np.divide(c["os"], c["ow"], out=np.zeros_like(c["os"]), where=c["ow"] > 0)
        mean, se_cl, g, n_eff = cluster_stats(owner, n, sw, w)
        out[f"{name}_mean"] = mean
        out[f"{name}_shrunk"] = shrunk_mean(mean, se_cl, g, n_eff, float(order_sd[col] or 1.0))
        if name == "raw":
            with np.errstate(divide="ignore", invalid="ignore"):
                out["t"] = np.where(np.isfinite(se_cl) & (se_cl > 0), mean / se_cl, np.nan)
    agg = con.execute("""
        SELECT i, count(mo_6h)::DOUBLE AS n_obs, count(DISTINCT market_id)::DOUBLE AS n_mkts,
               sum(usd) AS usd, avg(side) AS side, avg((side >= 0.9)::INT) AS share_hi,
               avg((side <= 0.1)::INT) AS share_lo,
               avg(e_hit6) FILTER (WHERE mo_6h IS NOT NULL) AS exp_hit,
               sum(usd * e_mo6) FILTER (WHERE mo_6h IS NOT NULL)
                 / sum(usd) FILTER (WHERE mo_6h IS NOT NULL) AS exp_mo
        FROM o JOIN ids USING (taker) GROUP BY i ORDER BY i""").fetchnumpy()
    out.update({k: np.asarray(v, dtype=np.float64) for k, v in agg.items() if k != "i"})
    mt = con.execute("""
        SELECT i, max(usd) / sum(usd) AS top_share FROM
          (SELECT i, market_id, sum(usd) AS usd FROM o JOIN ids USING (taker) GROUP BY 1, 2)
        GROUP BY i ORDER BY i""").fetchnumpy()
    out["top_share"] = np.asarray(mt["top_share"], dtype=np.float64)
    trim = con.execute(f"""
        SELECT i, avg(mo_6h) AS v FROM
          (SELECT i, mo_6h, row_number() OVER (PARTITION BY i ORDER BY mo_6h) AS r,
                  count(*) OVER (PARTITION BY i) AS n
           FROM o JOIN ids USING (taker) WHERE mo_6h IS NOT NULL)
        WHERE r > floor({TRIM} * n) AND r <= n - floor({TRIM} * n)
        GROUP BY i ORDER BY i""").fetchnumpy()
    out["trimmed_mean"] = np.asarray(trim["v"], dtype=np.float64)
    return out


def wallet_outcomes(con: duckdb.DuckDBPyConnection) -> dict[str, np.ndarray]:
    """What each wallet of the later period got, from the temp table `o` of `load_period`."""
    w6 = "sum(usd) FILTER (WHERE mo_6h IS NOT NULL)"
    fw = "sum(usd) FILTER (WHERE follow6 IS NOT NULL)"
    got = con.execute(f"""
        SELECT taker AS wallet,
               sum(usd * mo_6h) / {w6} AS edge,
               sum(usd * e_mo6) FILTER (WHERE mo_6h IS NOT NULL) / {w6} AS edge_price,
               sum(usd * xmo6) / {w6} AS edge_excess,
               coalesce(sum(usd * mo_6h), 0) AS s, coalesce({w6}, 0) AS w,
               avg(hit6) FILTER (WHERE mo_6h IS NOT NULL) AS hit,
               avg(xhit6) FILTER (WHERE mo_6h IS NOT NULL) AS xhit,
               avg(cents6) AS cents, sum(usd * cents6) / {w6} AS cents_usd,
               avg(follow6) AS follow_cents, sum(usd * follow6) / {fw} AS follow_cents_usd,
               avg(follow_logit) AS follow_logit,
               count(follow6) / count(mo_6h)::DOUBLE AS follow_cover
        FROM o GROUP BY taker ORDER BY taker""").fetchnumpy()
    return {k: (np.asarray(v) if k == "wallet" else
                np.ma.filled(np.ma.asarray(v, dtype=np.float64), np.nan))
            for k, v in got.items()}


@dataclass(frozen=True)
class Period:
    path: Path
    window: str
    start: int
    end: int


def period_tables(con, period: Period, outcome: bool, taker_prefix: str = "",
                  min_obs: tuple[int, int] | None = None) -> tuple[dict, dict]:
    info = load_period(con, period.path, period.window, period.start, period.end,
                       min_obs or (MIN_OUTCOME if outcome else MIN_SCORE), taker_prefix)
    return (wallet_outcomes(con) if outcome else wallet_features(con)), info


# ------------------------------------------------------------------------------------------
# Rankings
# ------------------------------------------------------------------------------------------

def pct_rank(x: np.ndarray) -> np.ndarray:
    """Ranks in (0, 1), ties averaged; missing values sit in the middle."""
    x = np.asarray(x, dtype=np.float64)
    ok = np.isfinite(x)
    out = np.full(len(x), 0.5)
    if ok.any():
        out[ok] = (sps.rankdata(x[ok]) - 0.5) / ok.sum()
    return out


def fixed_rankings(f: dict[str, np.ndarray], seed: int = 20261222) -> dict[str, np.ndarray]:
    """The hand-written candidates, higher = better. All from the scoring period only."""
    def blend(*keys):
        return np.mean([pct_rank(f[k]) for k in keys], axis=0)

    return {
        "shrunk_edge": f["raw_shrunk"], "raw_mean": f["raw_mean"], "t_stat": f["t"],
        "hit_rate": f["hit_mean"], "hit_rate_shrunk": f["hit_shrunk"],
        "winsor_shrunk": f["winsor_shrunk"], "equal_order_shrunk": f["order_shrunk"],
        "winsor_order_shrunk": f["winsor_order_shrunk"], "ranked_shrunk": f["ranked_shrunk"],
        "trimmed_mean": f["trimmed_mean"], "equal_market_shrunk": f["market_shrunk"],
        "winsor_market_shrunk": f["winsor_market_shrunk"],
        "price_level_only_hit": f["exp_hit"], "price_level_only_mo": f["exp_mo"],
        "excess_edge_shrunk": f["excess_shrunk"],
        "excess_winsor_shrunk": f["excess_winsor_shrunk"],
        "excess_order_shrunk": f["excess_order_shrunk"],
        "excess_winsor_order_shrunk": f["excess_winsor_order_shrunk"],
        "excess_hit_raw": f["xhit_mean"], "excess_hit_shrunk": f["xhit_shrunk"],
        "excess_hit_market_shrunk": f["xhit_market_shrunk"],
        "excess_winsor_market_shrunk": f["excess_winsor_market_shrunk"],
        "blend_horizons_edge": blend("raw_1h_shrunk", "raw_shrunk", "raw_24h_shrunk"),
        "blend_horizons_hit": blend("hit_1h_shrunk", "hit_shrunk", "hit_24h_shrunk"),
        "blend_horizons_excess_hit": blend("xhit_1h_shrunk", "xhit_shrunk", "xhit_24h_shrunk"),
        "blend_hit_t": blend("hit_shrunk", "t"),
        "blend_hit_edge": blend("hit_shrunk", "raw_shrunk"),
        "cents_shrunk": f["cents_shrunk"], "follow_cents_shrunk": f["follow_shrunk"],
        # its own seed: the one of `align` would tie the draw to the shuffled row order
        "random": np.random.default_rng(seed).random(len(f["wallet"])),
    }


def feature_matrix(f: dict[str, np.ndarray]) -> tuple[np.ndarray, list[str]]:
    """Inputs of the learned ranker: within-period percentile ranks, so that two periods of
    different length or mood give inputs on the same scale."""
    names = sorted(k for k in f if k.endswith(("_shrunk", "_mean"))) + [
        "t", "n_obs", "n_mkts", "usd", "side", "share_hi", "share_lo", "exp_hit", "exp_mo",
        "top_share"]
    return np.column_stack([pct_rank(f[k]) for k in names]), names


def _target(y: np.ndarray, kind: str) -> np.ndarray:
    if kind == "rank":
        return pct_rank(y) - 0.5
    lo, hi = np.quantile(y, [0.02, 0.98])
    return np.clip(y, lo, hi)


LEARNERS: dict[str, tuple[str, str, dict]] = {
    **{f"ridge_a{a}_{t}": ("ridge", t, {"alpha": float(a)})
       for a in (1, 10, 100) for t in ("rank", "clip")},
    **{f"gbm_d{d}_{t}": ("gbm", t, {"max_depth": d})
       for d in (2, 3) for t in ("rank", "clip")},
}


def fit_learner(name: str, x: np.ndarray, y: np.ndarray):
    kind, target, par = LEARNERS[name]
    if kind == "ridge":
        model = Ridge(**par)
    else:
        model = HistGradientBoostingRegressor(
            learning_rate=0.03, max_iter=200, min_samples_leaf=200, early_stopping=False,
            random_state=7, **par)
    return model.fit(x, _target(y, target))


def oof_scores(name: str, x: np.ndarray, y: np.ndarray, folds: int = 5, repeats: int = 3,
               seed: int = 17) -> np.ndarray:
    """Out-of-fold predictions over wallets, averaged over `repeats` splits."""
    rng = np.random.default_rng(seed)
    total = np.zeros(len(y))
    for _ in range(repeats):
        fold = rng.permutation(len(y)) % folds
        for k in range(folds):
            test = fold == k
            total[test] += fit_learner(name, x[~test], y[~test]).predict(x[test])
    return total / repeats


# ------------------------------------------------------------------------------------------
# Measuring a ranking on the later period
# ------------------------------------------------------------------------------------------

def align(f: dict[str, np.ndarray], out: dict[str, np.ndarray], seed: int = 3
          ) -> tuple[dict[str, np.ndarray], dict[str, np.ndarray]]:
    """Wallets present in both periods, in one random order so that ties break by chance."""
    _, i, j = np.intersect1d(f["wallet"].astype(str), out["wallet"].astype(str),
                             assume_unique=True, return_indices=True)
    keep = np.isfinite(out["edge"][j])
    i, j = i[keep], j[keep]
    perm = np.random.default_rng(seed).permutation(len(i))
    return ({k: v[i[perm]] for k, v in f.items()}, {k: v[j[perm]] for k, v in out.items()})


def _mean(v: np.ndarray) -> float:
    v = v[np.isfinite(v)]
    return float(v.mean()) if len(v) else float("nan")


def group_metrics(out: dict[str, np.ndarray], top: np.ndarray) -> dict[str, float]:
    """What the wallets at positions `top` got in the later period (wallets count equally,
    except `pooled_usd_edge`, where every dollar counts equally)."""
    g = {k: v[top] for k, v in out.items() if k != "wallet"}
    m = {
        "edge": _mean(g["edge"]), "edge_price_part": _mean(g["edge_price"]),
        "edge_excess_part": _mean(g["edge_excess"]),
        "share_positive": float((g["edge"] > 0).mean()),
        "share_positive_excess": float((g["edge_excess"] > 0).mean()),
        "pooled_usd_edge": float(g["s"].sum() / g["w"].sum()),
        "hit": _mean(g["hit"]), "excess_hit": _mean(g["xhit"]),
        "cents": _mean(g["cents"]), "cents_usd_weighted": _mean(g["cents_usd"]),
        "follow_logit": _mean(g["follow_logit"]), "follow_cents": _mean(g["follow_cents"]),
        "follow_cents_usd_weighted": _mean(g["follow_cents_usd"]),
        "follow_coverage": _mean(g["follow_cover"]),
    }
    for c in COSTS_CENTS:
        m[f"cents_after_{c}c"] = m["cents"] - c
        m[f"follow_cents_after_{c}c"] = m["follow_cents"] - c
    return m


def ranking_metrics(score: np.ndarray, out: dict[str, np.ndarray], full: bool = True
                    ) -> dict[str, float]:
    """Flat dict: top tenth minus rest (the measure of decision 0016), then each group."""
    n = len(score)
    order = np.argsort(-score, kind="stable")
    k = max(1, int(round(n * 0.1)))
    res: dict[str, float] = {}
    for key in ("edge", "edge_price", "edge_excess"):
        y = out[key]
        res[f"gap_{key}"] = float(y[order[:k]].mean() - y[order[k:]].mean())
    if not full:
        return res
    groups = {"decile": order[:k], **{f"top{t}": order[:min(t, n)] for t in TOP_NS}}
    for name, idx in groups.items():
        res.update({f"{name}.{m}": v for m, v in group_metrics(out, idx).items()})
    return res


def evaluate(scores: dict[str, np.ndarray], out: dict[str, np.ndarray], full: set[str],
             compare: list[tuple[str, str]], n_boot: int = 500, seed: int = 11) -> dict:
    """Point values and 95% bootstrap ranges (resampling wallets; the same resamples for every
    ranking, so the differences in `compare` are paired)."""
    n = len(out["edge"])
    scores = {k: np.nan_to_num(v, nan=-1e18) for k, v in scores.items()}
    point = {k: ranking_metrics(v, out, k in full) for k, v in scores.items()}
    draws = {k: {m: np.empty(n_boot) for m in point[k]} for k in scores}
    base = {m: np.empty(n_boot) for m in group_metrics(out, np.arange(n))}
    rng = np.random.default_rng(seed)
    for b in range(n_boot):
        i = rng.integers(0, n, n)
        boot = {k: v[i] for k, v in out.items() if k != "wallet"}
        for m, v in group_metrics(boot, np.arange(n)).items():
            base[m][b] = v
        for name, sc in scores.items():
            for m, v in ranking_metrics(sc[i], boot, name in full).items():
                draws[name][m][b] = v

    def ci(v):
        return [float(np.nanpercentile(v, 2.5)), float(np.nanpercentile(v, 97.5))]

    res = {"n_wallets": n, "n_boot": n_boot,
           "all_wallets": {m: {"value": v, "ci95": ci(base[m])}
                           for m, v in group_metrics(out, np.arange(n)).items()},
           "rankings": {k: {m: {"value": v, "ci95": ci(draws[k][m])} for m, v in p.items()}
                        for k, p in point.items()},
           "differences": {}}
    for a, b in compare:
        shared = [m for m in point[a] if m in point[b]]
        res["differences"][f"{a} minus {b}"] = {
            m: {"value": point[a][m] - point[b][m], "ci95": ci(draws[a][m] - draws[b][m])}
            for m in shared}
    return res


def diagnose(f: dict[str, np.ndarray], scores: dict[str, np.ndarray]) -> dict:
    """Why one ranking differs from another: who is in each top tenth."""
    n = len(f["wallet"])
    k = max(1, int(round(n * 0.1)))

    def profile(idx):
        return {key: float(np.nanmedian(f[key][idx])) for key in
                ("side", "share_hi", "share_lo", "exp_hit", "hit_mean", "xhit_mean", "usd",
                 "n_obs", "n_mkts", "top_share")}

    rho = sps.spearmanr
    return {
        "all": profile(np.arange(n)),
        "top_decile": {name: profile(np.argsort(-np.nan_to_num(s, nan=-1e18),
                                                kind="stable")[:k])
                       for name, s in scores.items()},
        "spearman_hit_vs_price_level": float(rho(f["hit_mean"], f["exp_hit"]).statistic),
        "spearman_hit_vs_side_price": float(rho(f["hit_mean"], f["side"]).statistic),
        "spearman_excess_hit_vs_side_price": float(rho(f["xhit_mean"], f["side"]).statistic),
    }


# ------------------------------------------------------------------------------------------
# Markouts of a window that has no trade_scores.parquet (the unseen window)
# ------------------------------------------------------------------------------------------

def _orders_and_trades(con, chunk: list[dict]) -> tuple[dict, dict]:
    """Taker orders (grouped exactly as `trades.stages.fetch_orders`, plus the taker) and all
    trades of a chunk of (market, window) pairs, as numpy arrays."""
    con.register("chunk", pa.table({
        "k": pa.array(range(len(chunk)), pa.int32()),
        "market_id": pa.array([r["market_id"] for r in chunk]),
        "win": pa.array([r["win"] for r in chunk]),
    }))
    lo = min(r["market_id"] for r in chunk)
    hi = max(r["market_id"] for r in chunk)
    join = ('FROM chunk c JOIN trades_by_market t ON t.market_id = c.market_id '
            'AND t."window" = c.win WHERE t.market_id BETWEEN ? AND ?')
    o = con.sql(f"""
        SELECT k, taker, block::BIGINT AS block_number, min(ts)::BIGINT AS ts,
               min(log_index)::BIGINT AS log_index, sum(usd_amount) AS usd,
               coalesce(sum(yes_price * token_amount) / nullif(sum(token_amount), 0),
                        avg(yes_price)) AS price,
               any_value(ydir)::TINYINT AS direction
        FROM (SELECT c.k, t.block_number AS block, t.taker, t.timestamp AS ts, t.log_index,
                     t.usd_amount, t.token_amount, t.yes_price, {SQL_YES_DIR} AS ydir {join})
        GROUP BY k, block, taker, ydir
        ORDER BY k, block, log_index""", params=[lo, hi]).to_arrow_table()
    tr = con.execute(f"""
        SELECT c.k, t.timestamp::BIGINT AS ts, t.block_number::BIGINT AS block_number,
               t.yes_price AS price {join}
        ORDER BY c.k, t.block_number, t.log_index""", [lo, hi]).fetchnumpy()
    con.unregister("chunk")
    return o, {k: np.asarray(v) for k, v in tr.items()}


def markouts_for_chunk(con, chunk: list[dict]) -> pa.Table | None:
    """The rows `score-wallets` would write for these markets (`label` empty: no trade model)."""
    o, tr = _orders_and_trades(con, chunk)
    if not o.num_rows:
        return None
    col = {n: o.column(n).to_numpy(zero_copy_only=False) for n in o.column_names if n != "taker"}
    k = col["k"].astype(np.int64)
    t_k = tr["k"].astype(np.int64)
    starts = np.concatenate([[0], np.flatnonzero(np.diff(t_k)) + 1])
    last_ts, first_ts = (np.zeros(len(chunk), dtype=np.int64) for _ in range(2))
    last_ts[t_k[starts]] = np.maximum.reduceat(tr["ts"], starts)
    first_ts[t_k[starts]] = np.minimum.reduceat(tr["ts"], starts)
    won = dict(con.execute(
        "SELECT id, CASE WHEN winner = answer1 THEN 1.0 WHEN winner = answer2 THEN 0.0 END "
        "FROM markets WHERE id IN (SELECT unnest(?))",
        [[r["market_id"] for r in chunk]]).fetchall())
    yes = np.array([np.nan if won.get(r["market_id"]) is None else float(won[r["market_id"]])
                    for r in chunk])
    ends = np.array([config.WINDOW_BOUNDS[r["win"]][1] for r in chunk])
    orders = {
        "k": k, "ts": col["ts"], "block_number": col["block_number"],
        "log_index": col["log_index"], "direction": col["direction"].astype(np.int64),
        # through float32 and back: the recent windows' orders passed through such a file
        "usd": col["usd"].astype(np.float32).astype(np.float64),
        "price": col["price"].astype(np.float32).astype(np.float64), "end": ends[k],
        "taker": o.column("taker"),
        "market_id": pa.array([r["market_id"] for r in chunk]).take(pa.array(k)),
        "window": pa.array([r["win"] for r in chunk]).take(pa.array(k)),
        "label": np.full(o.num_rows, np.nan),
    }
    trades = {"k": t_k, "ts": tr["ts"], "block_number": tr["block_number"], "price": tr["price"]}
    return stages.markout_table(orders, trades, last_ts[k], yes[k], first_ts[k])


def open_warehouse(path: Path, spill: Path, memory: str = "1200MB", threads: int = 4):
    con = connect(spill, memory, threads)
    con.execute(f"ATTACH '{path}' AS w (READ_ONLY)")
    con.execute("USE w")
    return con


def build_markouts(warehouse: Path, window: str, out: Path, spill: Path,
                   chunk_fills: int = 1_000_000, log=print) -> int:
    """Write the order markouts of `window` straight from a warehouse. Refuses to overwrite."""
    if out.exists():
        raise FileExistsError(f"{out} exists; not overwriting")
    con = open_warehouse(warehouse, spill)
    pairs = [p for p in universe(con, MoveParams()) if p["win"] == window]
    chunks = make_chunks(pairs, chunk_fills)
    log(f"{len(pairs):,} markets, {len(chunks)} chunks")
    out.parent.mkdir(parents=True, exist_ok=True)
    tmp = out.with_name(out.name + ".tmp")
    rows = 0
    with pq.ParquetWriter(tmp, stages.MARKOUT_SCHEMA, compression="zstd") as writer:
        for i, chunk in enumerate(chunks, 1):
            table = markouts_for_chunk(con, chunk)
            if table is not None:
                writer.write_table(table, row_group_size=122880)
                rows += table.num_rows
            if i % 10 == 0 or i == len(chunks):
                log(f"  chunk {i}/{len(chunks)}: {rows:,} orders")
    con.close()
    tmp.replace(out)
    return rows
