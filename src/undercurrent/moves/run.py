"""Run the move detector over the warehouse and write data/derived/moves.parquet.

What: picks the universe (focus markets with enough trades and USD in a window), reads their
trades from the warehouse in chunks of markets, runs `core.detect` on each (market, window)
and writes one parquet file of moves, plus the baseline detector's moves for the evaluation.

Why this way: 54M trades do not fit comfortably in 15 GB of RAM next to a browser, so the work
is chunked like build.py does it (a few million trades per chunk, one DuckDB read per chunk,
memory limit and spill cap, free-disk guard). Chunks are independent, so up to 4 worker
processes share them. The output is derived data (docs/decisions/0005-derived-outputs.md): it
is written to a temporary file and renamed, and rebuilding the warehouse never touches it.
"""

from __future__ import annotations

import hashlib
import multiprocessing as mp
import os
import shutil
import threading
import time
from concurrent.futures import ProcessPoolExecutor, as_completed
from pathlib import Path

import duckdb
import numpy as np
import pyarrow as pa
import pyarrow.parquet as pq

from undercurrent import config
from undercurrent.moves.core import MoveParams, Trades, detect, detect_baseline

# --- Disk and memory guards (same idea as warehouse/build.py) --------------------------
MIN_FREE_GB = 10  # refuse to start with less free disk than this
MAX_TEMP_GB = 4  # per worker: DuckDB aborts if its spill files exceed this
WORKER_MEMORY = "1GB"  # DuckDB memory limit per worker
CHUNK_TRADES = 3_000_000  # target trades per chunk (a few hundred MB of numpy arrays)
MAX_WORKERS = 4

MOVE_COLUMNS = [
    ("move_id", pa.string()), ("market_id", pa.string()), ("window", pa.string()),
    ("direction", pa.string()), ("kind", pa.string()),
    ("start_ts", pa.int64()), ("start_block", pa.int64()), ("start_log_index", pa.int64()),
    ("end_ts", pa.int64()),
    ("p_before", pa.float64()), ("p_end", pa.float64()), ("delta_pp", pa.float64()),
    ("delta_logit", pa.float64()), ("z", pa.float64()), ("horizon_min", pa.int32()),
    ("usd_volume", pa.float64()), ("n_trades", pa.int64()), ("n_wallets", pa.int64()),
    ("p_1h", pa.float64()), ("p_6h", pa.float64()), ("p_6h_observed", pa.bool_()),
    ("retained", pa.float64()), ("start_method", pa.string()),
]
BASELINE_COLUMNS = [
    ("market_id", pa.string()), ("window", pa.string()), ("direction", pa.string()),
    ("start_ts", pa.int64()), ("end_ts", pa.int64()),
]


def move_id(market_id: str, window: str, block: int, log_index: int, direction: str) -> str:
    """Stable id: the same trade in the same market and direction always hashes the same."""
    key = f"{market_id}|{window}|{block}|{log_index}|{direction}"
    return hashlib.blake2b(key.encode(), digest_size=8).hexdigest()


def check_free_disk(path: Path) -> None:
    free_gb = shutil.disk_usage(path).free / 1e9
    if free_gb < MIN_FREE_GB:
        raise RuntimeError(
            f"only {free_gb:.0f} GB free on {path}; detect-moves needs at least {MIN_FREE_GB} GB "
            "for DuckDB spill files. Free some disk and retry."
        )


def open_reader(
    memory: str = WORKER_MEMORY, spill: Path | None = None
) -> duckdb.DuckDBPyConnection:
    """An in-memory DuckDB with the warehouse attached read-only (so temp tables are allowed
    and the warehouse file cannot be changed)."""
    path = config.warehouse_path()
    if not path.exists():
        raise RuntimeError(f"{path} not found. Run `uv run undercurrent build-warehouse` first.")
    con = duckdb.connect()
    con.execute(f"ATTACH '{path}' AS w (READ_ONLY)")
    con.execute("USE w")
    con.execute(f"SET memory_limit = '{memory}'")
    if spill is not None:
        spill.mkdir(parents=True, exist_ok=True)
        con.execute(f"SET temp_directory = '{spill}'")
        con.execute(f"SET max_temp_directory_size = '{MAX_TEMP_GB}GB'")
    return con


def universe(
    con: duckdb.DuckDBPyConnection, prm: MoveParams, limit: int | None = None
) -> list[dict]:
    """Focus (market, window) pairs with enough trades and USD volume, sorted by market id."""
    sql = """
        SELECT t.market_id, t."window" AS win, count(*) AS n, sum(t.usd_amount) AS usd,
               epoch(min(m.end_date))::BIGINT AS end_ts, max(t.timestamp)::BIGINT AS last_ts,
               min(t.timestamp)::BIGINT AS first_ts
        FROM trades_by_market t JOIN markets m ON m.id = t.market_id AND m.is_focus
        GROUP BY t.market_id, t."window"
        HAVING count(*) >= ? AND sum(t.usd_amount) >= ?
    """
    if limit:
        # a reproducible pseudo-random sample, not "the first N" (which would be one event)
        sql += " ORDER BY hash(t.market_id), t.market_id, t.\"window\" LIMIT ?"
        res = con.execute(sql, [prm.min_trades, prm.min_usd, limit])
    else:
        sql += ' ORDER BY t.market_id, t."window"'
        res = con.execute(sql, [prm.min_trades, prm.min_usd])
    cols = [d[0] for d in res.description]
    rows = [dict(zip(cols, r, strict=True)) for r in res.fetchall()]
    rows.sort(key=lambda r: (r["market_id"], r["win"]))
    return rows


def make_chunks(pairs: list[dict], max_trades: int = CHUNK_TRADES) -> list[list[dict]]:
    chunks, cur, n = [], [], 0
    for r in pairs:
        if cur and n + r["n"] > max_trades:
            chunks.append(cur)
            cur, n = [], 0
        cur.append(r)
        n += r["n"]
    if cur:
        chunks.append(cur)
    return chunks


def load_trades(con: duckdb.DuckDBPyConnection, pairs: list[dict]) -> dict[int, Trades]:
    """Trades of the given (market, window) pairs, as numpy arrays keyed by the pair's index."""
    tbl = pa.table({
        "k": pa.array(range(len(pairs)), pa.int32()),
        "market_id": pa.array([r["market_id"] for r in pairs]),
        "win": pa.array([r["win"] for r in pairs]),
    })
    con.register("chunk", tbl)
    cols = con.execute(
        """
        SELECT c.k, t.timestamp::BIGINT, t.block_number::BIGINT, t.log_index::BIGINT,
               t.yes_price, t.usd_amount, t.token_amount, hash(t.maker), hash(t.taker)
        FROM chunk c JOIN trades_by_market t ON t.market_id = c.market_id AND t."window" = c.win
        ORDER BY c.k, t.timestamp, t.block_number, t.log_index
        """
    ).fetchnumpy()
    con.unregister("chunk")
    names = list(cols)
    k = cols[names[0]]
    arrays = [np.asarray(cols[n]) for n in names[1:]]
    bounds = np.flatnonzero(np.diff(k)) + 1
    starts = np.concatenate([[0], bounds])
    ends = np.concatenate([bounds, [len(k)]])
    out = {}
    for a, b in zip(starts, ends, strict=True):
        out[int(k[a])] = Trades(*(x[a:b] for x in arrays))
    return out


def process_chunk(args: tuple) -> dict:
    """Worker: detect moves for every (market, window) in one chunk."""
    chunk, prm_dict, spill = args
    prm = MoveParams(**{**prm_dict, "horizons_min": tuple(prm_dict["horizons_min"])})
    t0 = time.time()
    con = open_reader(spill=Path(spill) / f"w{os.getpid()}")
    try:
        trades = load_trades(con, chunk)
    finally:
        con.close()
    t_load = time.time() - t0
    moves, base = [], []
    for k, r in enumerate(chunk):
        tr = trades.get(k)
        if tr is None:
            continue
        for m in detect(tr, prm, r["end_ts"]):
            m.update(market_id=r["market_id"], window=r["win"])
            m["move_id"] = move_id(r["market_id"], r["win"], m["start_block"],
                                   m["start_log_index"], m["direction"])
            moves.append({c: m[c] for c, _ in MOVE_COLUMNS})
        for b in detect_baseline(tr, prm):
            base.append({"market_id": r["market_id"], "window": r["win"],
                         **{c: b[c] for c in ("direction", "start_ts", "end_ts")}})
    return {"moves": moves, "baseline": base, "n_pairs": len(chunk),
            "n_trades": sum(r["n"] for r in chunk), "load_s": t_load,
            "total_s": time.time() - t0}


def _tree_rss_mb() -> float:
    """RSS of this process plus its children, from /proc (no psutil dependency)."""
    me = os.getpid()
    total = 0
    for d in os.listdir("/proc"):
        if not d.isdigit():
            continue
        try:
            with open(f"/proc/{d}/stat") as f:
                ppid = int(f.read().rsplit(")", 1)[1].split()[1])
            if int(d) != me and ppid != me:
                continue
            with open(f"/proc/{d}/status") as f:
                for line in f:
                    if line.startswith("VmRSS:"):
                        total += int(line.split()[1])
                        break
        except (OSError, ValueError, IndexError):
            continue
    return total / 1024


class PeakMemory:
    """Samples the RSS of the process tree every 2 s and remembers the maximum."""

    def __init__(self) -> None:
        self.peak_mb = 0.0
        self._stop = threading.Event()
        self._t = threading.Thread(target=self._loop, daemon=True)

    def _loop(self) -> None:
        while not self._stop.is_set():
            self.peak_mb = max(self.peak_mb, _tree_rss_mb())
            self._stop.wait(2.0)

    def __enter__(self) -> PeakMemory:
        self._t.start()
        return self

    def __exit__(self, *exc) -> None:
        self._stop.set()
        self._t.join()
        self.peak_mb = max(self.peak_mb, _tree_rss_mb())


def _write_parquet(rows: list[dict], columns, path: Path, sort_keys: list[str]) -> None:
    schema = pa.schema(columns)
    rows = sorted(rows, key=lambda r: tuple(r[k] for k in sort_keys))
    table = pa.Table.from_pylist(rows, schema=schema) if rows else schema.empty_table()
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(".parquet.tmp")
    pq.write_table(table, tmp, compression="zstd")
    tmp.replace(path)


def detect_moves(
    limit_markets: int | None = None, workers: int = 3, prm: MoveParams | None = None,
    out_dir: Path | None = None, log=print,
) -> dict:
    """Run the whole detector and write moves.parquet (+ baseline_moves.parquet)."""
    prm = prm or MoveParams()
    workers = max(1, min(workers, MAX_WORKERS))
    config.data_dir().mkdir(parents=True, exist_ok=True)
    check_free_disk(config.data_dir())
    spill = config.derived_dir() / "duckdb_tmp"
    shutil.rmtree(spill, ignore_errors=True)
    spill.mkdir(parents=True)
    t0 = time.time()
    try:
        con = open_reader()
        pairs = universe(con, prm, limit_markets)
        con.close()
        chunks = make_chunks(pairs)
        log(f"universe: {len(pairs):,} (market, window) pairs, "
            f"{sum(r['n'] for r in pairs):,} trades, {len(chunks)} chunks, {workers} workers")
        moves, base = [], []
        done = 0
        with PeakMemory() as mem, ProcessPoolExecutor(
            max_workers=workers, mp_context=mp.get_context("spawn")
        ) as pool:
            futs = [pool.submit(process_chunk, (c, prm.as_dict(), str(spill))) for c in chunks]
            for f in as_completed(futs):
                r = f.result()
                moves += r["moves"]
                base += r["baseline"]
                done += 1
                log(f"  chunk {done}/{len(chunks)}: {r['n_pairs']} markets, {r['n_trades']:,} "
                    f"trades, load {r['load_s']:.0f} s, total {r['total_s']:.0f} s; "
                    f"moves so far {len(moves):,}; elapsed {time.time() - t0:.0f} s")
        seen, unique = set(), []
        for m in moves:
            if m["move_id"] not in seen:
                seen.add(m["move_id"])
                unique.append(m)
        _write_parquet(unique, MOVE_COLUMNS, (out_dir or config.derived_dir()) / "moves.parquet",
                       ["market_id", "start_ts"])
        _write_parquet(base, BASELINE_COLUMNS,
                       (out_dir or config.derived_dir()) / "eval" / "baseline_moves.parquet",
                       ["market_id", "start_ts"])
        kinds = {k: sum(1 for m in unique if m["kind"] == k)
                 for k in ("information", "reverted", "resolution")}
        return {
            "pairs": len(pairs), "trades": sum(r["n"] for r in pairs), "moves": len(unique),
            "moves_by_kind": kinds, "baseline_moves": len(base), "workers": workers,
            "seconds": round(time.time() - t0, 1), "peak_rss_mb": round(mem.peak_mb),
            "start_methods": {k: sum(1 for m in unique if m["start_method"] == k)
                              for k in ("band", "anchor_level", "fallback")},
        }
    finally:
        shutil.rmtree(spill, ignore_errors=True)
