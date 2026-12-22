"""Real block times for trades whose source timestamps are wrong.

What: the public dataset gives every trade a time, but for 2024 that time was partly made up: where
the source had no block time it assumed 2 seconds per block. Polygon then needed about 2.13 to 2.15,
so its clock fell up to 11.6 hours behind and jumped forward again at a round block number. This
module reads real block times from public Polygon nodes and rewrites the trades of that window.

Why this way:
* The block number of every trade is right (decoded chain logs match the dataset row by row), so
  the chain itself can say when a trade happened. Nothing has to be guessed.
* One real time per 250 blocks (about 9 minutes), with a straight line between them. Asking for all
  2.5 million blocks would take a day; `check` measures the error of the line on other blocks.
* The corrected trades replace the raw parts, and the originals are kept in `raw/original_times/`.
  Everything after the raw files (warehouse, detectors, site) then needs no special case.
"""

from __future__ import annotations

import json
import os
import shutil
import time
from collections.abc import Callable
from datetime import UTC, datetime
from pathlib import Path

import numpy as np
import pyarrow as pa
import pyarrow.compute as pc
import pyarrow.parquet as pq

from undercurrent import config
from undercurrent.live.chain import HttpTransport, RpcError

# Public nodes that answer 50 blocks in one request (checked 2026-12-22).
NODES = ("https://polygon-bor-rpc.publicnode.com", "https://1rpc.io/matic")
BATCH = 50
STEP = 250  # blocks between two real times
WINDOW = "election_2024"  # the window with invented times; the others match the chain exactly
TRIES = 6


def anchors_path() -> Path:
    return config.data_dir() / "raw" / "block_times.parquet"


def originals_dir() -> Path:
    return config.data_dir() / "raw" / "original_times"


def ask(blocks: list[int], transport: Callable = None, pause: float = 0.2) -> dict[int, int]:
    """The real time of each block. Changes node after an error, gives up after `TRIES`."""
    transport = transport or HttpTransport()
    out: dict[int, int] = {}
    for i in range(0, len(blocks), BATCH):
        part = blocks[i:i + BATCH]
        payload = json.dumps([
            {"jsonrpc": "2.0", "id": k, "method": "eth_getBlockByNumber", "params": [hex(b), False]}
            for k, b in enumerate(part)]).encode()
        for attempt in range(TRIES):
            try:
                answer = transport(NODES[attempt % len(NODES)], payload, 25)
                if not isinstance(answer, list):
                    raise RpcError(str(answer)[:200])
                got = {part[a["id"]]: int(a["result"]["timestamp"], 16)
                       for a in answer if a.get("result")}
                if len(got) != len(part):
                    raise RpcError(f"{len(got)} of {len(part)} blocks answered")
                break
            except RpcError as err:
                if attempt == TRIES - 1:
                    raise
                time.sleep(max(pause * 5 * (attempt + 1), err.retry_after or 0))
        out |= got
        time.sleep(pause)
    return out


def fetch(first: int, last: int, step: int = STEP, transport: Callable = None, log=print,
          pause: float = 0.2) -> Path:
    """Real times for every `step`-th block around [first, last]. Continues where it stopped."""
    path = anchors_path()
    want = list(range(first // step * step, last + step, step))
    have = {}
    if path.exists():
        t = pq.read_table(path)
        have = dict(zip(t["block"].to_pylist(), t["ts"].to_pylist(), strict=True))
    todo = [b for b in want if b not in have]
    transport = transport or HttpTransport()
    for i in range(0, len(todo), BATCH * 20):
        have |= ask(todo[i:i + BATCH * 20], transport, pause)
        blocks = sorted(have)
        path.parent.mkdir(parents=True, exist_ok=True)
        tmp = path.with_suffix(".tmp")
        pq.write_table(pa.table({"block": pa.array(blocks, pa.int64()),
                                 "ts": pa.array([have[b] for b in blocks], pa.int64())}), tmp)
        tmp.replace(path)
        log(f"  block times: {min(i + BATCH * 20, len(todo)):,} of {len(todo):,}")
    return path


def real_times(blocks: np.ndarray, anchor_block: np.ndarray, anchor_ts: np.ndarray) -> np.ndarray:
    """Time of each block, on a straight line between the two real times around it."""
    if len(blocks) and (blocks.min() < anchor_block[0] or blocks.max() > anchor_block[-1]):
        raise ValueError("a block lies outside the fetched block times")
    if (np.diff(anchor_ts) <= 0).any() or (np.diff(anchor_block) <= 0).any():
        raise ValueError("block times must increase")
    return np.round(np.interp(blocks, anchor_block, anchor_ts)).astype(np.int64)


def _bounds(path: Path, name: str) -> tuple[int, int]:
    """Smallest and largest value of a column, from the file's own statistics."""
    meta = pq.ParquetFile(path).metadata
    i = meta.schema.to_arrow_schema().names.index(name)
    stats = [meta.row_group(k).column(i).statistics for k in range(meta.num_row_groups)]
    return min(s.min for s in stats), max(s.max for s in stats)


def parts(window: str = WINDOW) -> list[Path]:
    """Raw trade parts that hold trades of the window."""
    lo, hi = config.WINDOW_BOUNDS[window]
    found = []
    for p in sorted(Path(config.trades_glob()).parent.glob("part-*.parquet")):
        first, last = _bounds(p, "timestamp")
        if first < hi and last >= lo:
            found.append(p)
    return found


def _keep(p: Path, original: Path) -> None:
    """A second name for the untouched file. The part itself stays in place until the corrected
    one replaces it in a single step, so an interruption at any point loses nothing."""
    try:
        os.link(p, original)
    except OSError:  # a file system without hard links
        tmp = original.with_suffix(".tmp")
        shutil.copy2(p, tmp)
        tmp.replace(original)


def rewrite(files: list[Path], anchor_block: np.ndarray, anchor_ts: np.ndarray) -> dict:
    """Write the corrected parts; keep each original once. Safe to run again: it always starts
    from the original. Returns how far the source was off."""
    keep = originals_dir()
    keep.mkdir(parents=True, exist_ok=True)
    rows, shift_min, shift_max, off_1m, off_1h = 0, 0, 0, 0, 0
    for p in files:
        original = keep / p.name
        if not original.exists():
            _keep(p, original)
        t = pq.read_table(original)
        old = t["timestamp"].to_numpy().astype(np.int64)
        new = real_times(t["block_number"].to_numpy().astype(np.int64), anchor_block, anchor_ts)
        i = t.schema.get_field_index("timestamp")
        t = t.set_column(i, t.schema.field(i), pc.cast(pa.array(new), t.schema.field(i).type))
        tmp = p.with_suffix(".tmp")
        pq.write_table(t, tmp, compression="zstd")
        tmp.replace(p)
        d = new - old
        rows += len(d)
        shift_min, shift_max = min(shift_min, int(d.min())), max(shift_max, int(d.max()))
        off_1m += int((np.abs(d) > 120).sum())
        off_1h += int((np.abs(d) > 3600).sum())
    return {"trades": rows, "shift_min_s": shift_min, "shift_max_s": shift_max,
            "off_over_2_min": off_1m / max(rows, 1), "off_over_1_h": off_1h / max(rows, 1)}


def clock(files: list[Path], anchor_block: np.ndarray, anchor_ts: np.ndarray,
          points: int = 400) -> list[list[int]]:
    """How far the source's clock was behind over time, for a chart: [real time, seconds behind].
    Evenly spread blocks, plus both sides of every jump so that a jump stays a vertical line."""
    seen = [pq.read_table(p, columns=["block_number", "timestamp"]) for p in files]
    block = np.concatenate([t["block_number"].to_numpy().astype(np.int64) for t in seen])
    old = np.concatenate([t["timestamp"].to_numpy().astype(np.int64) for t in seen])
    block, first = np.unique(block, return_index=True)
    real = real_times(block, anchor_block, anchor_ts)
    behind = real - old[first]
    jump = np.flatnonzero(np.abs(np.diff(behind)) > 1800)
    even = np.linspace(0, len(block) - 1, min(points, len(block))).astype(int)
    keep = np.unique(np.concatenate([even, jump, jump + 1]))
    return [[int(real[i]), int(behind[i])] for i in keep]


def check(files: list[Path], n: int = 200, transport: Callable = None, seed: int = 0) -> dict:
    """The error of our times against the chain on `n` random blocks that hold trades."""
    rng = np.random.default_rng(seed)
    block, ts = [], []
    for p in files:
        t = pq.read_table(p, columns=["block_number", "timestamp"])
        pick = rng.integers(0, t.num_rows, max(n // len(files), 1))
        block += t["block_number"].to_numpy()[pick].astype(np.int64).tolist()
        ts += t["timestamp"].to_numpy()[pick].astype(np.int64).tolist()
    real = ask(sorted(set(block)), transport)
    e = np.abs(np.array([t - real[b] for b, t in zip(block, ts, strict=True)]))
    return {"blocks": len(e), "median_s": float(np.median(e)), "p99_s": float(np.quantile(e, 0.99)),
            "max_s": int(e.max())}


def fix(step: int = STEP, transport: Callable = None, log=print) -> dict:
    """Fetch, rewrite and check the 2024 window; the summary goes to derived/eval."""
    files = parts()
    if not files:
        raise RuntimeError("no raw trades of the 2024 window; run scripts/download_data.py first")
    source = [originals_dir() / p.name if (originals_dir() / p.name).exists() else p
              for p in files]
    ranges = [_bounds(p, "block_number") for p in source]
    before = check(source, transport=transport)
    log(f"source times against the chain: {before}")
    fetch(min(r[0] for r in ranges), max(r[1] for r in ranges), step, transport, log)
    t = pq.read_table(anchors_path())
    change = rewrite(files, t["block"].to_numpy(), t["ts"].to_numpy())
    others = [p for p in sorted(Path(config.trades_glob()).parent.glob("part-*.parquet"))
              if p not in files]
    result = {"generated_at": datetime.now(UTC).isoformat(timespec="seconds"), "window": WINDOW,
              "blocks_between_real_times": step, "source_error": before, **change,
              "error_after": check(files, transport=transport, seed=1),
              "other_windows_error": check(others, transport=transport) if others else None,
              "clock": clock([originals_dir() / p.name for p in files],
                             t["block"].to_numpy(), t["ts"].to_numpy())}
    out = config.eval_path("block_times")
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(result, indent=1))
    return result
