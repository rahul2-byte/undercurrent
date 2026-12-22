# /// script
# requires-python = ">=3.11"
# dependencies = ["pyarrow>=18", "huggingface-hub>=0.26"]
# ///
"""Download the training slice of the Polymarket trade dataset from Hugging Face.

What: fetches only the trades that fall in our two time windows, plus the full
market metadata table, from the public MIT-licensed dataset SII-WANGZJ/Polymarket_data.

Why this way: trades.parquet is 51 GB. Its row groups each cover a few days, and
the Parquet footer stores min/max timestamps per row group. So we read the footer,
download only the row groups that overlap our windows (HTTP range requests), and
filter rows inside them. That turns a 51 GB download into about 5 GB.

Resumable: each row group is written to its own part file (temp file, then rename),
and parts that already exist are skipped. Run it again after a failure.

Usage: uv run scripts/download_data.py [--data-dir DIR] [--dry-run] [--window NAME START END]
DIR defaults to $UNDERCURRENT_DATA, or data/ in this repo. `--window` fetches one other period (UTC
days, end excluded) into its own DIR, for example the unseen test period of decision 0016:
  uv run scripts/download_data.py --data-dir data/unseen --window autumn_2026 2026-09-01 2026-10-15
"""

from __future__ import annotations

import argparse
import json
import os
import time
from datetime import datetime, timezone
from pathlib import Path

import pyarrow as pa
import pyarrow.compute as pc
import pyarrow.parquet as pq
from huggingface_hub import HfFileSystem

DEFAULT_DATA_DIR = Path(__file__).resolve().parents[1] / "data"
REPO = "datasets/SII-WANGZJ/Polymarket_data"
REVISION = "v2026-12-14"  # pinned release tag, so the slice is reproducible
FOLDER = "2026-12-14"

# [start, end) in UTC. Recent window = newest contracts; 2024 window = US election case studies.
WINDOWS = {
    "recent_2026": ("2026-10-15", "2026-12-13"),
    "election_2024": ("2024-10-01", "2024-12-01"),
}


def to_unix(day: str) -> int:
    return int(datetime.strptime(day, "%Y-%m-%d").replace(tzinfo=timezone.utc).timestamp())


def windows_unix() -> list[tuple[str, int, int]]:
    return [(name, to_unix(a), to_unix(b)) for name, (a, b) in WINDOWS.items()]


def overlaps(lo: int, hi: int, wins: list[tuple[str, int, int]]) -> bool:
    return any(lo < end and hi >= start for _, start, end in wins)


def row_mask(ts: pa.Array, wins: list[tuple[str, int, int]]) -> pa.Array:
    mask = None
    for _, start, end in wins:
        m = pc.and_(pc.greater_equal(ts, start), pc.less(ts, end))
        mask = m if mask is None else pc.or_(mask, m)
    return mask


def fetch_markets(fs: HfFileSystem, out_dir: Path) -> dict:
    dest = out_dir / "markets.parquet"
    if not dest.exists():
        tmp = dest.with_suffix(".tmp")
        fs.get_file(f"{REPO}@{REVISION}/{FOLDER}/markets.parquet", str(tmp))
        os.replace(tmp, dest)
    return {"file": str(dest), "bytes": dest.stat().st_size}


def fetch_trades(fs: HfFileSystem, out_dir: Path, dry_run: bool) -> dict:
    parts_dir = out_dir / "trades"
    parts_dir.mkdir(parents=True, exist_ok=True)
    wins = windows_unix()
    path = f"{REPO}@{REVISION}/{FOLDER}/trades.parquet"
    with fs.open(path, "rb", block_size=64 << 20) as f:
        pf = pq.ParquetFile(f)
        md = pf.metadata
        ts_col = pf.schema_arrow.get_field_index("timestamp")
        wanted = []
        for i in range(md.num_row_groups):
            st = md.row_group(i).column(ts_col).statistics
            if st is None or not st.has_min_max or overlaps(st.min, st.max, wins):
                wanted.append(i)
        est_bytes = sum(md.row_group(i).total_byte_size for i in wanted)
        print(f"{len(wanted)} of {md.num_row_groups} row groups overlap the windows "
              f"(~{est_bytes / 1e9:.1f} GB uncompressed before row filtering)", flush=True)
        if dry_run:
            return {"row_groups": len(wanted), "dry_run": True}
        rows_total = 0
        t0 = time.time()
        for n, i in enumerate(wanted, 1):
            dest = parts_dir / f"part-{i:05d}.parquet"
            if dest.exists():
                rows_total += pq.ParquetFile(dest).metadata.num_rows
                continue
            for attempt in range(1, 4):
                try:
                    table = pf.read_row_group(i)
                    break
                except Exception as exc:  # network hiccup: retry this row group
                    print(f"row group {i} attempt {attempt} failed: {exc}", flush=True)
                    time.sleep(5 * attempt)
            else:
                raise RuntimeError(f"row group {i} failed 3 times; rerun to resume")
            table = table.filter(row_mask(table["timestamp"], wins))
            tmp = dest.with_suffix(".tmp")
            pq.write_table(table, tmp, compression="zstd")
            os.replace(tmp, dest)
            rows_total += table.num_rows
            rate = n / (time.time() - t0)
            print(f"[{n}/{len(wanted)}] rg {i}: {table.num_rows:,} rows kept, "
                  f"total {rows_total:,}, ~{(len(wanted) - n) / max(rate, 1e-9) / 60:.0f} min left",
                  flush=True)
    return {"row_groups": len(wanted), "rows": rows_total}


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--data-dir", default=os.environ.get("UNDERCURRENT_DATA", DEFAULT_DATA_DIR))
    ap.add_argument("--dry-run", action="store_true", help="only report what would be fetched")
    ap.add_argument("--window", nargs=3, metavar=("NAME", "START", "END"),
                    help="fetch this period instead of the two standard ones")
    args = ap.parse_args()
    if args.window:
        name, start, end = args.window
        WINDOWS.clear()
        WINDOWS[name] = (start, end)
    out_dir = Path(args.data_dir) / "raw"
    out_dir.mkdir(parents=True, exist_ok=True)
    fs = HfFileSystem()
    trades = fetch_trades(fs, out_dir, args.dry_run)
    if args.dry_run:
        return
    markets = fetch_markets(fs, out_dir)
    manifest = {
        "source": f"https://huggingface.co/{REPO}",
        "revision": REVISION,
        "license": "MIT",
        "windows_utc": WINDOWS,
        "trades": trades,
        "markets": markets,
        "fetched_utc": datetime.now(timezone.utc).isoformat(timespec="seconds"),
    }
    (out_dir / "manifest.json").write_text(json.dumps(manifest, indent=2))
    print("done:", json.dumps(manifest), flush=True)


if __name__ == "__main__":
    main()
