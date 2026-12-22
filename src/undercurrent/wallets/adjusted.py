"""Wallet edge with the price level taken out, and the luck check run again on what is left.

What: every order's 6 h result minus the average result of all orders of the SAME period at the
same side price (the price of the token the order is long) and the same direction (decision
0018). Per wallet and period: the USD-weighted mean of that difference, its
market-cluster standard error, the shrunk value, the hit rate minus the hit rate expected at its
prices, and the same sign-flip permutation test and Benjamini-Hochberg q-value as the unadjusted
edge. `score-wallets` runs it last; it writes wallet_scores_adjusted.parquet and
eval/traders_adjusted_eval.json and reads order_markouts.parquet (and wallet_scores.parquet, for
the unadjusted q-values the website shows). It changes no other file.

Why: in log-odds the 6 h result drifts with the price alone (favourites creep up), so a wallet can
look skilled only because of what it buys. Subtracting the average order at the same price asks the
fairer question: did this wallet do better than the price it paid would suggest? A simple bucket
average was chosen over a fitted model because it can be explained in one sentence and has no
parameter to tune; the bucket width is varied to show the answer does not depend on it.

The test assumes that with no skill a market's net result is as likely above the baseline as below.
Results at one price are skewed, so that is checked, not assumed: "placebo wallets" keep a real
wallet's markets, sizes and prices but get the result of a random order at the same price. One
failure the placebo cannot show: many prices do not move at all while the AVERAGE order at a price
loses a little, so a wallet in quiet markets beats the average in every market without gaining
anything. The eval file therefore also counts how many passers gained nothing themselves, and how
many passed before AND after ("both"), the set to rely on.

Sums are numpy over arrays that DuckDB has sorted by (wallet, market); the maths is in pure
functions that the tests call directly.
"""

from __future__ import annotations

import json
import shutil
import tempfile
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path

import duckdb
import numpy as np
import pyarrow as pa
import pyarrow.parquet as pq
from scipy import stats as sps

from undercurrent import config
from undercurrent.wallets import scores, stats
from undercurrent.wallets.periods import P2_START, PERIODS, period_start_end
from undercurrent.wallets.stages import ELIGIBLE_M, ELIGIBLE_N

PRICE_EDGES = (0.01, 0.02, 0.05, 0.1, 0.2, 0.3, 0.4, 0.5, 0.6, 0.7, 0.8, 0.9, 0.95, 0.98, 0.99)
OUT_PERIODS = ("p1", "p2", "election_2024", "recent_2026")
MAIN = "ranking"  # the name of PRICE_EDGES in the eval file
BUCKETS: dict[str, np.ndarray] = {
    MAIN: np.array(PRICE_EDGES),
    **{f"{c}c": np.arange(1, round(100 / c)) * (c / 100) for c in (1, 2, 5)},
}
MIN_SCORE, MIN_OUTCOME = (10, 5), (10, 3)  # orders, markets: who is followed into part 2
FDR = 0.1
ABOUT_ZERO = 0.02  # log-odds: a wallet's own average result this close to 0 is "no move"
PRICE_BANDS = (("below 30c", 0.0, 0.3), ("30c to 70c", 0.3, 0.7), ("above 70c", 0.7, 1.01))
PERMS = (2000, 100_000, 2_000_000)


def connect(spill: Path, memory: str = "1200MB", threads: int = 4) -> duckdb.DuckDBPyConnection:
    con = duckdb.connect()
    con.execute(f"SET memory_limit = '{memory}'")
    con.execute(f"SET threads = {threads}")
    spill.mkdir(parents=True, exist_ok=True)
    con.execute(f"SET temp_directory = '{spill}'")
    con.execute("SET max_temp_directory_size = '20GB'")
    con.execute("SET preserve_insertion_order = false")
    return con


@dataclass
class Orders:
    """The orders of one period that have a 6 h result, sorted by (wallet, market)."""

    wallets: np.ndarray  # addresses, sorted
    owner: np.ndarray  # index into `wallets`, non-decreasing
    market: np.ndarray  # market index
    buy_up: np.ndarray  # direction > 0
    side: np.ndarray  # price of the token the order is long
    usd: np.ndarray
    mo: np.ndarray  # 6 h markout


def load_orders(con: duckdb.DuckDBPyConnection, path: Path, window: str, start: int, end: int,
                market_from: int | None = None) -> Orders:
    """Read one period. `market_from` keeps only markets that opened at or after that time."""
    for t in ("a", "w", "m"):
        con.execute(f"DROP TABLE IF EXISTS {t}")
    extra = "" if market_from is None else f" AND mkt_start >= {int(market_from)}"
    con.execute(f"""
        CREATE TEMP TABLE a AS
        SELECT taker, market_id, direction > 0 AS up, usd::DOUBLE AS usd,
               CASE WHEN direction > 0 THEN price::DOUBLE ELSE 1 - price::DOUBLE END AS side,
               mo_6h::DOUBLE AS mo
        FROM read_parquet('{path}')
        WHERE "window" = ? AND ts >= ? AND ts < ? AND mo_6h IS NOT NULL{extra}""",
                [window, start, end])
    for table, col in (("w", "taker"), ("m", "market_id")):
        con.execute(f"""
            CREATE TEMP TABLE {table} AS
            SELECT {col}, (row_number() OVER (ORDER BY {col}) - 1)::INTEGER AS i
            FROM (SELECT DISTINCT {col} FROM a)""")
    wallets = np.asarray(con.execute("SELECT taker FROM w ORDER BY i").fetchnumpy()["taker"])
    got = con.execute("""
        SELECT w.i AS owner, m.i AS market, up, side, usd, mo
        FROM a JOIN w USING (taker) JOIN m USING (market_id)
        ORDER BY owner, market, side, usd, mo""").fetchnumpy()
    for t in ("a", "w", "m"):
        con.execute(f"DROP TABLE {t}")
    return Orders(wallets=wallets, owner=np.asarray(got["owner"], np.int32),
                  market=np.asarray(got["market"], np.int32),
                  buy_up=np.asarray(got["up"], bool), side=np.asarray(got["side"], np.float64),
                  usd=np.asarray(got["usd"], np.float64), mo=np.asarray(got["mo"], np.float64))


def price_cells(side: np.ndarray, buy_up: np.ndarray, edges: np.ndarray) -> np.ndarray:
    """One number per (price bucket, direction)."""
    return (np.searchsorted(edges, side, side="right") * 2 + buy_up).astype(np.int32)


def baseline(values: np.ndarray, cell: np.ndarray, owner: np.ndarray | None = None
             ) -> np.ndarray:
    """For every order, the average value of all orders in its cell. With `owner`, the wallet's
    own orders are left out of its baseline (an order alone in its cell is its own baseline)."""
    n_cells = int(cell.max()) + 1
    total = np.bincount(cell, weights=values, minlength=n_cells)
    count = np.bincount(cell, minlength=n_cells)
    if owner is None:
        return (total / np.maximum(count, 1))[cell]
    uniq, inv = np.unique(owner.astype(np.int64) * n_cells + cell, return_inverse=True)
    k = uniq % n_cells
    rest_n = count[k] - np.bincount(inv)
    rest = (total[k] - np.bincount(inv, weights=values)) / np.maximum(rest_n, 1)
    return np.where(rest_n[inv] > 0, rest[inv], values)


def max_wallet_share(cell: np.ndarray, owner: np.ndarray) -> float:
    """The largest share of any price cell that belongs to one wallet."""
    n_cells = int(cell.max()) + 1
    count = np.bincount(cell, minlength=n_cells)
    uniq, own = np.unique(owner.astype(np.int64) * n_cells + cell, return_counts=True)
    return float((own / count[uniq % n_cells]).max())


def cluster_starts(owner: np.ndarray, market: np.ndarray) -> np.ndarray:
    """First row of every (wallet, market) group of rows sorted by (wallet, market)."""
    change = (owner[1:] != owner[:-1]) | (market[1:] != market[:-1])
    return np.concatenate([[0], np.flatnonzero(change) + 1])


def wallet_sums(owner: np.ndarray, market: np.ndarray, usd: np.ndarray, x: np.ndarray,
                hit: np.ndarray, n_wallets: int
                ) -> tuple[dict[str, np.ndarray], np.ndarray, np.ndarray]:
    """The sums `scores.horizon_stats` needs, from orders sorted by (wallet, market). Also returns
    each cluster's wallet and its sum of usd * x (what the permutation test flips)."""
    starts = cluster_starts(owner, market)
    c_owner = owner[starts]
    c_w = np.add.reduceat(usd, starts)
    c_s = np.add.reduceat(usd * x, starts)

    def by_wallet(weights):
        return np.bincount(owner, weights=weights, minlength=n_wallets)

    w, s = by_wallet(usd), by_wallet(usd * x)
    mean = np.divide(s, w, out=np.zeros_like(s), where=w > 0)
    u = c_s - mean[c_owner] * c_w
    sums = {
        "n6": np.bincount(owner, minlength=n_wallets), "w6": w, "s6": s, "q6": by_wallet(usd * usd),
        "ss6": by_wallet(usd * x * x), "h6": by_wallet(hit),
        "g6": np.bincount(c_owner, minlength=n_wallets),
        "u6": np.bincount(c_owner, weights=u * u, minlength=n_wallets),
    }
    return sums, c_owner, c_s


def test_wallets(c_owner: np.ndarray, c_s: np.ndarray, tested: np.ndarray, seed: int,
                 perms: tuple[int, int, int] = PERMS) -> tuple[np.ndarray, np.ndarray]:
    """Sign-flip p (one-sided) and BH q for the wallets marked `tested`; NaN for the others.
    `c_owner` is non-decreasing, as `wallet_sums` returns it."""
    p = np.full(len(tested), np.nan)
    q = np.full(len(tested), np.nan)
    if not tested.any():
        return p, q
    keep = tested[c_owner]
    sizes = np.bincount(c_owner[keep], minlength=len(tested))[tested]
    offsets = np.concatenate([[0], np.cumsum(sizes)])
    p[tested] = stats.sign_flip_pvalues(c_s[keep], offsets, seed=seed, n_perm=perms[0],
                                        n_perm_refine=perms[1], n_perm_final=perms[2])
    q[tested] = stats.bh_qvalues(p[tested])
    return p, q


@dataclass
class Scored:
    """One period: per-wallet numbers, plus the cluster sums the calibration reuses."""

    f: dict[str, np.ndarray]
    c_owner: np.ndarray
    c_s: np.ndarray


def score(od: Orders, edges: np.ndarray | None, seed: int, leave_out: bool = False,
          test: bool = True, eligible: tuple[int, int] = (ELIGIBLE_N, ELIGIBLE_M),
          perms: tuple[int, int, int] = PERMS) -> Scored:
    """Scores of one period. `edges` = price buckets; None leaves the price in (unadjusted)."""
    n = len(od.wallets)
    hit = (od.mo > 0).astype(np.float64)
    if edges is None:
        base = base_hit = np.zeros(len(od.mo))
    else:
        cell = price_cells(od.side, od.buy_up, edges)
        own = od.owner if leave_out else None
        base, base_hit = baseline(od.mo, cell, own), baseline(hit, cell, own)
    x = od.mo - base
    sums, c_owner, c_s = wallet_sums(od.owner, od.market, od.usd, x, hit - base_hit, n)
    hs = scores.horizon_stats(sums, "6")
    tested = (sums["n6"] >= eligible[0]) & (sums["g6"] >= eligible[1])
    p, q = test_wallets(c_owner, c_s, tested, seed, perms) if test else (
        np.full(n, np.nan), np.full(n, np.nan))
    w = sums["w6"]

    def usd_mean(v):
        return np.divide(np.bincount(od.owner, weights=od.usd * v, minlength=n), w,
                         out=np.full(n, np.nan), where=w > 0)

    def order_mean(v):
        return np.bincount(od.owner, weights=v, minlength=n) / np.maximum(sums["n6"], 1)

    f = {
        "wallet": od.wallets, "n_obs": sums["n6"], "n_mkts": sums["g6"], "usd": w,
        "side": order_mean(od.side), "mo_raw": usd_mean(od.mo), "price_part": usd_mean(base),
        "mo_adj": hs["mean"], "se_adj": hs["se"], "t_adj": hs["t"], "edge_adj": hs["edge"],
        "edge_adj_lo": hs["edge_lo"], "edge_adj_hi": hs["edge_hi"], "hit_raw": order_mean(hit),
        "hit_price": order_mean(base_hit), "hit_adj": hs["hit"], "tested": tested,
        "p_adj": p, "q_adj": q,
    }
    return Scored(f, c_owner, c_s)


# ------------------------------------------------------------------------------------------
# Is the null calibrated?
# ------------------------------------------------------------------------------------------

def placebo_sums(od: Orders, edges: np.ndarray, rng: np.random.Generator, adjust: bool
                 ) -> np.ndarray:
    """Cluster sums of wallets with no skill: every real wallet keeps its markets, order sizes and
    price cells, but in each (market, price cell) all its orders get the result of ONE random order
    of the same cell (one draw, so orders in a market stay together). `adjust` subtracts the
    cell's average first. Clusters are in the order of `wallet_sums`."""
    cell = price_cells(od.side, od.buy_up, edges)
    values = od.mo - baseline(od.mo, cell) if adjust else od.mo
    by_cell = np.argsort(cell, kind="stable")
    count = np.bincount(cell)
    start = np.concatenate([[0], np.cumsum(count)[:-1]])
    n_cells = len(count)
    starts = cluster_starts(od.owner, od.market)
    cluster = np.zeros(len(od.owner), np.int64)
    cluster[starts] = 1
    cluster = np.cumsum(cluster) - 1
    groups, inv = np.unique(cluster * n_cells + cell, return_inverse=True)
    k = groups % n_cells
    draw = values[by_cell[start[k] + (rng.random(len(groups)) * count[k]).astype(np.int64)]]
    group_usd = np.bincount(inv, weights=od.usd)
    return np.bincount(groups // n_cells, weights=group_usd * draw, minlength=len(starts))


def null_rates(p: np.ndarray, q: np.ndarray, side: np.ndarray, tested: np.ndarray) -> dict:
    """How often a test with no skill to find calls a wallet significant, overall and by the
    wallet's average buy price."""
    def rates(m):
        n = int(m.sum())
        return {"n": n, "share_p_lt_0.05": float((p[m] < 0.05).mean()) if n else None,
                "share_p_lt_0.01": float((p[m] < 0.01).mean()) if n else None,
                "n_q_lt_0.1": int((q[m] < FDR).sum())}

    return {**rates(tested), "by_buy_price": [
        {"band": name, **rates(tested & (side >= lo) & (side < hi))}
        for name, lo, hi in PRICE_BANDS]}


def _average(runs: list[dict]) -> dict:
    """Mean of several `null_rates` results (same wallets, different draws)."""
    out: dict = {}
    for k, v in runs[0].items():
        if k == "by_buy_price":
            out[k] = [_average([r[k][i] for r in runs]) for i in range(len(v))]
        elif isinstance(v, str) or v is None:
            out[k] = v
        else:
            out[k] = float(np.mean([r[k] for r in runs]))
    return out


def calibration(od: Orders, main: Scored, seed: int, draws: int = 3,
                perms: tuple[int, int, int] = PERMS) -> dict:
    """Three checks on one period: real adjusted results with random signs (checks the machinery),
    placebo wallets with the adjusted test, and placebo wallets with the UNADJUSTED test (how many
    pass on price alone)."""
    f = main.f
    rng = np.random.default_rng(seed)
    side, tested = f["side"], f["tested"]

    def run(c_s, i):
        p, q = test_wallets(main.c_owner, c_s, tested, seed + i, perms)
        return null_rates(p, q, side, tested)

    flipped = [run(main.c_s * rng.choice([-1.0, 1.0], len(main.c_s)), i) for i in range(draws)]
    edges = BUCKETS[MAIN]
    return {
        "draws": draws,
        "random_signs": _average(flipped),
        "placebo_adjusted": _average([run(placebo_sums(od, edges, rng, True), i)
                                      for i in range(draws)]),
        "placebo_unadjusted": _average([run(placebo_sums(od, edges, rng, False), i)
                                        for i in range(draws)]),
    }


# ------------------------------------------------------------------------------------------
# Comparing before and after
# ------------------------------------------------------------------------------------------

def align(a: np.ndarray, b: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
    """Positions of the wallets present in both (sorted, unique) address arrays."""
    _, i, j = np.intersect1d(a.astype(str), b.astype(str), assume_unique=True,
                             return_indices=True)
    return i, j


def passed_counts(tested: np.ndarray, q_raw: np.ndarray, q_adj: np.ndarray, p_raw: np.ndarray,
                  p_adj: np.ndarray, own: np.ndarray) -> dict:
    """How many pass before and after; `own` is each wallet's unadjusted average result."""
    raw, adj = tested & (q_raw < FDR), tested & (q_adj < FDR)
    return {
        "tested": int(tested.sum()),
        "before": {"q_lt_0.1": int(raw.sum()), "p_lt_0.05": int((p_raw[tested] < 0.05).sum())},
        "after": {"q_lt_0.1": int(adj.sum()), "p_lt_0.05": int((p_adj[tested] < 0.05).sum())},
        "both": int((raw & adj).sum()), "only_before": int((raw & ~adj).sum()),
        "only_after": int((adj & ~raw).sum()),
        "after_and_gained": int((adj & (own > 0)).sum()),
        "after_result_about_zero": int((adj & (np.abs(own) < ABOUT_ZERO)).sum()),
    }


def _groups(tested: np.ndarray, q_raw: np.ndarray, q_adj: np.ndarray) -> dict[str, np.ndarray]:
    raw, adj = q_raw < FDR, q_adj < FDR
    return {"all_tested": tested, "before": tested & raw, "after": tested & adj,
            "both": tested & raw & adj, "only_before": tested & raw & ~adj,
            "only_after": tested & adj & ~raw}


def profile(f: dict[str, np.ndarray], mask: np.ndarray) -> dict:
    """What a group of wallets typically buys and gets (medians over wallets)."""
    def med(v):
        v = v[mask]
        v = v[np.isfinite(v)]
        return float(np.median(v)) if len(v) else None

    n = int(mask.sum())
    return {
        "n": n, "median_buy_price": med(f["side"]),
        "share_buying_above_70c": float((f["side"][mask] > 0.7).mean()) if n else None,
        "share_buying_below_30c": float((f["side"][mask] < 0.3).mean()) if n else None,
        "share_gained": float((f["mo_raw"][mask] > 0).mean()) if n else None,
        "share_result_about_zero": float((np.abs(f["mo_raw"][mask]) < ABOUT_ZERO).mean())
        if n else None,
        "median_hit": med(f["hit_raw"]), "median_hit_expected_at_price": med(f["hit_price"]),
        "median_markout": med(f["mo_raw"]), "median_price_part": med(f["price_part"]),
        "median_markout_adjusted": med(f["mo_adj"]), "median_usd": med(f["usd"]),
    }


def _share(v: np.ndarray, rng: np.random.Generator, n_boot: int = 1000) -> dict:
    """Share above zero with a 95% range (resampling wallets)."""
    if not len(v):
        return {"value": None, "ci95": None}
    k, n = int((v > 0).sum()), len(v)
    boot = rng.binomial(n, k / n, n_boot) / n  # the bootstrap of a share, without the loop
    return {"value": k / n, "ci95": [float(np.percentile(boot, 2.5)),
                                     float(np.percentile(boot, 97.5))]}


def persistence(p1: dict[str, np.ndarray], p2: dict[str, np.ndarray], q_raw: np.ndarray,
                min_later: tuple[int, int] = MIN_OUTCOME, seed: int = 5) -> dict:
    """Of the wallets that passed in part 1 and traded on in part 2, how many stayed positive
    there, with the price in and with it taken out. `q_raw` is aligned with `p1`."""
    i, j = align(p1["wallet"], p2["wallet"])
    ok = ((p1["n_obs"][i] >= MIN_SCORE[0]) & (p1["n_mkts"][i] >= MIN_SCORE[1])
          & (p2["n_obs"][j] >= min_later[0]) & (p2["n_mkts"][j] >= min_later[1]))
    i, j = i[ok], j[ok]
    raw, adj, price = p2["mo_raw"][j], p2["mo_adj"][j], p2["price_part"][j]
    q1, qa1 = q_raw[i], p1["q_adj"][i]
    rng = np.random.default_rng(seed)
    groups = _groups(np.ones(len(i), bool), q1, qa1)
    out = {"n_wallets": int(len(i)), "groups": {}}
    for name, m in groups.items():
        n = int(m.sum())
        out["groups"]["all" if name == "all_tested" else name] = {
            "n": n,
            "positive_before": _share(raw[m], rng), "positive_after": _share(adj[m], rng),
            "positive_price_part_only": _share(price[m], rng),
            "mean_before": float(raw[m].mean()) if n else None,
            "mean_after": float(adj[m].mean()) if n else None,
            "mean_price_part": float(price[m].mean()) if n else None,
        }
    return out


# ------------------------------------------------------------------------------------------
# The command
# ------------------------------------------------------------------------------------------

PARQUET_FLOATS = ("usd", "side", "mo_raw", "price_part", "mo_adj", "se_adj", "t_adj", "edge_adj",
                  "edge_adj_lo", "edge_adj_hi", "hit_raw", "hit_price", "hit_adj", "p_adj",
                  "q_adj")


def period_table(period: str, f: dict[str, np.ndarray]) -> pa.Table:
    n = len(f["wallet"])
    cols = {"wallet": pa.array(f["wallet"].astype(str).tolist(), pa.string()),
            "period": pa.array([period] * n, pa.string()),
            "n_obs": pa.array(f["n_obs"], pa.int64()),
            "n_mkts": pa.array(f["n_mkts"], pa.int64()),
            "tested": pa.array(f["tested"], pa.bool_())}
    for name in PARQUET_FLOATS:
        a = f[name].astype(np.float64)
        cols[name] = pa.array(a, pa.float64(), mask=np.isnan(a))
    return pa.table(cols)


def stored_unadjusted(path: Path, period: str, wallets: np.ndarray
                      ) -> tuple[np.ndarray, np.ndarray] | None:
    """(q, p) of wallet_scores.parquet aligned with `wallets`, so "before" is what the website
    shows. None when the file is missing or has no rows for this period."""
    if not path.exists():
        return None
    con = duckdb.connect()
    got = con.execute("SELECT wallet, q_value, p_perm FROM read_parquet(?) WHERE period = ? "
                      "ORDER BY wallet", [str(path), period]).fetchnumpy()
    con.close()
    if not len(got["wallet"]):
        return None
    i, j = align(wallets, np.asarray(got["wallet"]))
    out = []
    for key in ("q_value", "p_perm"):
        v = np.full(len(wallets), np.nan)
        v[i] = np.ma.filled(np.ma.asarray(got[key], np.float64), np.nan)[j]
        out.append(v)
    return out[0], out[1]


def _bounds(period: str) -> tuple[str, int, int]:
    window = "election_2024" if period == "election_2024" else "recent_2026"
    return window, *period_start_end(period)


def score_wallets_adjusted(out_dir: Path | None = None, checks: bool = True,
                           eligible: tuple[int, int] = (ELIGIBLE_N, ELIGIBLE_M),
                           perms: tuple[int, int, int] = PERMS, log=print) -> dict:
    """Score every period, compare with the unadjusted edge, and write the two files to
    `out_dir` (default: the derived folder). `checks=False` skips calibration and sensitivity."""
    om = config.table_path("order_markouts")
    if not om.exists():
        raise SystemExit(f"{om} is missing; run score-wallets first")
    out_dir = out_dir or config.derived_dir()
    (out_dir / "eval").mkdir(parents=True, exist_ok=True)
    spill = Path(tempfile.mkdtemp(prefix="spill-adjusted-", dir=out_dir))
    con = connect(spill, "1000MB", 4)
    edges = BUCKETS[MAIN]
    variants = [k for k in BUCKETS if k != MAIN] + ["leave_one_out"] if checks else []

    res: dict = {"generated_at": datetime.now(UTC).isoformat(timespec="seconds"), "periods": {}}
    tables, mains, raw_q = [], {}, {}
    alt: dict[str, dict[str, dict]] = {v: {} for v in variants}
    for period in OUT_PERIODS:
        seed = scores.BASE_SEED + PERIODS.index(period)
        od = load_orders(con, om, *_bounds(period))
        main = score(od, edges, seed, eligible=eligible, perms=perms)
        f = main.f
        stored = stored_unadjusted(config.table_path("wallet_scores"), period, od.wallets)
        source = "wallet_scores.parquet"
        if stored is None:
            unadj = score(od, None, seed, eligible=eligible, perms=perms)
            stored, source = (unadj.f["q_adj"], unadj.f["p_adj"]), "recomputed"
        q_raw, p_raw = stored
        cell = price_cells(od.side, od.buy_up, edges)
        res["periods"][period] = {
            "wallets": int(len(od.wallets)), "orders": int(len(od.mo)),
            "share_orders_no_move": float((od.mo == 0).mean()),
            "average_markout": float(od.mo.mean()),
            "unadjusted_from": source,
            **passed_counts(f["tested"], q_raw, f["q_adj"], p_raw, f["p_adj"], f["mo_raw"]),
            "profiles": {k: profile(f, m) for k, m in
                         _groups(f["tested"], q_raw, f["q_adj"]).items()},
            "max_wallet_share_of_a_price_cell": max_wallet_share(cell, od.owner),
        }
        mains[period], raw_q[period] = f, q_raw
        tables.append(period_table(period, f))
        log(f"  {period}: {len(od.wallets):,} wallets, {int(f['tested'].sum()):,} tested; "
            f"q < 0.1 before {res['periods'][period]['before']['q_lt_0.1']:,}, after "
            f"{res['periods'][period]['after']['q_lt_0.1']:,}")
        if checks and period in ("p1", "p2", "election_2024"):
            res.setdefault("calibration", {})[period] = calibration(od, main, seed, perms=perms)
            log(f"  {period}: calibration done")
        if checks and period in ("p1", "p2"):
            for v in variants:
                got = score(od, edges if v == "leave_one_out" else BUCKETS[v], seed,
                            leave_out=v == "leave_one_out", test=period == "p1",
                            eligible=eligible, perms=perms)
                alt[v][period] = got.f
            log(f"  {period}: bucket widths and leave-one-out done")
        del od, main

    res["persistence"] = persistence(mains["p1"], mains["p2"], raw_q["p1"])
    # the same question on markets that opened after part 1, so no market is shared
    od = load_orders(con, om, *_bounds("p2_new"), market_from=P2_START)
    res["persistence_new_markets"] = None
    if len(od.mo):
        new = score(od, edges, 0, test=False, eligible=eligible)
        res["persistence_new_markets"] = persistence(mains["p1"], new.f, raw_q["p1"],
                                                     min_later=(5, 2))
    con.close()
    shutil.rmtree(spill, ignore_errors=True)

    if variants:
        base_sig = mains["p1"]["q_adj"] < FDR
        base_pass = res["persistence"]["groups"]
        before_sig = raw_q["p1"] < FDR
        res["sensitivity"] = {MAIN: {
            "p1_q_lt_0.1": int(base_sig.sum()), "shared_with_main": int(base_sig.sum()),
            "p1_both": int((base_sig & before_sig).sum()),
            "rank_correlation_with_main": 1.0, "n_passed_and_active": base_pass["after"]["n"],
            "passed_positive_p2": base_pass["after"]["positive_after"]["value"],
            "all_positive_p2": base_pass["all"]["positive_after"]["value"]}}
        for v in variants:
            a1, a2 = alt[v]["p1"], alt[v]["p2"]
            sig = a1["q_adj"] < FDR
            got = persistence(a1, a2, raw_q["p1"])["groups"]
            t = mains["p1"]["tested"]
            res["sensitivity"][v] = {
                "p1_q_lt_0.1": int(sig.sum()), "shared_with_main": int((sig & base_sig).sum()),
                "p1_both": int((sig & before_sig).sum()),
                "rank_correlation_with_main": float(
                    sps.spearmanr(mains["p1"]["edge_adj"][t], a1["edge_adj"][t]).statistic),
                "n_passed_and_active": got["after"]["n"],
                "passed_positive_p2": got["after"]["positive_after"]["value"],
                "all_positive_p2": got["all"]["positive_after"]["value"]}

    res["params"] = {
        "horizon_h": 6, "tested_min_orders": eligible[0], "tested_min_markets": eligible[1],
        "fdr_level": FDR, "price_bucket_edges": list(PRICE_EDGES),
        "baseline": "average 6 h markout of all orders of the same period in the same price "
                    "bucket and direction",
        "followed_to_part_2": {"part_1_orders_markets": list(MIN_SCORE),
                               "part_2_orders_markets": list(MIN_OUTCOME)},
        "permutations": list(perms),
    }
    table = pa.concat_tables(tables)
    out = out_dir / "wallet_scores_adjusted.parquet"
    pq.write_table(table.sort_by([("wallet", "ascending"), ("period", "ascending")]),
                   f"{out}.tmp", compression="zstd")
    Path(f"{out}.tmp").replace(out)
    ev = out_dir / "eval" / "traders_adjusted_eval.json"
    Path(f"{ev}.tmp").write_text(json.dumps(res, indent=1))
    Path(f"{ev}.tmp").replace(ev)
    log(f"  wrote {out} ({table.num_rows:,} rows) and {ev}")
    return res
