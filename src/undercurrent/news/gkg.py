"""Build a compact news title index from GDELT's raw 15-minute GKG files.

Why the raw files and not the DOC API: the search API answered HTTP 429 to nearly every request
from this connection, while the files on data.gdeltproject.org are plain static downloads that
GDELT publishes for bulk use (decision 0012). One file per 15 minutes, about 3-5 MB zipped. We
keep only what matching needs (seen time, URL, domain, title), one parquet file per day, so
about 100 GB of unzipped text becomes about 1 GB.

Behaviour: at most MAX_CONNECTIONS downloads at once; 5xx, network and broken-zip errors are
retried with doubling waits; HTTP 429 or 403 means the server does not want us, so the whole run
stops at once and says so (never worked around); HTTP 404 is recorded as a missing file (GDELT
has real gaps). Every finished file is written to disk before the next one, so an interrupted run
resumes at the first file it does not have.

`seen_ts` is the file's batch time: when GDELT's crawler processed the article, at 15-minute
granularity; publication is at or before it. Only the English feed is read (the translated feed
is a separate file series).
"""

from __future__ import annotations

import html
import io
import json
import re
import shutil
import threading
import time
import urllib.error
import urllib.request
import zipfile
from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, date, datetime, timedelta
from pathlib import Path

import pyarrow as pa
import pyarrow.parquet as pq

from undercurrent import config

BASE_URL = "https://data.gdeltproject.org/gdeltv2/"
USER_AGENT = "undercurrent-research/0.1 (local portfolio project)"
MAX_CONNECTIONS = 4
MAX_ATTEMPTS = 5
BACKOFF_START_S = 5.0
MIN_FREE_BYTES = 25 * 10**9
MAX_DAY_ERRORS = 12  # this many files of one day failing means the network is down: stop
REFUSED = (403, 429)
STEP_S = 900

# Whole days to fetch, inclusive: the move windows plus the 24 h before and 6 h after.
RANGES: dict[str, tuple[str, str]] = {
    "recent_2026": ("2026-10-14", "2026-12-13"),
    "election_2024": ("2024-09-30", "2024-12-02"),
}

SCHEMA = pa.schema([("seen_ts", pa.int64()), ("url", pa.string()), ("domain", pa.string()),
                    ("title", pa.string())])
_TITLE = re.compile(r"<PAGE_TITLE>(.*?)</PAGE_TITLE>", re.S)


class ServerRefused(RuntimeError):
    pass


class DownloadStopped(RuntimeError):
    pass


def day_stamps(day: date) -> list[str]:
    start = datetime(day.year, day.month, day.day, tzinfo=UTC)
    return [f"{start + timedelta(seconds=i * STEP_S):%Y%m%d%H%M%S}" for i in range(86400 // STEP_S)]


def stamp_ts(stamp: str) -> int:
    return int(datetime.strptime(stamp, "%Y%m%d%H%M%S").replace(tzinfo=UTC).timestamp())


def days(first: str, last: str) -> list[date]:
    a, b = date.fromisoformat(first), date.fromisoformat(last)
    return [a + timedelta(days=i) for i in range((b - a).days + 1)]


def parse_gkg(raw: bytes, stamp: str) -> tuple[list[tuple[int, str, str, str]], int]:
    """(rows of (seen_ts, url, domain, title), total records) from one zipped GKG file.

    Columns used: 1 = batch date, 3 = source domain, 4 = document URL, last = extras XML with the
    page title. Records without a web URL or a title cannot be matched and are not kept."""
    out: list[tuple[int, str, str, str]] = []
    total = 0
    with zipfile.ZipFile(io.BytesIO(raw)) as z, z.open(z.namelist()[0]) as f:
        for line in f:  # one record at a time: the unzipped file is never held whole
            cols = line.decode("utf-8", "replace").rstrip("\r\n").split("\t")
            if len(cols) < 6:
                continue
            total += 1
            m = _TITLE.search(cols[-1])
            if not m or not cols[4].startswith("http"):
                continue
            title = " ".join(html.unescape(html.unescape(m.group(1))).split())
            if not title:
                continue
            try:
                seen = stamp_ts(cols[1])
            except ValueError:
                seen = stamp_ts(stamp)
            out.append((seen, cols[4], cols[3], title))
    return out, total


def _urlopen(url: str) -> tuple[int, bytes]:
    req = urllib.request.Request(url, headers={"User-Agent": USER_AGENT})
    try:
        with urllib.request.urlopen(req, timeout=90) as r:
            return r.status, r.read()
    except urllib.error.HTTPError as e:
        return e.code, b""


def _write(table: pa.Table, path: Path) -> None:
    tmp = path.with_suffix(".tmp")
    pq.write_table(table, tmp, compression="zstd")
    tmp.replace(path)


def _table(rows: list[tuple[int, str, str, str]]) -> pa.Table:
    cols = list(zip(*rows, strict=True)) if rows else [[], [], [], []]
    return pa.table([pa.array(c, type=f.type) for c, f in zip(cols, SCHEMA, strict=True)],
                    schema=SCHEMA)


class Downloader:
    def __init__(self, root: Path | None = None, opener=_urlopen, sleep=time.sleep, log=print):
        self.root = root or config.gkg_dir()
        self._open = opener
        self._sleep = sleep
        self.log = log
        self.stop = threading.Event()
        self.refusal: str | None = None
        self.bytes = 0
        self._lock = threading.Lock()

    def fetch(self, stamp: str) -> dict:
        """One file -> {"status": ok|missing|bad|error|skipped, ...}. Sets `stop` on refusal."""
        url = f"{BASE_URL}{stamp}.gkg.csv.zip"
        wait = BACKOFF_START_S
        last = ""
        for attempt in range(1, MAX_ATTEMPTS + 1):
            if self.stop.is_set():
                return {"status": "skipped"}
            broken_zip = False
            try:
                status, body = self._open(url)
                if status in REFUSED:
                    self.refusal = f"HTTP {status} for {url}"
                    self.stop.set()
                    return {"status": "skipped"}
                if status == 404:
                    return {"status": "missing"}
                if status == 200:
                    rows, total = parse_gkg(body, stamp)
                    with self._lock:
                        self.bytes += len(body)
                    return {"status": "ok", "rows": rows, "records": total}
                last = f"HTTP {status}"
            except (zipfile.BadZipFile, IndexError) as e:
                broken_zip, last = True, f"broken zip: {e}"
            except Exception as e:  # network errors of many kinds: retry, then leave for later
                last = f"{type(e).__name__}: {e}"
            if attempt < MAX_ATTEMPTS:
                self._sleep(wait)
                wait *= 2
        self.log(f"{stamp}: gave up after {MAX_ATTEMPTS} attempts ({last})")
        return {"status": "bad" if broken_zip else "error", "error": last}

    def _part(self, day_dir: Path, stamp: str) -> Path:
        return day_dir / f"{stamp}.parquet"

    def _one(self, day_dir: Path, stamp: str) -> dict:
        res = self.fetch(stamp)
        if res["status"] == "ok":
            _write(_table(res["rows"]), self._part(day_dir, stamp))
            res = {"status": "ok", "records": res["records"], "titles": len(res["rows"])}
        if res["status"] in ("ok", "missing", "bad"):
            (day_dir / f"{stamp}.json").write_text(json.dumps(res))
        return res

    def run_day(self, day: date, pool: ThreadPoolExecutor) -> dict:
        name = f"{day:%Y%m%d}"
        manifest = self.root / f"{name}.json"
        if manifest.exists() and (self.root / f"{name}.parquet").exists():
            return {"day": name, "cached": True, **json.loads(manifest.read_text())["summary"]}
        if shutil.disk_usage(self.root).free < MIN_FREE_BYTES:
            raise DownloadStopped("less than 25 GB of disk free: stopping")
        day_dir = self.root / "parts" / name
        day_dir.mkdir(parents=True, exist_ok=True)
        stamps = day_stamps(day)
        todo = [s for s in stamps if not (day_dir / f"{s}.json").exists()]
        results = list(pool.map(lambda s: self._one(day_dir, s), todo))
        if self.refusal:
            raise ServerRefused(self.refusal)
        errors = sum(r["status"] == "error" for r in results)
        if errors >= MAX_DAY_ERRORS:
            raise DownloadStopped(f"{errors} files of {name} failed: stopping, rerun later")
        if errors:
            return {"day": name, "incomplete": errors}
        return {"day": name, **self._compact(name, day_dir, stamps)}

    def _compact(self, name: str, day_dir: Path, stamps: list[str]) -> dict:
        """Merge a finished day's parts into one parquet file plus a manifest."""
        files = {s: json.loads((day_dir / f"{s}.json").read_text()) for s in stamps}
        parts = [pq.read_table(self._part(day_dir, s)) for s in stamps
                 if files[s]["status"] == "ok"]
        table = pa.concat_tables(parts) if parts else _table([])
        _write(table, self.root / f"{name}.parquet")
        summary = {
            "files_ok": sum(f["status"] == "ok" for f in files.values()),
            "missing": [s for s, f in files.items() if f["status"] == "missing"],
            "bad": [s for s, f in files.items() if f["status"] == "bad"],
            "records": sum(f.get("records", 0) for f in files.values()),
            "titles": table.num_rows,
        }
        (self.root / f"{name}.json").write_text(json.dumps({"summary": summary}))
        shutil.rmtree(day_dir)  # our own temporary parts, now inside the day file
        return summary

    def run(self, ranges: list[str]) -> dict:
        self.root.mkdir(parents=True, exist_ok=True)
        t0 = time.time()
        stats = {"files_ok": 0, "missing": 0, "bad": 0, "incomplete": 0, "titles": 0,
                 "days": 0, "stopped": None}
        with ThreadPoolExecutor(MAX_CONNECTIONS) as pool:
            try:
                for rng in ranges:
                    for day in days(*RANGES[rng]):
                        r = self.run_day(day, pool)
                        stats["days"] += 1
                        stats["files_ok"] += r.get("files_ok", 0)
                        stats["missing"] += len(r.get("missing", []))
                        stats["bad"] += len(r.get("bad", []))
                        stats["incomplete"] += r.get("incomplete", 0)
                        stats["titles"] += r.get("titles", 0)
                        self.log(f"{datetime.now(UTC):%H:%M:%S} {rng} {r['day']} "
                                 f"ok={r.get('files_ok')} missing={len(r.get('missing', []))} "
                                 f"incomplete={r.get('incomplete', 0)} titles={r.get('titles')} "
                                 f"{'(cached)' if r.get('cached') else ''} "
                                 f"downloaded={self.bytes / 1e9:.2f}GB "
                                 f"elapsed={(time.time() - t0) / 60:.1f}min")
            except ServerRefused as e:
                stats["stopped"] = f"server refused: {e}"
            except DownloadStopped as e:
                stats["stopped"] = str(e)
        stats["minutes"] = round((time.time() - t0) / 60, 1)
        stats["bytes_downloaded"] = self.bytes
        self.log(json.dumps(stats))
        return stats


def coverage(root: Path | None = None) -> dict:
    """What the index holds: per range, days and files present, missing and bad."""
    root = root or config.gkg_dir()
    out = {}
    for rng, (first, last) in RANGES.items():
        c = {"days": len(days(first, last)), "days_done": 0, "files_expected": 0, "files_ok": 0,
             "files_missing": 0, "files_bad": 0, "titles": 0}
        for day in days(first, last):
            c["files_expected"] += 86400 // STEP_S
            p = root / f"{day:%Y%m%d}.json"
            if not p.exists():
                continue
            s = json.loads(p.read_text())["summary"]
            c["days_done"] += 1
            c["files_ok"] += s["files_ok"]
            c["files_missing"] += len(s["missing"])
            c["files_bad"] += len(s["bad"])
            c["titles"] += s["titles"]
        out[rng] = c
    return out
