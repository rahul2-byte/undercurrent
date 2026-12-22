"""Order features and labels for a sample of all orders, computed by the batch code.

What: runs the trade pipeline's own jobs (`trades.stages`) over the warehouse, optionally
extended with a live run's trade files, and keeps one order in ten plus every positive-labelled
order in data/derived/feature_sample/. `check-drift` and `retrain-trades` read it.

Why this way: the training features were deleted with the batch job's work folder, and computing
them a second way would compare two implementations instead of two periods. The one-in-ten rule
is the one the live runner uses for the orders it records, so both sides of a comparison are
sampled alike. With live files the warehouse is only read: the same code is pointed at a
temporary view that appends them, and moves are detected again for the markets they touch.
"""

from __future__ import annotations

import contextlib
import hashlib
import json
import multiprocessing as mp
import shutil
import sqlite3
from collections.abc import Iterator
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path

import numpy as np
import pyarrow as pa
import pyarrow.compute as pc
import pyarrow.parquet as pq

from undercurrent import config
from undercurrent.live.runner import RECORD_EVERY
from undercurrent.moves import core as moves_core
from undercurrent.moves.run import load_trades, make_chunks
from undercurrent.trades import stages
from undercurrent.trades.core import FEATURES_B
from undercurrent.trades.stages import Splits
from undercurrent.warehouse.build import is_short_horizon

N_BUCKETS = 32
KEEP_COLS = ["market_id", "ts", "block", "first_log", "usd", "label", *FEATURES_B]
_REAL_OPEN = stages.open_reader
_WINDOWS = dict(config.WINDOW_BOUNDS)


def cache_dir() -> Path:
    return config.derived_dir() / "feature_sample"


def uniform(block: np.ndarray, log_index: np.ndarray) -> np.ndarray:
    """The one-in-`RECORD_EVERY` rule (the same as the live runner's record)."""
    return (block * 7919 + log_index) % RECORD_EVERY == 0


# --- the warehouse, extended with a live run's trades ------------------------------------------


def _patch(extra: list[str], after_block: int, end_ts: int) -> None:
    """Point the batch jobs at warehouse + live files (also run in each worker process)."""
    if not extra:
        return
    files = ", ".join("'" + p.replace("'", "''") + "'" for p in extra)

    def open_extended(*args, **kwargs):
        con = _REAL_OPEN(*args, **kwargs)
        con.execute(f"""
            CREATE TEMP VIEW trades_by_market AS
            SELECT * FROM w.trades_by_market
            UNION ALL
            SELECT DISTINCT market_id, "timestamp", block_number, log_index, maker, taker,
                   taker_direction, nonusdc_side, price, yes_price, usd_amount, token_amount,
                   'recent_2026' AS "window"
            FROM read_parquet([{files}]) WHERE block_number > {int(after_block)}""")
        return con

    stages.open_reader = open_extended
    start = _WINDOWS["recent_2026"][0]  # labels are censored at the window's end: move it on
    config.WINDOW_BOUNDS["recent_2026"] = (start, max(end_ts, _WINDOWS["recent_2026"][1]))


@contextlib.contextmanager
def extended(extra: list[str], after_block: int, end_ts: int) -> Iterator[None]:
    try:
        _patch(extra, after_block, end_ts)
        yield
    finally:
        stages.open_reader = _REAL_OPEN
        config.WINDOW_BOUNDS.update(_WINDOWS)


def live_names() -> dict[str, str]:
    """Questions of markets only the chain knows, from the follower's cache; price feeds left
    out."""
    path = config.live_dir() / "markets.sqlite"
    if not path.exists():
        return {}
    with contextlib.closing(sqlite3.connect(f"{path.resolve().as_uri()}?mode=ro", uri=True)) as c:
        try:
            found = c.execute("SELECT market_id, question FROM markets WHERE question IS NOT NULL "
                              "AND source IS NOT 'price_feed'").fetchall()
        except sqlite3.Error:
            return {}
    return dict(found)


def _universe(prm: moves_core.MoveParams) -> list[dict]:
    """Analysed (market, window) pairs with enough trades and USD: the move detector's rule,
    with markets the warehouse does not know included when their question is known."""
    named = [i for i, q in live_names().items() if i.startswith("c:") and not is_short_horizon(q)]
    con = stages.open_reader()
    try:
        con.register("named", pa.table({"market_id": pa.array(named, pa.string())}))
        found = con.execute("""
            SELECT market_id, "window" AS win, count(*) AS n, max(block_number) AS last_block
            FROM trades_by_market
            WHERE market_id IN (SELECT id FROM markets WHERE is_focus)
               OR market_id IN (SELECT market_id FROM named)
            GROUP BY market_id, "window"
            HAVING count(*) >= ? AND sum(usd_amount) >= ?
            ORDER BY market_id, win""", [prm.min_trades, prm.min_usd]).fetchall()
    finally:
        con.close()
    return [{"market_id": m, "win": w, "n": n, "last_block": b} for m, w, n, b in found]


def _moves_with_live(pairs: list[dict], after_block: int, out: Path, log) -> Path:
    """The batch moves, with those of markets that have live trades detected again."""
    prm = moves_core.MoveParams()
    fresh = [p for p in pairs if p["last_block"] > after_block]
    old = pq.read_table(config.moves_path(), columns=[
        "market_id", "window", "direction", "kind", "start_ts", "start_block", "start_log_index",
        "end_ts"])
    redo = {(p["market_id"], p["win"]) for p in fresh}
    keep = pa.array([(m, w) not in redo for m, w in zip(
        old["market_id"].to_pylist(), old["window"].to_pylist(), strict=True)], pa.bool_())
    found = []
    for chunk in make_chunks(fresh):
        con = stages.open_reader()
        try:
            trades = load_trades(con, chunk)
        finally:
            con.close()
        for k, t in trades.items():
            pair = chunk[k]
            for mv in moves_core.detect(t, prm, None):
                found.append({**{c: mv[c] for c in old.column_names if c in mv},
                              "market_id": pair["market_id"], "window": pair["win"]})
    log(f"  moves detected again in {len(fresh):,} markets with live trades: {len(found):,}")
    new = pa.Table.from_pylist(found, schema=old.schema) if found else old.slice(0, 0)
    pq.write_table(pa.concat_tables([old.filter(keep), new]), out)
    return out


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
    live_files: list[Path] | None = None, *, n_buckets: int = N_BUCKETS, workers: int = 2,
    every_order: bool = False, since: int | None = None, folder: Path | None = None, log=print,
) -> Path:
    """The sample file, built unless the same inputs already gave it.

    Columns: market_id, ts, block, first_log, usd, label (-1 undefined), the model features and
    `uniform` (in the one-in-ten sample; other rows are positives kept for training).
    `since` keeps only orders from that time on (their inputs still use everything before it);
    `folder` is where the file goes, for a sample that must not replace the usual one.
    """
    folder = folder or cache_dir()
    warehouse, moves = config.warehouse_path(), config.moves_path()
    if not moves.exists():
        raise RuntimeError(f"{moves} not found. Run `uv run undercurrent detect-moves` first.")
    extra = sorted(str(p) for p in live_files or [])
    stamp = [[p, Path(p).stat().st_size] for p in extra]
    stamp += [[str(p), p.stat().st_size, int(p.stat().st_mtime)] for p in (warehouse, moves)]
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
        con = _REAL_OPEN()
        last_block, end_ts = con.execute(
            "SELECT max(block_number), max(timestamp) FROM trades_by_market").fetchone()
        con.close()
        if extra:
            con = _REAL_OPEN()
            files = ", ".join("'" + p.replace("'", "''") + "'" for p in extra)
            newest = con.execute(
                f'SELECT max("timestamp") FROM read_parquet([{files}])').fetchone()[0]
            con.close()
            end_ts = max(int(end_ts), int(newest or 0) + 1)
        with extended(extra, last_block, end_ts):
            pairs = _universe(prm)
            moves_path = _moves_with_live(pairs, last_block, work / "moves.parquet", log) \
                if extra else moves
            chunks = make_chunks(pairs)
            market_ids = [p["market_id"] for p in pairs]
            log(f"feature sample: {len(pairs):,} (market, window) pairs, {len(chunks)} chunks, "
                f"{n_buckets} wallet buckets, {workers} workers")
            parts = _run(work, spill, pairs, chunks, market_ids, moves_path, n_buckets, workers,
                         (extra, last_block, end_ts), every_order, since or 0, prm, log)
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


def _run(work, spill, pairs, chunks, market_ids, moves_path, n_buckets, workers, patch,
         every_order, since, prm, log) -> list[Path]:
    wtasks = [(b, n_buckets, str(work), spill, market_ids) for b in range(n_buckets)]
    mtasks = [(k, c, str(work), spill, str(moves_path), Splits()) for k, c in enumerate(chunks)]
    pool = ProcessPoolExecutor(workers, mp_context=mp.get_context("spawn"), initializer=_patch,
                               initargs=patch) if workers > 1 else None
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
