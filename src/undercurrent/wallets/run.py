"""Run the trader pipeline: `undercurrent score-wallets`.

What: (1) markouts for every order of trade_scores.parquet, (2) per-wallet sums by period,
(3) one scan of the raw fills for maker share and first appearance, (4) edge statistics: shrunk
mean, cluster-robust t, sign-flip p and BH q, (5) the unusual-trader Isolation Forest and its
reasons, (6) the persistence evaluation. Writes order_markouts.parquet, wallet_scores.parquet,
eval/traders_eval.json and models/wallet_models.joblib under data/derived/.

Why chunked like the move and trade jobs: 32M orders and 147M fills do not fit comfortably in 15 GB
next to other work, so every stage is a bounded job (market chunks, wallet-address buckets) run by
up to 3 worker processes with a DuckDB memory limit and a spill cap each. Everything is computed,
none of it sampled. `--limit-markets` runs write to data/derived/dev/ so a trial run can never
replace the real outputs.
"""

from __future__ import annotations

import json
import shutil
import time
from datetime import UTC, datetime
from pathlib import Path

import duckdb
import joblib
import numpy as np
import pyarrow as pa
import pyarrow.parquet as pq

from undercurrent import config
from undercurrent.moves.core import MoveParams
from undercurrent.moves.run import PeakMemory, make_chunks, open_reader, universe
from undercurrent.trades.run import _peak_self, _run_all, check_free_disk
from undercurrent.wallets import evaluate, scores, stages
from undercurrent.wallets.periods import P1_END, P2_START, PERIOD_LABELS, PERIODS
from undercurrent.wallets.stages import ELIGIBLE_M, ELIGIBLE_N

MAX_WORKERS = 3
WORKER_MEMORY = "1GB"
CHUNK_FILLS = 1_500_000  # fills per markout chunk (bounds the arrays a worker holds)
PRIMARY_H = scores.PRIMARY
SQL_SUMS = [f"{k}{h}" for h in scores.HORIZONS for k in ("n", "w", "s", "q", "ss", "h", "g", "u")]


class Paths:
    """Output locations. Trial runs (`limit_markets`) go to derived/dev so they never overwrite."""

    def __init__(self, dev: bool):
        base = config.derived_dir() / ("dev" if dev else "")
        self.base = base
        self.markouts = base / "order_markouts.parquet"
        self.scores = base / "wallet_scores.parquet"
        self.eval = base / "eval" / "traders_eval.json"
        self.models = base / "models" / "wallet_models.joblib"
        self.work = config.derived_dir() / ("dev" if dev else "") / "wallet_work"


# ------------------------------------------------------------------------------------------
# Assembly
# ------------------------------------------------------------------------------------------

def _read_columns(files: list[Path]) -> dict[str, np.ndarray]:
    t = pa.concat_tables([pq.read_table(f) for f in files])
    return {n: t.column(n).to_numpy(zero_copy_only=False) for n in t.column_names}


def _wide_fills(fills_path: Path) -> dict[str, np.ndarray]:
    """One row per wallet: first_seen and maker USD in each base period (0 when none)."""
    con = duckdb.connect()
    cols = ["w", "first_seen"] + [f"mk_{p}" for p in ("p1", "gap", "p2", "election_2024")]
    sql = "SELECT w, min(first_seen)::BIGINT AS first_seen, " + ", ".join(
        f"coalesce(sum(maker_usd) FILTER (WHERE per = '{p}'), 0) AS mk_{p}"
        for p in ("p1", "gap", "p2", "election_2024")
    ) + f" FROM read_parquet('{fills_path}') GROUP BY w ORDER BY w"
    out = con.execute(sql).fetchnumpy()
    con.close()
    return {c: np.asarray(out[c]) for c in cols}


def assemble(work: Path, fills_path: Path, log, n_perm: int = 2000,
             n_perm_refine: int = 100_000, n_perm_final: int = 2_000_000,
             eligible: tuple[int, int] = (ELIGIBLE_N, ELIGIBLE_M),
             ) -> tuple[dict[str, dict], dict]:
    """Wallet-period score columns for every period, plus the fitted models and priors."""
    wal = _read_columns(sorted(work.glob("wal-*.parquet")))
    cells_all = _read_columns(sorted(work.glob("cells-*.parquet")))
    fills = _wide_fills(fills_path)
    pos = np.searchsorted(fills["w"], wal["taker"])
    pos = np.minimum(pos, len(fills["w"]) - 1)
    if not (fills["w"][pos] == wal["taker"]).all():
        raise RuntimeError("wallets missing from the fills scan")
    first_seen = fills["first_seen"][pos].astype(np.int64)
    mk = {p: fills[f"mk_{p}"][pos] for p in ("p1", "gap", "p2", "election_2024")}
    maker_usd = {"p1": mk["p1"], "p2": mk["p2"], "election_2024": mk["election_2024"],
                 "p2_new": np.full(len(mk["p2"]), np.nan),  # not split by market age
                 "recent_2026": mk["p1"] + mk["gap"] + mk["p2"]}
    per_col = wal["per"]
    out: dict[str, dict] = {}
    priors: dict[str, dict] = {}
    for period in PERIODS:
        m = per_col == period
        c = {k: v[m] for k, v in wal.items()}
        cm = cells_all["per"] == period
        cells = (cells_all["taker"][cm], cells_all["s6"][cm])
        t0 = time.time()
        res = scores.period_scores(c, cells, period, n_perm, n_perm_refine,
                                   eligible[0], eligible[1], n_perm_final)
        priors[period] = res.pop("_prior")
        fs = first_seen[m]
        f: dict = dict(res)
        f.update(
            wallet=c["taker"], n_orders=c["n_orders"], n_markets=c["n_markets"], usd=c["usd"],
            hhi=c["hhi"], top_share=c["top_share"], first_ts=c["first_ts"],
            last_ts=c["last_ts"], first_seen_ts=fs,
            age_days=(c["last_ts"] - fs) / 86400.0,
            first_order_usd=c["first_order_usd"],
            fresh=scores.is_fresh(fs, c["first_order_ts"], period),
            pre_move_share=scores._nan_div(c["pre_usd"], c["lab_usd"]),
            maker_share=scores._nan_div(maker_usd[period][m], maker_usd[period][m] + c["usd"]),
        )
        out[period] = f
        log(f"  period {period}: {len(c['taker']):,} wallets, {int(f['eligible'].sum()):,} "
            f"tested, {int((f['q_value'] < 0.1).sum()):,} with q < 0.1; "
            f"{time.time() - t0:.0f} s")
    thr = scores.fresh_threshold(out["p1"]["first_order_usd"], out["p1"]["fresh"])
    for f in out.values():
        f["fresh_big_first"] = f["fresh"] & (f["first_order_usd"] >= thr)
    # unusual-trader model: fitted on p1 only
    p1 = out["p1"]
    x1 = scores.anomaly_matrix(p1)
    enough = p1["n_orders"] >= scores.MIN_ANOMALY_ORDERS
    scaler, forest, ref = scores.fit_anomaly(x1[enough])
    book = scores.ReasonBook(scores.reason_reference(
        {k: v[enough] for k, v in p1.items() if isinstance(v, np.ndarray)}))
    for f in out.values():
        ok = f["n_orders"] >= scores.MIN_ANOMALY_ORDERS
        s = np.full(len(ok), np.nan)
        pct = np.full(len(ok), np.nan)
        if ok.any():
            s[ok], pct[ok] = scores.anomaly_scores(scaler, forest, ref, scores.anomaly_matrix(
                {k: v[ok] for k, v in f.items() if isinstance(v, np.ndarray)}))
        f["anom_score"], f["anom_pct"] = s, pct
        f["reasons"] = scores.build_reasons(f, book)
    models = {"scaler": scaler, "forest": forest, "p1_score_ref": ref, "fresh_big_threshold": thr,
              "reason_reference": book.ref, "features": scores.ANOMALY_FEATURES,
              "if_params": scores.IF_PARAMS, "priors": priors}
    return out, models


SCORE_COLUMNS: list[tuple[str, pa.DataType]] = [
    ("n_orders", pa.int64()), ("n_markets", pa.int64()), ("usd", pa.float64()),
    ("first_ts", pa.int64()), ("last_ts", pa.int64()), ("first_seen_ts", pa.int64()),
    ("age_days", pa.float64()), ("first_order_usd", pa.float64()), ("fresh", pa.bool_()),
    ("fresh_big_first", pa.bool_()), ("hhi", pa.float64()), ("top_share", pa.float64()),
    ("pre_move_share", pa.float64()), ("maker_share", pa.float64()),
    *[(name, pa.float64()) for h in scores.HORIZONS
      for name in (f"mo_{h}h", f"se_{h}h", f"t_{h}h", f"edge_{h}h", f"edge_{h}h_lo",
                   f"edge_{h}h_hi", f"hit_{h}h")],
    *[(f"{k}_{h}h", pa.int64()) for h in scores.HORIZONS for k in ("n_obs", "n_mkts")],
    ("roi_res", pa.float64()), ("n_roi", pa.int64()), ("eligible", pa.bool_()),
    ("p_perm", pa.float64()), ("q_value", pa.float64()),
    ("anom_score", pa.float64()), ("anom_pct", pa.float64()),
]


def scores_table(out: dict[str, dict]) -> pa.Table:
    parts = []
    for period in PERIODS:
        f = out[period]
        n = len(f["wallet"])
        cols = {"wallet": pa.array(f["wallet"].astype(str).tolist(), pa.string()),
                "period": pa.array([period] * n, pa.string())}
        for name, typ in SCORE_COLUMNS:
            a = np.asarray(f[name])
            if pa.types.is_floating(typ):
                a = a.astype(np.float64)
                cols[name] = pa.array(a, typ, mask=np.isnan(a))
            else:
                cols[name] = pa.array(a, typ)
        cols["reasons"] = pa.array(f["reasons"], pa.list_(pa.string()))
        parts.append(pa.table(cols))
    order = ["wallet", "period"]
    t = pa.concat_tables(parts)
    return t.select(order + [c for c in t.column_names if c not in order])


# ------------------------------------------------------------------------------------------
# Evaluation file
# ------------------------------------------------------------------------------------------

def markout_summary(om_path: Path, memory: str = "2GB") -> dict:
    """Descriptive numbers about the markouts: how many are observed, USD-weighted means by
    window and direction, and the trade anomaly link (do pre-move-labelled orders have higher
    markouts?)."""
    con = duckdb.connect()
    con.execute(f"SET memory_limit = '{memory}'")
    con.execute("SET threads = 3")
    src = f"read_parquet('{om_path}')"
    agg = ", ".join(f"""count({c}) AS n_{c}, sum(usd * {c}) FILTER (WHERE {c} IS NOT NULL) /
                        sum(usd) FILTER (WHERE {c} IS NOT NULL) AS m_{c}"""
                    for c in ("mo_5m", "mo_1h", "mo_6h", "mo_24h"))

    def q(group: str) -> list[dict]:
        r = con.execute(f"SELECT {group} AS g, count(*) AS n_orders, sum(usd) AS usd, "
                        f"count(res_ret) AS n_res, {agg} FROM {src} GROUP BY 1 ORDER BY 1")
        names = [d[0] for d in r.description]
        return [dict(zip(names, row, strict=True)) for row in r.fetchall()]

    out = {
        "by_window": q('"window"'),
        "by_direction": q("direction"),
        "by_premove_label": q("coalesce(label::VARCHAR, 'undefined')"),
        "resolution_return": con.execute(
            f"SELECT sum(usd * res_ret) / sum(usd) FILTER (WHERE res_ret IS NOT NULL) "
            f"FROM {src}").fetchone()[0],
    }
    con.close()
    return out


def _wallet_row(f: dict, i: int) -> dict:
    keys = ["n_orders", "n_markets", "usd", "mo_6h", "edge_6h", "edge_6h_lo", "edge_6h_hi",
            "t_6h", "p_perm", "q_value", "hit_6h", "roi_res", "hhi", "top_share",
            "pre_move_share", "maker_share", "anom_pct", "age_days", "first_order_usd"]
    row = {"wallet": str(f["wallet"][i])}
    for k in keys:
        v = f[k][i]
        row[k] = None if (isinstance(v, float | np.floating) and not np.isfinite(v)) else (
            float(v) if isinstance(v, np.floating | np.integer) else v)
    row["reasons"] = list(f["reasons"][i])
    return row


def case_studies(out: dict[str, dict]) -> dict:
    p1, p2, el = out["p1"], out["p2"], out["election_2024"]
    elig = np.flatnonzero(p1["eligible"])
    top = elig[np.argsort(-p1["edge_6h"][elig], kind="stable")[:10]]
    pos2 = {w: i for i, w in enumerate(p2["wallet"])}
    top_rows = []
    for i in top:
        r = _wallet_row(p1, i)
        j = pos2.get(p1["wallet"][i])
        r["p2_mo_6h"] = None if j is None or not np.isfinite(p2["mo_6h"][j]) else float(
            p2["mo_6h"][j])
        r["p2_n_orders"] = None if j is None else int(p2["n_orders"][j])
        top_rows.append(r)
    ok = np.flatnonzero(np.isfinite(el["anom_pct"]) & (el["n_orders"] >= 10))
    unusual = ok[np.argsort(-el["anom_score"][ok], kind="stable")[:10]]
    return {"top_edge_p1": top_rows, "most_unusual_election_2024": [
        _wallet_row(el, i) for i in unusual]}


def align_periods(p1: dict, p2: dict) -> tuple[dict, dict]:
    """Arrays of the wallets present in both periods, in the same order."""
    order1 = np.argsort(p1["wallet"])
    w1 = p1["wallet"][order1]
    pos = np.searchsorted(w1, p2["wallet"])
    pos = np.minimum(pos, len(w1) - 1)
    in1 = w1[pos] == p2["wallet"]
    i2 = np.flatnonzero(in1)
    i1 = order1[pos[in1]]
    a = {k: v[i1] for k, v in p1.items() if isinstance(v, np.ndarray) and len(v) == len(
        p1["wallet"])}
    b = {k: v[i2] for k, v in p2.items() if isinstance(v, np.ndarray) and len(v) == len(
        p2["wallet"])}
    return a, b


def build_eval(out: dict[str, dict], models: dict, summary: dict, om_path: Path,
               n_boot: int = 500, eligible: tuple[int, int] = (ELIGIBLE_N, ELIGIBLE_M)) -> dict:
    a, b = align_periods(out["p1"], out["p2"])
    per = {}
    for h in scores.HORIZONS:
        per[f"{h}h"] = evaluate.persistence(a, b, horizon=h, n_boot=n_boot)
    an, bn = align_periods(out["p1"], out["p2_new"])
    new_markets = evaluate.persistence(an, bn, horizon=PRIMARY_H, min_p2=(5, 2), n_boot=n_boot)
    core = evaluate.persistence(a, b, horizon=PRIMARY_H, min_p1=eligible,
                                min_p2=(10, 3), n_boot=n_boot)
    counts = {}
    for period in PERIODS:
        f = out[period]
        q = f["q_value"]
        counts[period] = {
            "wallets": int(len(f["wallet"])), "tested": int(f["eligible"].sum()),
            "q_lt_0.1": int((q < 0.1).sum()), "q_lt_0.05": int((q < 0.05).sum()),
            "p_lt_0.05_uncorrected": int((f["p_perm"] < 0.05).sum()),
            "expected_false_positives_at_p_0.05": round(0.05 * int(f["eligible"].sum()), 1),
            "t_gt_2_uncorrected": int((f["t_6h"][f["eligible"]] > 2).sum()),
        }
    return {
        "generated_at": datetime.now(UTC).isoformat(timespec="seconds"),
        "params": {
            "primary_horizon_h": int(PRIMARY_H), "horizons_h": [1, 6, 24],
            "markout": "direction * (logit(p_t+h) - logit(p_fill)), p clipped to [0.01, 0.99]",
            "tested_min_orders": eligible[0], "tested_min_markets": eligible[1],
            "prior_min_orders_markets": [scores.PRIOR_MIN_ORDERS, scores.PRIOR_MIN_MARKETS],
            "permutations": {"stage1": 2000, "refined": 100_000, "refine_below_p": 0.01,
                             "final": 2_000_000, "final_below_p": 1e-4,
                             "smallest_reportable_p": 1 / 2_000_001},
            "p1_resolution_cutoff": "res_ts < " + _iso(P1_END) + " UTC (market's last trade "
                                    "before p1 ended); applies to hold-to-resolution ROI",
            "fdr_level": 0.1, "bootstrap_resamples": n_boot,
            "anomaly_model": {"IsolationForest": scores.IF_PARAMS,
                              "features": scores.ANOMALY_FEATURES, "fitted_on": "p1"},
        },
        "periods": {p: {"label": PERIOD_LABELS[p], "start_utc": _iso(config_start(p)),
                        "end_utc": _iso(config_end(p))} for p in PERIODS}
                   | {"embargo": {"from_utc": _iso(P1_END), "to_utc": _iso(P2_START)}},
        "counts": counts, "priors": models["priors"],
        "markout_summary": markout_summary(om_path),
        "persistence": {"primary_broad": per[f"{PRIMARY_H}h"], "primary_core": core,
                        "new_markets_only": new_markets,
                        "by_horizon": per},
        "case_studies": case_studies(out),
        "run": summary,
    }


def config_start(p: str) -> int:
    from undercurrent.wallets.periods import period_start_end
    return period_start_end(p)[0]


def config_end(p: str) -> int:
    from undercurrent.wallets.periods import period_start_end
    return period_start_end(p)[1]


def _iso(ts: int) -> str:
    return datetime.fromtimestamp(ts, UTC).strftime("%Y-%m-%d %H:%M")


# ------------------------------------------------------------------------------------------
# Orchestration
# ------------------------------------------------------------------------------------------

def score_wallets(limit_markets: int | None = None, workers: int = 3, keep_work: bool = False,
                  skip_eval: bool = False, n_perm: int = 2000, n_perm_refine: int = 100_000,
                  n_perm_final: int = 2_000_000, n_boot: int = 500, prm: MoveParams | None = None,
                  eligible: tuple[int, int] = (ELIGIBLE_N, ELIGIBLE_M), log=print) -> dict:
    prm = prm or MoveParams()
    workers = max(1, min(workers, MAX_WORKERS))
    scores_path = config.trade_scores_path()
    if not scores_path.exists():
        raise RuntimeError(f"{scores_path} not found. Run `undercurrent score-trades` first.")
    paths = Paths(dev=bool(limit_markets))
    paths.base.mkdir(parents=True, exist_ok=True)
    check_free_disk(paths.base)
    shutil.rmtree(paths.work, ignore_errors=True)
    (paths.work / "spill").mkdir(parents=True)
    spill = paths.work / "spill"
    t0 = time.time()
    timings: dict[str, float] = {}
    peaks: dict[str, float] = {}  # running maximum of tree RSS (MB) after each stage
    try:
        con = open_reader()
        pairs = universe(con, prm, limit_markets)
        con.close()
        chunks = make_chunks(pairs, CHUNK_FILLS)
        log(f"universe: {len(pairs):,} (market, window) pairs, {sum(p['n'] for p in pairs):,} "
            f"fills, {len(chunks)} chunks, {workers} workers")
        with PeakMemory() as mem:
            ts0 = time.time()
            _run_all(workers, stages.markout_chunk,
                            [(k, c, str(paths.work), str(spill), str(scores_path))
                             for k, c in enumerate(chunks)], log, "markouts", t0)
            peaks["markouts_chunks"] = mem.peak_mb
            n_orders = stages.sort_markouts(paths.work, spill, paths.markouts)
            peaks["markouts_sort"] = mem.peak_mb
            log(f"wrote {n_orders:,} order markouts to {paths.markouts}; "
                f"elapsed {time.time() - t0:.0f} s")
            timings["markouts_s"] = time.time() - ts0
            for f in paths.work.glob("markouts-*.parquet"):
                f.unlink()

            ts0 = time.time()
            _run_all(workers, stages.wallet_bucket,
                     [(b, str(paths.markouts), str(paths.work), str(spill), WORKER_MEMORY,
                       eligible[0], eligible[1])
                      for b in range(stages.N_BUCKETS)], log, "wallet buckets", t0)
            peaks["wallet_buckets"] = mem.peak_mb
            wal_rows = sum(pq.ParquetFile(f).metadata.num_rows for f in paths.work.glob("wal-*"))
            timings["wallet_aggregates_s"] = time.time() - ts0

            ts0 = time.time()
            con = duckdb.connect()
            wl = con.sql(f"SELECT DISTINCT taker AS w FROM "
                         f"read_parquet('{paths.markouts}')").to_arrow_table()
            con.close()
            fills_path = paths.work / "fills.parquet"
            fi = stages.fills_scan(wl, pairs, spill, fills_path)
            log(f"fills scan: {fi['rows']:,} rows, {fi['seconds']:.0f} s; "
                f"elapsed {time.time() - t0:.0f} s")
            timings["fills_s"] = time.time() - ts0
            peaks["fills"] = mem.peak_mb

            ts0 = time.time()
            out, models = assemble(paths.work, fills_path, log, n_perm, n_perm_refine,
                                   n_perm_final, eligible)
            timings["scores_s"] = time.time() - ts0
            peaks["assemble"] = mem.peak_mb
        table = scores_table(out)
        tmp = paths.scores.with_suffix(".parquet.tmp")
        pq.write_table(table, tmp, compression="zstd", row_group_size=200_000)
        tmp.replace(paths.scores)
        paths.models.parent.mkdir(parents=True, exist_ok=True)
        joblib.dump(models, paths.models)
        log(f"wrote {table.num_rows:,} wallet-period rows to {paths.scores}; "
            f"elapsed {time.time() - t0:.0f} s")
        summary = {
            "pairs": len(pairs), "orders": n_orders, "wallet_periods": wal_rows,
            "chunks": len(chunks), "workers": workers, "peak_rss_mb_pipeline": round(mem.peak_mb),
            "dev_run": bool(limit_markets), "limit_markets": limit_markets,
            "peak_rss_mb_by_stage": {k: round(v) for k, v in peaks.items()},
        }
        if not skip_eval:
            ts0 = time.time()
            ev = build_eval(out, models, summary, paths.markouts, n_boot, eligible)
            timings["eval_s"] = time.time() - ts0
            ev["run"]["timings_s"] = {k: round(v, 1) for k, v in timings.items()}
            paths.eval.parent.mkdir(parents=True, exist_ok=True)
            tmp_e = paths.eval.with_suffix(".json.tmp")
            tmp_e.write_text(json.dumps(_clean(ev), indent=2, default=_json_default))
            tmp_e.replace(paths.eval)
            log(f"wrote evaluation to {paths.eval}")
        timings["total_s"] = time.time() - t0
        summary["timings_s"] = {k: round(v, 1) for k, v in timings.items()}
        summary["peak_rss_mb"] = round(max(mem.peak_mb, _peak_self()))
        summary["outputs"] = {"markouts": str(paths.markouts), "scores": str(paths.scores),
                              "eval": str(paths.eval), "models": str(paths.models)}
        summary["generated_at"] = datetime.now(UTC).isoformat(timespec="seconds")
        return summary
    finally:
        if not keep_work:
            shutil.rmtree(paths.work, ignore_errors=True)


def _json_default(o):
    if isinstance(o, np.integer):
        return int(o)
    if isinstance(o, np.floating):
        return None if not np.isfinite(o) else float(o)
    if isinstance(o, np.ndarray):
        return o.tolist()
    raise TypeError(type(o))


def _clean(o):
    """Recursively turn NaN/inf into None (JSON has no NaN) and numpy scalars into Python."""
    if isinstance(o, dict):
        return {str(k): _clean(v) for k, v in o.items()}
    if isinstance(o, list | tuple):
        return [_clean(v) for v in o]
    if isinstance(o, np.ndarray):
        return _clean(o.tolist())
    if isinstance(o, np.integer):
        return int(o)
    if isinstance(o, float | np.floating):
        return float(o) if np.isfinite(o) else None
    return o
