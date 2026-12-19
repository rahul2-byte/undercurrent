"""Run the trade anomaly pipeline over the warehouse: `undercurrent score-trades`.

What: universe (same market-windows as the move detector) -> wallet history (by wallet-hash
bucket) and order features + weak labels (by market chunk) -> join -> fit Model A and Model B on
samples of the training period -> score EVERY order -> write data/derived/trade_scores.parquet,
the models and the evaluation JSON.

Why this way: 60M fills do not fit comfortably in 15 GB next to a browser, so the work is chunked
and run by up to 4 worker processes like the move detector (memory limit and spill cap per worker,
free-disk guard). Sampling is used for *fitting* only and is stated in the evaluation file; every
order is scored. Intermediate files live in data/derived/trade_work/ and are deleted at the end.
"""

from __future__ import annotations

import json
import multiprocessing as mp
import os
import shutil
import time
from concurrent.futures import ProcessPoolExecutor
from datetime import UTC, datetime
from pathlib import Path

import joblib
import numpy as np
import pyarrow as pa
import pyarrow.compute as pc
import pyarrow.parquet as pq

from undercurrent import config
from undercurrent.moves.core import MoveParams
from undercurrent.moves.run import MIN_FREE_GB, PeakMemory, make_chunks, open_reader, universe
from undercurrent.trades import core, model, stages
from undercurrent.trades.core import FEATURES_B
from undercurrent.trades.stages import SPLIT_NAMES, Splits

MAX_WORKERS = 4
N_BUCKETS = 32  # wallet hash buckets
# Sample sizes used for FITTING (everything is scored)
TARGET_IF_FIT = 100_000  # train-period orders the Isolation Forest is fitted on (it only uses
#                          256 rows per tree, so more adds nothing)
TARGET_IF_ECDF = 1_000_000  # a separate train-period sample the score percentile is measured on
TARGET_NEG = 2_000_000  # negative train orders kept for Model B (all positives are kept)
TARGET_VAL = 3_000_000  # random validation orders for tree-count selection and calibration
SEED = 20260101
SCORE_SLICE = 400_000  # rows scored at a time inside a worker (bounds temporary arrays)


def _init_worker() -> None:
    """Keep each worker's BLAS/OpenMP pools small so 4 workers do not fight over 24 cores."""
    from threadpoolctl import threadpool_limits

    threadpool_limits(limits=4)
    import sklearn

    sklearn.set_config(working_memory=128)  # MiB (scikit-learn's default is 1 GiB per worker)


# ------------------------------------------------------------------------------------------
# Worker tasks
# ------------------------------------------------------------------------------------------

def assemble_and_sample(args: tuple) -> dict:
    """Join one chunk with the wallet files, write its feature file, draw the fitting samples."""
    k, work_dir, spill, plan = args
    info = stages.assemble_chunk((k, work_dir, spill))
    t = pq.read_table(Path(work_dir) / f"features-{k:04d}.parquet")
    x = stages.feature_matrix(t, FEATURES_B)
    split = t.column("split").to_numpy()
    label = t.column("label").to_numpy()
    rng = np.random.default_rng([SEED, k])
    u = rng.random(t.num_rows)
    train = split == 0
    pick_fit = train & (u < plan["rate_fit"])
    pick_ecdf = train & (u >= plan["rate_fit"]) & (u < plan["rate_fit"] + plan["rate_ecdf"])
    pick_b = train & ((label == 1) | ((label == 0) & (rng.random(t.num_rows) < plan["rate_neg"])))
    pick_v = (split == 2) & (label >= 0) & (rng.random(t.num_rows) < plan["rate_val"])
    return {
        **info,
        "if_fit": x[pick_fit], "if_ecdf": x[pick_ecdf],
        "b_x": x[pick_b], "b_y": label[pick_b].astype(np.int8),
        "v_x": x[pick_v], "v_y": label[pick_v].astype(np.int8),
    }


def reason_inputs(col, wallet_known: np.ndarray) -> dict[str, np.ndarray]:
    """The arrays `core.build_reasons` reads, from a column getter (float64). Shared with the
    live engine, so both explain an order from exactly the same numbers."""
    f = {name: col(name) for name in (
        "size_pct", "share_24h", "n_fills", "slip_pp", "prior_orders", "age_s", "is_fresh",
        "wallet_mkt_share", "side_price", "direction", "is_buy", "mins_prev", "align_1h",
        "window_count", "usd")}
    f["size_ratio"] = np.exp(col("size_rel"))
    f["wallet_known"] = wallet_known
    return f


def score_chunk(args: tuple) -> dict:
    """Score every order of one chunk and write scored-<k>.parquet (all columns, for evaluation)."""
    k, work_dir, models_path = args
    t0 = time.time()
    m: model.TradeModels = joblib.load(models_path)
    m.set_threads(1)
    t = pq.read_table(Path(work_dir) / f"features-{k:04d}.parquet")
    x = stages.feature_matrix(t, FEATURES_B)
    score_a, raw_b, raw_market = (np.concatenate(p) for p in zip(*[
        (m.score_a(x[a:a + SCORE_SLICE]), m.raw_b(x[a:a + SCORE_SLICE]),
         m.raw_market(x[a:a + SCORE_SLICE]))
        for a in range(0, len(x), SCORE_SLICE)], strict=True)) if len(x) else (
        np.zeros(0, np.float32),) * 3
    prob_b = m.calibrate(raw_b, "platt")
    prob_iso = m.calibrate(raw_b, "isotonic")

    def col(name: str) -> np.ndarray:
        return t.column(name).to_numpy(zero_copy_only=False).astype(np.float64)

    offsets, values = core.build_reasons(
        reason_inputs(col, t.column("wallet_known").to_numpy(zero_copy_only=False)))
    reasons = pa.ListArray.from_arrays(pa.array(offsets, pa.int32()), pa.array(values, pa.string()))
    for name, arr in (("score_a", score_a), ("raw_b", raw_b), ("prob_b", prob_b),
                      ("prob_b_iso", prob_iso),
                      ("raw_market", raw_market)):
        t = t.append_column(name, pa.array(arr))
    t = t.append_column("reasons", reasons)
    out = Path(work_dir) / f"scored-{k:04d}.parquet"
    pq.write_table(t, f"{out}.tmp", compression="zstd")
    Path(f"{out}.tmp").replace(out)
    return {"k": k, "rows": t.num_rows, "with_reasons": int((np.diff(offsets) > 0).sum()),
            "seconds": time.time() - t0}


# ------------------------------------------------------------------------------------------
# The lean output file
# ------------------------------------------------------------------------------------------

SCORES_SCHEMA = pa.schema([
    ("market_id", pa.string()), ("window", pa.string()), ("ts", pa.int64()),
    ("block_number", pa.int64()), ("log_index", pa.int64()), ("taker", pa.string()),
    ("direction", pa.int8()), ("usd", pa.float32()), ("price", pa.float32()),
    ("n_fills", pa.int32()), ("label", pa.int8()), ("split", pa.string()),
    ("score_a", pa.float32()), ("prob_b", pa.float32()), ("reasons", pa.list_(pa.string())),
])


def lean_table(t: pa.Table) -> pa.Table:
    """The columns of trade_scores.parquet from one scored chunk."""
    label = t.column("label").to_numpy().astype(np.int8)
    split = np.array(SPLIT_NAMES, dtype=object)[t.column("split").to_numpy()]
    cols = {
        "market_id": t.column("market_id"), "window": t.column("window"), "ts": t.column("ts"),
        "block_number": t.column("block"), "log_index": t.column("first_log"),
        "taker": t.column("taker"), "direction": t.column("direction"),
        "usd": pc.cast(t.column("usd"), pa.float32()),
        "price": pc.cast(t.column("vwap"), pa.float32()),
        "n_fills": t.column("n_fills"),
        "label": pa.array(np.where(label >= 0, label, 0), pa.int8(), mask=label < 0),
        "split": pa.array(split.tolist(), pa.string()),
        "score_a": t.column("score_a"), "prob_b": t.column("prob_b"),
        "reasons": t.column("reasons"),
    }
    return pa.table(cols, schema=SCORES_SCHEMA)


def write_scores(work: Path, n_chunks: int, out: Path) -> int:
    """Concatenate the scored chunks (already sorted by market, then order) into one file."""
    out.parent.mkdir(parents=True, exist_ok=True)
    tmp = out.with_suffix(".parquet.tmp")
    n = 0
    with pq.ParquetWriter(tmp, SCORES_SCHEMA, compression="zstd") as w:
        for k in range(n_chunks):
            t = lean_table(pq.read_table(work / f"scored-{k:04d}.parquet"))
            w.write_table(t, row_group_size=500_000)
            n += t.num_rows
    tmp.replace(out)
    return n


# ------------------------------------------------------------------------------------------
# Orchestration
# ------------------------------------------------------------------------------------------

def check_free_disk(path: Path) -> None:
    free_gb = shutil.disk_usage(path).free / 1e9
    if free_gb < MIN_FREE_GB:
        raise RuntimeError(
            f"only {free_gb:.0f} GB free on {path}; score-trades needs at least {MIN_FREE_GB} GB "
            "for intermediate files and DuckDB spill. Free some disk and retry."
        )


def _pool(workers: int) -> ProcessPoolExecutor:
    return ProcessPoolExecutor(max_workers=workers, mp_context=mp.get_context("spawn"),
                               initializer=_init_worker)


def _run_all(workers: int, fn, tasks: list, log, label: str, t0: float) -> list:
    """Run `fn` over `tasks` in a fresh pool. A new pool per stage means the memory a worker
    keeps after a big chunk goes back to the system when the stage ends (bounded peak RSS)."""
    results = []
    with _pool(workers) as pool:
        futs = [pool.submit(fn, t) for t in tasks]
        for i, f in enumerate(futs, 1):
            results.append(f.result())
            if i == len(futs) or i % max(1, len(futs) // 8) == 0:
                log(f"  {label} {i}/{len(futs)} done; elapsed {time.time() - t0:.0f} s")
    return results


def _run_features(workers: int, mtasks: list, wtasks: list, log, t0: float) -> tuple[list, list]:
    """Market features and wallet history are independent: one pool, market chunks first."""
    with _pool(workers) as pool:
        futs_m = [pool.submit(stages.market_chunk, t) for t in mtasks]
        futs_w = [pool.submit(stages.wallet_bucket, t) for t in wtasks]
        mres = [f.result() for f in futs_m]
        log(f"  market features done ({len(mres)} chunks); elapsed {time.time() - t0:.0f} s")
        wres = [f.result() for f in futs_w]
        log(f"  wallet history done ({len(wres)} buckets); elapsed {time.time() - t0:.0f} s")
    return mres, wres


def score_trades(
    limit_markets: int | None = None, workers: int = 3, prm: MoveParams | None = None,
    splits: Splits | None = None, n_buckets: int = N_BUCKETS, keep_work: bool = False,
    skip_eval: bool = False, log=print,
) -> dict:
    """Run everything. Returns a summary dict (also logged)."""
    prm = prm or MoveParams()
    splits = splits or Splits()
    workers = max(1, min(workers, MAX_WORKERS))
    if not config.moves_path().exists():
        raise RuntimeError(
            f"{config.moves_path()} not found. Run `undercurrent detect-moves` first.")
    config.derived_dir().mkdir(parents=True, exist_ok=True)
    check_free_disk(config.derived_dir())
    work = config.derived_dir() / "trade_work"
    shutil.rmtree(work, ignore_errors=True)
    (work / "spill").mkdir(parents=True)
    spill = str(work / "spill")
    t0 = time.time()
    timings: dict[str, float] = {}
    try:
        con = open_reader()
        pairs = universe(con, prm, limit_markets)
        con.close()
        chunks = make_chunks(pairs)
        market_ids = [p["market_id"] for p in pairs]
        log(f"universe: {len(pairs):,} (market, window) pairs, {sum(p['n'] for p in pairs):,} "
            f"fills, {len(chunks)} chunks, {n_buckets} wallet buckets, {workers} workers")
        with PeakMemory() as mem:
            # 1. wallet history and market features are independent: run them side by side
            ts0 = time.time()
            wtasks = [(b, n_buckets, str(work), spill, market_ids) for b in range(n_buckets)]
            mtasks = [(k, c, str(work), spill, str(config.moves_path()), splits)
                      for k, c in enumerate(chunks)]
            mres, _ = _run_features(workers, mtasks, wtasks, log, t0)
            timings["features_s"] = time.time() - ts0

            n_orders = sum(r["orders"] for r in mres)
            by_split = {s: sum(r["by_split"][s] for r in mres) for s in SPLIT_NAMES}
            n_train = by_split["train"]
            train_neg = sum(r["train_neg"] for r in mres)
            train_pos = sum(r["train_pos"] for r in mres)
            val_lab = sum(r["val_labelled"] for r in mres)
            log(f"orders: {n_orders:,} from {sum(r['fills'] for r in mres):,} fills; "
                f"by split {by_split}; train positives {train_pos:,} / negatives {train_neg:,}")
            if train_pos < 20:
                raise RuntimeError(f"only {train_pos} positive training orders; cannot fit model B")
            plan = {
                "rate_fit": min(0.5, TARGET_IF_FIT / max(n_train, 1)),
                "rate_ecdf": min(0.5, TARGET_IF_ECDF / max(n_train, 1)),
                "rate_neg": min(1.0, TARGET_NEG / max(train_neg, 1)),
                "rate_val": min(1.0, TARGET_VAL / max(val_lab, 1)),
            }

            # 2. join + fitting samples
            ts0 = time.time()
            ares = _run_all(workers, assemble_and_sample,
                            [(k, str(work), spill, plan) for k in range(len(chunks))],
                            log, "assemble", t0)
            missing = sum(r["missing_wallet_rows"] for r in ares)
            if missing:
                log(f"  WARNING: {missing} orders without wallet history (grouping mismatch)")
            timings["assemble_s"] = time.time() - ts0

            # 3. fit
            ts0 = time.time()
            x_fit, x_ecdf, bx, by, vx, vy = (
                np.concatenate([r[key] for r in ares])
                for key in ("if_fit", "if_ecdf", "b_x", "b_y", "v_x", "v_y"))
            log(f"fit samples: A {len(x_fit):,}+{len(x_ecdf):,}; B {len(bx):,} "
                f"({int(by.sum()):,} positive); validation {len(vx):,} "
                f"({int(vy.sum()):,} positive)")
            if vy.sum() < 5:
                raise RuntimeError("fewer than 5 positive validation orders; cannot calibrate")
            pipe, grid = model.fit_model_a(x_fit, x_ecdf, n_jobs=workers)
            log(f"  model A fitted; elapsed {time.time() - t0:.0f} s")
            keep = plan["rate_neg"]
            hgb, best, hinfo = model.fit_model_b(bx, by, vx, vy)
            log(f"  model B fitted: {best} trees; elapsed {time.time() - t0:.0f} s")
            mc = model.MARKET_COLS
            hgb_m, best_m, minfo = model.fit_model_b(bx[:, mc], by, vx[:, mc], vy)
            log(f"  market-state-only ablation fitted: {best_m} trees; "
                f"elapsed {time.time() - t0:.0f} s")
            raw_v = hgb.predict_proba(vx)[:, 1]
            platt, iso = model.fit_calibrators(raw_v, vy)
            models = model.TradeModels(
                iforest=pipe, ecdf=grid, hgb=hgb, platt=platt, isotonic=iso,
                neg_keep_rate=keep, best_iter=best, hgb_market=hgb_m, best_iter_market=best_m,
                info={"if_params": model.IF_PARAMS, "hgb_params": model.HGB_PARAMS,
                      "max_iter": model.MAX_ITER, **hinfo,
                      "market_only_val_pr_auc_best": minfo["val_pr_auc_best"],
                      "platt_coef": float(platt.coef_[0, 0]),
                      "platt_intercept": float(platt.intercept_[0])},
            )
            models_path = config.models_dir() / "trade_models.joblib"
            models_path.parent.mkdir(parents=True, exist_ok=True)
            joblib.dump(models, models_path)
            timings["fit_s"] = time.time() - ts0
            fit_info = {
                "n_a_fit": len(x_fit), "n_a_ecdf": len(x_ecdf), "n_b_train": len(bx),
                "n_b_train_pos": int(by.sum()), "neg_keep_rate": keep,
                "n_val_sample": len(vx), "n_val_pos": int(vy.sum()), "best_iter": best,
                "best_iter_market_only": best_m,
                **{k: v for k, v in plan.items()},
            }
            del x_fit, x_ecdf, bx, by, vx, vy, ares

            # 4. score everything
            ts0 = time.time()
            sres = _run_all(workers, score_chunk,
                            [(k, str(work), str(models_path)) for k in range(len(chunks))],
                            log, "score", t0)
            timings["score_s"] = time.time() - ts0
        n_written = write_scores(work, len(chunks), config.trade_scores_path())
        log(f"wrote {n_written:,} scored orders to {config.trade_scores_path()}; "
            f"elapsed {time.time() - t0:.0f} s")
        summary = {
            "pairs": len(pairs), "fills": sum(r["fills"] for r in mres), "orders": n_orders,
            "orders_by_split": by_split, "chunks": len(chunks), "workers": workers,
            "orders_with_reasons": sum(r["with_reasons"] for r in sres),
            "orders_without_wallet_history": missing, "fit": fit_info,
            "peak_rss_mb_pipeline": round(mem.peak_mb),
        }
        if not skip_eval:
            from undercurrent.trades.report import evaluate_run

            ts0 = time.time()
            ev = evaluate_run(work, len(chunks), models, splits, prm, summary, log=log)
            timings["eval_s"] = time.time() - ts0
            summary["eval"] = {"path": str(config.trade_eval_path()), "seconds": ev["runtime"]}
        timings["total_s"] = time.time() - t0
        summary["timings_s"] = {k: round(v, 1) for k, v in timings.items()}
        summary["peak_rss_mb"] = round(max(mem.peak_mb, _peak_self()))
        summary["generated_at"] = datetime.now(UTC).isoformat(timespec="seconds")
        return summary
    finally:
        if not keep_work:
            shutil.rmtree(work, ignore_errors=True)


def _peak_self() -> float:
    try:
        with open(f"/proc/{os.getpid()}/status") as f:
            for line in f:
                if line.startswith("VmHWM:"):
                    return int(line.split()[1]) / 1024
    except OSError:
        pass
    return 0.0


def dump_json(path: Path, obj: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(".json.tmp")
    tmp.write_text(json.dumps(obj, indent=2))
    tmp.replace(path)

