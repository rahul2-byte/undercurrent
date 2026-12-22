"""Storage of one live run, apart from the warehouse: data/live/<run name>/.

What it holds:
* `trades/<YYYYMMDDHH>.parquet`: the fills of each hour (schema `live.types.TRADE_SCHEMA`), kept
  for `retention_h` hours of event time (default 48). A file can hold a few seconds of the next
  hour, because it is cut at a batch boundary.
* `live.db`: SQLite in WAL mode, so the API can read while the engine writes.
* `checkpoint.pkl`: the engine's state at the last checkpoint, for restarting after a crash.

Schema of live.db (all times are unix seconds UTC):

    alerts(id TEXT PRIMARY KEY, type TEXT, market_id TEXT, created_ts INTEGER, event_ts INTEGER,
           updated_ts INTEGER, status TEXT, severity INTEGER, payload TEXT)
      type       'move' | 'order' | 'wash'
      created_ts event time at which the engine knew; never changes
      event_ts   when it happened: move start trade, order, or first fill of the wash group
      updated_ts event time of the last change
      status     'open' (may still change) | 'final' | 'withdrawn' (no longer supported)
      severity   1 (low) to 3 (high); 0 is not used
      payload    JSON; see engine_moves, engine_orders and engine_wash
    engine_state(id INTEGER PRIMARY KEY = 1, start_ts, last_block, last_ts, counters JSON,
                 updated_wall REAL)
      what has been processed, for readers. Not a resume point: after a crash the engine resumes
      from checkpoint.pkl, which can be older.
    health(minute INTEGER PRIMARY KEY, fills INTEGER, lag_s REAL, processing_s REAL,
           queue INTEGER)
      minute     the event-time minute boundary that closed; fills and processing seconds since
                 the previous row
    threads(id TEXT PRIMARY KEY, type, market_id, question, opened_ts, due_ts, closed_ts, status,
            p REAL, price REAL, result JSON)
      one prediction or observation (see live/threads.py). type 'forecast' | 'order' | 'surprise';
      status 'open' | 'true' | 'false' | 'void' | 'missed' | 'with' | 'against' | 'flat'
    posts(seq INTEGER PRIMARY KEY, thread_id, ts, wall REAL, kind, body JSON, prev, hash)
      what was said, in order. Only ever added to. `ts` is data time, `wall` the real clock when
      it was written, `hash` = sha256 of the previous post's hash and this post's content
    pulse(market_id TEXT PRIMARY KEY, question, ts, p REAL, price REAL, usd_1h REAL, moving INTEGER)
      the newest forecast of every market looked at
    ticks(market_id, minute, price REAL, PRIMARY KEY(market_id, minute))
      the price by minute in markets with an open thread, from 3 hours before it opened: the
      hourly trade files come too late for a chart of something that is happening now

Why this way: DuckDB allows one writing process only, SQLite in WAL mode lets readers in (design
decision 0011). Crash safety comes from idempotence, not from one big transaction: an alert's id
is derived from what it is about, so processing the same blocks again rewrites the same rows.
`created_ts` is kept from the first insert. Files are written under another name, synced and
renamed, and the database is synced before the checkpoint that relies on it is renamed.
"""

from __future__ import annotations

import hashlib
import json
import os
import pickle
import shutil
import sqlite3
import time
from datetime import UTC, datetime
from pathlib import Path

import pyarrow as pa
import pyarrow.parquet as pq

from undercurrent import config

RETENTION_H = 48
HEALTH_RETENTION_H = 7 * 24
MIN_FREE_GB = 25

SCHEMA = """
CREATE TABLE IF NOT EXISTS alerts(
  id TEXT PRIMARY KEY, type TEXT NOT NULL, market_id TEXT NOT NULL, created_ts INTEGER NOT NULL,
  event_ts INTEGER NOT NULL, updated_ts INTEGER NOT NULL, status TEXT NOT NULL,
  severity INTEGER NOT NULL, payload TEXT NOT NULL);
CREATE INDEX IF NOT EXISTS alerts_created ON alerts(created_ts);
CREATE INDEX IF NOT EXISTS alerts_type ON alerts(type, created_ts);
CREATE INDEX IF NOT EXISTS alerts_market ON alerts(market_id, created_ts);
CREATE TABLE IF NOT EXISTS engine_state(
  id INTEGER PRIMARY KEY CHECK (id = 1), start_ts INTEGER, last_block INTEGER, last_ts INTEGER,
  counters TEXT, updated_wall REAL);
CREATE TABLE IF NOT EXISTS health(
  minute INTEGER PRIMARY KEY, fills INTEGER, lag_s REAL, processing_s REAL, queue INTEGER);
CREATE TABLE IF NOT EXISTS threads(
  id TEXT PRIMARY KEY, type TEXT NOT NULL, market_id TEXT NOT NULL, question TEXT,
  opened_ts INTEGER NOT NULL, due_ts INTEGER, closed_ts INTEGER, status TEXT NOT NULL,
  p REAL, price REAL, result TEXT NOT NULL);
CREATE INDEX IF NOT EXISTS threads_opened ON threads(opened_ts);
CREATE TABLE IF NOT EXISTS posts(
  seq INTEGER PRIMARY KEY, thread_id TEXT NOT NULL, ts INTEGER NOT NULL, wall REAL NOT NULL,
  kind TEXT NOT NULL, body TEXT NOT NULL, prev TEXT NOT NULL, hash TEXT NOT NULL,
  UNIQUE(thread_id, kind, ts));
CREATE TABLE IF NOT EXISTS pulse(
  market_id TEXT PRIMARY KEY, question TEXT, ts INTEGER NOT NULL, p REAL NOT NULL,
  price REAL NOT NULL, usd_1h REAL NOT NULL, moving INTEGER NOT NULL);
CREATE TABLE IF NOT EXISTS ticks(
  market_id TEXT NOT NULL, minute INTEGER NOT NULL, price REAL NOT NULL,
  PRIMARY KEY(market_id, minute)) WITHOUT ROWID;
"""
THREAD_COLS = ("id", "type", "market_id", "question", "opened_ts", "due_ts", "closed_ts", "status",
               "p", "price")
PULSE_KEPT_S = 86_400


def post_hash(prev: str, thread_id: str, ts: int, wall: float, kind: str, body: str) -> str:
    """Fingerprint of a post: it covers the post's content and the post before it."""
    text = json.dumps([prev, thread_id, ts, wall, kind, body], separators=(",", ":"))
    return hashlib.sha256(text.encode()).hexdigest()


def verify(db: sqlite3.Connection) -> dict:
    """Recompute every fingerprint. `broken_at` is the first post that does not fit, or None."""
    prev, n = "", 0
    for seq, tid, ts, wall, kind, body, was, digest in db.execute(
            "SELECT seq, thread_id, ts, wall, kind, body, prev, hash FROM posts ORDER BY seq"):
        if was != prev or digest != post_hash(prev, tid, ts, wall, kind, body):
            return {"posts": n, "broken_at": seq, "last_hash": prev}
        prev, n = digest, n + 1
    return {"posts": n, "broken_at": None, "last_hash": prev}


def check_free_disk(path: Path, min_gb: float = MIN_FREE_GB) -> None:
    free = shutil.disk_usage(path).free / 1e9
    if free < min_gb:
        raise RuntimeError(f"only {free:.0f} GB free on {path}; the live engine keeps {min_gb} GB")


class Store:
    def __init__(
        self, run: str, root: Path | None = None, retention_h: int = RETENTION_H,
        min_free_gb: float = MIN_FREE_GB,
    ) -> None:
        if not run or "/" in run or run.startswith((".", "_")):
            raise ValueError(f"bad run name: {run!r}")
        self.dir = (root or config.live_dir()) / run
        self.trades_dir = self.dir / "trades"
        self.db_path = self.dir / "live.db"
        self.checkpoint_path = self.dir / "checkpoint.pkl"
        self.retention_h = retention_h
        self.min_free_gb = min_free_gb
        self.trades_dir.mkdir(parents=True, exist_ok=True)
        check_free_disk(self.dir, min_free_gb)
        self._open()

    def _open(self) -> None:
        self.db = sqlite3.connect(self.db_path)
        self.db.execute("PRAGMA journal_mode=WAL")
        self.db.execute("PRAGMA synchronous=NORMAL")
        self.db.executescript(SCHEMA)
        self.db.commit()

    def reset(self) -> None:
        """Delete this run's own output (database, trades, checkpoint) and start empty."""
        self.db.close()
        for p in [self.checkpoint_path, self.db_path, Path(f"{self.db_path}-wal"),
                  Path(f"{self.db_path}-shm"), *self.trades_dir.glob("*.parquet")]:
            p.unlink(missing_ok=True)
        self._open()

    # --- alerts, state, health ----------------------------------------------------------
    def upsert_alert(
        self, id: str, type: str, market_id: str, created_ts: int, event_ts: int,
        updated_ts: int, status: str, severity: int, payload: dict,
    ) -> None:
        self.db.execute(
            "INSERT INTO alerts VALUES (?,?,?,?,?,?,?,?,?) ON CONFLICT(id) DO UPDATE SET "
            "event_ts=excluded.event_ts, updated_ts=excluded.updated_ts, status=excluded.status,"
            " severity=excluded.severity, payload=excluded.payload",
            (id, type, market_id, int(created_ts), int(event_ts), int(updated_ts), status,
             int(severity), json.dumps(payload, sort_keys=True, separators=(",", ":"))))

    def withdraw_market(self, market_id: str, now: int, why: str) -> None:
        self.db.execute(
            "UPDATE alerts SET status='withdrawn', updated_ts=?, "
            "payload=json_set(payload, '$.withdrawn_reason', ?) "
            "WHERE market_id=? AND status!='withdrawn'", (int(now), why, market_id))

    def alerts(self) -> list[dict]:
        cur = self.db.execute("SELECT * FROM alerts ORDER BY created_ts, id")
        cols = [d[0] for d in cur.description]
        return [dict(zip(cols, r, strict=True)) for r in cur.fetchall()]

    def set_state(self, start_ts: int, last_block: int, last_ts: int, counters: dict) -> None:
        self.db.execute(
            "INSERT OR REPLACE INTO engine_state VALUES (1,?,?,?,?,?)",
            (start_ts, last_block, last_ts, json.dumps(counters, sort_keys=True), time.time()))

    def state(self) -> dict | None:
        cur = self.db.execute("SELECT * FROM engine_state")
        row = cur.fetchone()
        return dict(zip([d[0] for d in cur.description], row, strict=True)) if row else None

    def health(self, minute: int, fills: int, lag_s: float, processing_s: float,
               queue: int) -> None:
        self.db.execute("INSERT OR REPLACE INTO health VALUES (?,?,?,?,?)",
                        (minute, fills, lag_s, processing_s, queue))

    # --- threads ------------------------------------------------------------------------
    def upsert_thread(self, t: dict) -> None:
        self.db.execute(
            "INSERT OR REPLACE INTO threads VALUES (?,?,?,?,?,?,?,?,?,?,?)",
            (*(t[c] for c in THREAD_COLS), json.dumps(t["result"], sort_keys=True)))

    def add_post(self, thread_id: str, ts: int, kind: str, body: dict) -> bool:
        """Append a post. False when it is already there (the same blocks read again)."""
        if self.db.execute("SELECT 1 FROM posts WHERE thread_id=? AND kind=? AND ts=?",
                           (thread_id, kind, int(ts))).fetchone():
            return False
        last = self.db.execute("SELECT hash FROM posts ORDER BY seq DESC LIMIT 1").fetchone()
        prev, wall = last[0] if last else "", round(time.time(), 3)
        text = json.dumps(body, sort_keys=True, separators=(",", ":"))
        self.db.execute(
            "INSERT INTO posts(thread_id, ts, wall, kind, body, prev, hash) VALUES (?,?,?,?,?,?,?)",
            (thread_id, int(ts), wall, kind, text, prev,
             post_hash(prev, thread_id, int(ts), wall, kind, text)))
        return True

    def add_ticks(self, market_id: str, ticks: list[tuple[int, float]]) -> None:
        self.db.executemany("INSERT OR REPLACE INTO ticks VALUES (?,?,?)",
                            [(market_id, int(t), float(p)) for t, p in ticks])

    def set_pulse(self, market_id: str, question: str | None, ts: int, p: float, price: float,
                  usd_1h: float, moving: bool) -> None:
        self.db.execute("INSERT OR REPLACE INTO pulse VALUES (?,?,?,?,?,?,?)",
                        (market_id, question, int(ts), p, price, usd_1h, int(moving)))

    def commit(self) -> None:
        self.db.commit()

    # --- trades -------------------------------------------------------------------------
    def write_trades(self, hour_ts: int, tables: list[pa.Table]) -> None:
        """One file per closed hour; rewriting it gives the same file (idempotent)."""
        if not tables:
            return
        name = datetime.fromtimestamp(hour_ts, UTC).strftime("%Y%m%d%H")
        path = self.trades_dir / f"{name}.parquet"
        tmp = path.with_suffix(".parquet.tmp")
        pq.write_table(pa.concat_tables(tables), tmp, compression="zstd")
        self._replace(tmp, path)

    def _replace(self, tmp: Path, path: Path) -> None:
        """Put a finished file in its place: on disk first, then the rename."""
        fd = os.open(tmp, os.O_RDONLY)
        try:
            os.fsync(fd)
        finally:
            os.close(fd)
        tmp.replace(path)

    def prune(self, now_ts: int) -> None:
        """Drop trade files and health rows older than the retention windows."""
        cut = datetime.fromtimestamp(now_ts - self.retention_h * 3600, UTC).strftime("%Y%m%d%H")
        for p in self.trades_dir.glob("*.parquet"):
            if p.stem < cut:
                p.unlink()
        self.db.execute("DELETE FROM health WHERE minute < ?",
                        (now_ts - HEALTH_RETENTION_H * 3600,))
        self.db.execute("DELETE FROM pulse WHERE ts < ?", (now_ts - PULSE_KEPT_S,))
        check_free_disk(self.dir, self.min_free_gb)

    # --- checkpoint ---------------------------------------------------------------------
    def save_checkpoint(self, obj) -> None:
        tmp = self.checkpoint_path.with_suffix(".tmp")
        with open(tmp, "wb") as f:
            pickle.dump(obj, f, protocol=pickle.HIGHEST_PROTOCOL)
        self.db.commit()
        self.db.execute("PRAGMA wal_checkpoint(FULL)")
        self._replace(tmp, self.checkpoint_path)

    def load_checkpoint(self):
        """The saved state, or None. Only this program writes the file (it is a pickle)."""
        if not self.checkpoint_path.exists():
            return None
        with open(self.checkpoint_path, "rb") as f:
            return pickle.load(f)

    def close(self) -> None:
        self.db.commit()
        self.db.close()
