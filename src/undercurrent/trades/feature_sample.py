"""Order features and labels for a sample of all orders, computed by the batch code.

What: runs the trade pipeline's own jobs (`trades.stages`) over the warehouse and keeps one order
in ten plus every positive-labelled order in data/derived/feature_sample/. The live forecast, the
orders page's scores, the held-out test and the notebook read it.

Why this way: the training features were deleted with the batch job's work folder, and computing
them a second way would compare two implementations instead of two periods.
"""

from __future__ import annotations

import hashlib
import json
import multiprocessing as mp
import shutil
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path

import numpy as np
import pyarrow as pa
import pyarrow.compute as pc
import pyarrow.parquet as pq

from undercurrent import config
from undercurrent.moves import core as moves_core
from undercurrent.moves.run import make_chunks
from undercurrent.trades import stages
from undercurrent.trades.core import FEATURES_B
from undercurrent.trades.stages import Splits

N_BUCKETS = 32
KEEP_COLS = ["market_id", "ts", "block", "first_log", "usd", "label", *FEATURES_B]
SAMPLE_EVERY = 10  # one order in ten


def cache_dir() -> Path:
    return config.derived_dir() / "feature_sample"


def uniform(block: np.ndarray, log_index: np.ndarray) -> np.ndarray:
    """The one-in-ten rule: fixed by the order itself, so every run picks the same orders."""
    return (block * 7919 + log_index) % SAMPLE_EVERY == 0


def _universe(prm: moves_core.MoveParams) -> list[dict]:
    """Analysed (market, window) pairs with enough trades and USD: the move detector's rule."""
    con = stages.open_reader()
    try:
        found = con.execute("""
            SELECT market_id, "window" AS win, count(*) AS n
            FROM trades_by_market
            WHERE market_id IN (SELECT id FROM markets WHERE is_focus)
            GROUP BY market_id, "window"
            HAVING count(*) >= ? AND sum(usd_amount) >= ?
            ORDER BY market_id, win""", [prm.min_trades, prm.min_usd]).fetchall()
    finally:
        con.close()
    return [{"market_id": m, "win": w, "n": n} for m, w, n in found]


# --- the build -----------------------------------------------------------------------------------


def _eligible(t: pa.Table, prm: moves_core.MoveParams) -> np.ndarray:
    """Orders placed once their market had reached the size minimum, as the engine scores them.
    `t` is sorted by market and chain order."""
    n, usd = t["n_fills"].to_numpy(), t["usd"].to_numpy()
    key = pc.dictionary_encode(pc.binary_join_element_wise(
        t["market_id"], t["window"], "|")).combine_chunks().indices.to_numpy()
    start = np.flatnonzero(np.r_[True, key[1:] != key[:-1]])
    group = np.repeat(np.arange(len(start)), np.diff(np.r_[start, len(key)]))
    fills, money = np.cumsum(n, dtype=np.int64), np.cumsum(usd)
    fills -= (fills[start] - n[start])[group]
    money -= (money[start] - usd[start])[group]
    return (fills >= prm.min_trades) & (money >= prm.min_usd)


def build(
    *, n_buckets: int = N_BUCKETS, workers: int = 2,
    every_order: bool = False, since: int | None = None, folder: Path | None = None, log=print,
) -> Path:
    """The sample file, built unless the same inputs already gave it.

    Columns: market_id, ts, block, first_log, usd, label (-1 undefined), the model features and
    `uniform` (in the one-in-ten sample; other rows are positives kept for training).
    `since` keeps only orders from that time on (their inputs still use everything before it);
    `folder` is where the file goes, for a sample that must not replace the usual one.
    """
    folder = folder or cache_dir()
    warehouse, moves = config.warehouse_path(), config.table_path("moves")
    if not moves.exists():
        raise RuntimeError(f"{moves} not found. Run `uv run undercurrent detect-moves` first.")
    stamp = [[str(p), p.stat().st_size, int(p.stat().st_mtime)] for p in (warehouse, moves)]
    what = [stamp, every_order] + ([since] if since else [])
    key = hashlib.blake2b(json.dumps(what).encode(), digest_size=8).hexdigest()
    out = folder / f"sample-{key}.parquet"
    if out.exists():
        log(f"feature sample: cached {out.name}")
        return out
    out.parent.mkdir(parents=True, exist_ok=True)
    work = out.parent / f"work-{key}"
    shutil.rmtree(work, ignore_errors=True)
    (work / "spill").mkdir(parents=True)
    spill, prm = str(work / "spill"), moves_core.MoveParams()
    try:
        pairs = _universe(prm)
        chunks = make_chunks(pairs)
        market_ids = [p["market_id"] for p in pairs]
        log(f"feature sample: {len(pairs):,} (market, window) pairs, {len(chunks)} chunks, "
            f"{n_buckets} wallet buckets, {workers} workers")
        parts = _run(work, spill, pairs, chunks, market_ids, moves, n_buckets, workers,
                     every_order, since or 0, prm, log)
        with pq.ParquetWriter(f"{out}.tmp", pq.read_schema(parts[0]), compression="zstd") as w:
            for p in parts:
                w.write_table(pq.read_table(p))
        Path(f"{out}.tmp").replace(out)
    finally:
        shutil.rmtree(work, ignore_errors=True)
    for old in folder.glob("sample-*.parquet"):
        if old != out:  # one sample is enough; older inputs are gone
            old.unlink()
    return out


def _run(work, spill, pairs, chunks, market_ids, moves_path, n_buckets, workers,
         every_order, since, prm, log) -> list[Path]:
    wtasks = [(b, n_buckets, str(work), spill, market_ids) for b in range(n_buckets)]
    mtasks = [(k, c, str(work), spill, str(moves_path), Splits()) for k, c in enumerate(chunks)]
    pool = ProcessPoolExecutor(workers, mp_context=mp.get_context("spawn")) if workers > 1 else None
    run = pool.map if pool else map
    try:
        for i, _ in enumerate(run(stages.wallet_bucket, wtasks), 1):
            if i % 8 == 0 or i == n_buckets:
                log(f"  wallet history {i}/{n_buckets}")
        for i, _ in enumerate(run(stages.market_chunk, mtasks), 1):
            if i % 5 == 0 or i == len(mtasks):
                log(f"  market features {i}/{len(mtasks)}")
    finally:
        if pool:
            pool.shutdown()
    parts = []
    for k in range(len(chunks)):
        stages.assemble_chunk((k, str(work), spill))
        t = pq.read_table(work / f"features-{k:04d}.parquet")
        sample = uniform(t["block"].to_numpy(), t["first_log"].to_numpy())
        keep = _eligible(t, prm) & (True if every_order else
                                    sample | (t["label"].to_numpy() == 1))
        keep &= t["ts"].to_numpy() >= since
        part = work / f"part-{k:04d}.parquet"
        kept = t.select(KEEP_COLS).append_column("uniform", pa.array(sample | every_order))
        pq.write_table(kept.filter(pa.array(keep)), part, compression="zstd")
        parts.append(part)
        (work / f"features-{k:04d}.parquet").unlink()
        (work / f"market-{k:04d}.parquet").unlink()
        if k % 5 == 4 or k == len(chunks) - 1:
            log(f"  joined {k + 1}/{len(chunks)}")
    return parts
