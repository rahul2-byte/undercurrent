"""Read-only endpoints for the live board: its runs, its record, its threads, one thread with its
posts, and the check that no post was edited.

What: reads each run's SQLite database (`data/live/<run>/live.db`, tables in `live/store.py`) and
its status file. Nothing here writes, and nothing here talks to the chain.

Why this way: the record counts right and wrong forecasts alike, and the moves that had no
forecast. A hit is known within minutes and a failure only after 6 hours, so a running share would
flatter the model: the share counts only forecasts whose time is up. The same rule gives the share
of the control markets, drawn at random when each forecast was written. On a run that follows the
chain only forecasts written within five minutes of their trades count: one written while catching
up on old blocks could not have been read in time by anybody.

The engine is the only writer, so the database is opened read-only; a run that does not exist or
has no tables yet is an empty answer. Anyone can create a market with any text, so questions are
untrusted: control characters are removed and long text is cut.
"""

from __future__ import annotations

import json
import sqlite3
import time
import unicodedata
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path
from statistics import median
from typing import Annotated, Literal

from fastapi import APIRouter, HTTPException, Query
from pydantic import BaseModel

from undercurrent import config
from undercurrent.api.routes import Db
from undercurrent.live import runner
from undercurrent.live.forecast import SPEAK_AT
from undercurrent.live.store import THREAD_COLS, verify
from undercurrent.live.threads import GRACE_S
from undercurrent.trades.core import HORIZON_S

router = APIRouter()

STALLED_S = 180  # a running engine that has read nothing for this long is stalled
MAX_TEXT = 300
LIVE_WITHIN_S = 300
PULSE_FRESH_S = 3600
COLS = ", ".join(f"t.{c}" for c in (*THREAD_COLS, "result"))
FIRST = """(SELECT wall - ts FROM posts WHERE thread_id = t.id ORDER BY seq LIMIT 1),
           (SELECT count(*) FROM posts WHERE thread_id = t.id),
           (SELECT max(ts) FROM posts WHERE thread_id = t.id)"""


class LiveRun(BaseModel):
    name: str
    source: str  # live | replay
    engine: str
    last_ts: int | None


class Thread(BaseModel):
    id: str
    type: Literal["forecast", "order", "surprise", "control"]
    market_id: str
    question: str | None
    opened_ts: int
    due_ts: int | None
    closed_ts: int | None
    status: str  # open | true | false | void | missed | with | against | flat
    p: float | None
    price: float | None
    result: dict
    in_time: bool  # written while it was news (always true in a replay)
    posts: int
    updated_ts: int
    market_known: bool


class Post(BaseModel):
    seq: int
    ts: int
    wall: float
    kind: str
    body: dict
    hash: str


class ThreadDetail(BaseModel):
    thread: Thread
    posts: list[Post]
    prices: list[tuple[int, float]]


class Record(BaseModel):
    open: int = 0
    true: int = 0
    false: int = 0
    void: int = 0
    missed: int = 0  # moves that had no forecast
    late: int = 0  # forecasts written while catching up: not counted anywhere above
    due_true: int = 0  # of the forecasts whose time is up
    due_false: int = 0
    precision: float | None = None  # due_true / (due_true + due_false)
    control_true: int = 0  # the same for the control markets
    control_false: int = 0
    control_rate: float | None = None
    recall: float | None = None
    lead_median_s: int | None = None
    kinds: dict[str, int] = {}  # how the moves behind the true forecasts turned out
    orders: dict[str, int] = {}  # open | with | against | flat


class Pulse(BaseModel):
    market_id: str
    question: str | None
    ts: int
    p: float
    price: float
    usd_1h: float
    moving: bool
    has_thread: bool


class Board(BaseModel):
    run: str | None
    source: str | None
    engine: str  # running | warming | stalled | stopped
    last_ts: int | None
    phase: str | None = None  # warming | catching_up | live | replaying | finished
    behind_s: int | None = None  # live only: how far the data is behind the clock
    speak_at: float = SPEAK_AT
    markets_watched: int = 0
    record: Record = Record()
    pulse: list[Pulse] = []
    posts: int = 0


# --- reading a run -----------------------------------------------------------------------------


def clean(text: str) -> str:
    """Untrusted text made safe to show: no control or formatting characters, one line, short."""
    kept = "".join(" " if unicodedata.category(c)[0] in "CZ" else c for c in text[: 4 * MAX_TEXT])
    out = " ".join(kept.split())
    return out if len(out) <= MAX_TEXT else out[: MAX_TEXT - 1] + "…"


def _clean_tree(value):
    if isinstance(value, str):
        return clean(value)
    if isinstance(value, list):
        return [_clean_tree(v) for v in value]
    if isinstance(value, dict):
        return {clean(str(k)): _clean_tree(v) for k, v in value.items()}
    return value


def _runs() -> list[str]:
    root = config.live_dir()
    if not root.is_dir():
        return []
    return sorted(p.name for p in root.iterdir()
                  if p.is_dir() and runner.RUN_NAME.match(p.name)
                  and ((p / "live.db").exists() or (p / "runner.json").exists()))


@contextmanager
def _db(run: str | None) -> Iterator[sqlite3.Connection | None]:
    path = config.live_dir() / run / "live.db" if run else None
    if path is None or not path.exists():
        yield None
        return
    try:
        con = sqlite3.connect(f"{path.resolve().as_uri()}?mode=ro", uri=True, timeout=2)
    except sqlite3.Error:
        yield None
        return
    try:
        yield con
    finally:
        con.close()


def _query(con: sqlite3.Connection | None, sql: str, params: list | tuple = ()) -> list[tuple]:
    if con is None:
        return []
    try:
        return con.execute(sql, params).fetchall()
    except sqlite3.Error:  # being reset, or no tables yet
        return []


def _engine_state(run: str) -> tuple | None:
    with _db(run) as con:
        found = _query(con, "SELECT start_ts, last_block, last_ts, counters, updated_wall "
                            "FROM engine_state")
    return found[0] if found else None


def _engine(directory: Path, meta: dict, updated_wall: float | None, now: float) -> str:
    if not runner.is_locked(directory):
        return "stopped"
    if meta.get("phase") == "warming":
        return "warming"
    seen = max(meta.get("last_batch_wall") or 0, meta.get("phase_since_wall") or 0,
               updated_wall or 0)
    return "stalled" if now - seen > STALLED_S else "running"


def _summary(run: str) -> dict:
    """Source and engine state of one run."""
    directory = config.live_dir() / run
    meta = runner.read_meta(directory)
    state = _engine_state(run)
    updated = state[4] if state else None
    return {"name": run, "meta": meta, "state": state,
            "source": "live" if meta.get("source") == "polygon" else "replay",
            "engine": _engine(directory, meta, updated, time.time()),
            "wall": max(updated or 0, meta.get("last_batch_wall") or 0,
                        meta.get("phase_since_wall") or 0)}


def _pick(run: str | None) -> str | None:
    """The run asked for, if it exists; without one, a running run (live first), else the
    newest."""
    names = _runs()
    if run is not None:
        return run if run in names else None
    if not names:
        return None
    found = [_summary(n) for n in names]
    return max(found, key=lambda s: (s["engine"] != "stopped", s["source"] == "live",
                                     s["wall"]))["name"]


def _last_ts(s: dict) -> int | None:
    return s["state"][2] if s["state"] else None


def _behind(s: dict) -> int | None:
    last = _last_ts(s) or s["meta"].get("last_ts")
    if s["source"] != "live" or not last:
        return None
    return max(0, int(time.time() - (s["meta"].get("clock_offset_s") or 0) - last))


def _known_markets(db, ids: set[str]) -> set[str]:
    if not ids:
        return set()
    marks = ", ".join("?" for _ in ids)
    return {r[0] for r in db.execute(f"SELECT id FROM markets WHERE id IN ({marks})",
                                     sorted(ids)).fetchall()}


def _thread(row: tuple, replay: bool, known: set[str]) -> Thread:
    *cols, result, delay, posts, updated = row
    t = dict(zip(THREAD_COLS, cols, strict=True))
    t["question"] = clean(t["question"]) if t["question"] else None
    return Thread(**t, result=_clean_tree(json.loads(result)), posts=posts,
                  in_time=replay or (delay is not None and delay <= LIVE_WITHIN_S),
                  updated_ts=updated or t["opened_ts"], market_known=t["market_id"] in known)


def _record(threads: list[Thread], last_ts: int) -> Record:
    r, leads = Record(), []
    for t in threads:
        due = t.opened_ts + HORIZON_S + GRACE_S <= last_ts and t.status in ("true", "false")
        if t.type == "control":
            if due and t.in_time:
                name = f"control_{t.status}"
                setattr(r, name, getattr(r, name) + 1)
        elif t.type == "order":
            r.orders[t.status] = r.orders.get(t.status, 0) + 1
        elif not t.in_time:
            r.late += t.type == "forecast"
        elif t.type == "surprise":
            r.missed += t.status == "missed"
        else:
            setattr(r, t.status, getattr(r, t.status) + 1)
            if due:
                setattr(r, f"due_{t.status}", getattr(r, f"due_{t.status}") + 1)
            if t.status == "true":
                if due:
                    leads.append(t.result.get("lead_s", 0))
                kind = t.result.get("kind", "pending")
                r.kinds[kind] = r.kinds.get(kind, 0) + 1
    if r.due_true + r.due_false:
        r.precision = r.due_true / (r.due_true + r.due_false)
    if r.control_true + r.control_false:
        r.control_rate = r.control_true / (r.control_true + r.control_false)
    if r.true + r.missed:
        r.recall = r.true / (r.true + r.missed)
    r.lead_median_s = int(median(leads)) if leads else None
    return r


@router.get("/live/runs", response_model=list[LiveRun])
def runs() -> list[LiveRun]:
    found = [_summary(name) for name in _runs()]
    return [LiveRun(name=s["name"], source=s["source"], engine=s["engine"], last_ts=_last_ts(s))
            for s in found]


@router.get("/live/board", response_model=Board)
def board(run: str | None = None) -> Board:
    """The record so far and the newest forecast of every market looked at in the last hour."""
    name = _pick(run)
    if name is None:
        return Board(run=run, source=None, engine="stopped", last_ts=None)
    s = _summary(name)
    replay = s["source"] == "replay"
    last = _last_ts(s)
    counters = json.loads(s["state"][3]) if s["state"] and s["state"][3] else {}
    with _db(name) as con:
        found = [_thread(r, replay, set()) for r in _query(con, f"SELECT {COLS}, {FIRST} "
                                                                "FROM threads t")]
        pulse = _query(con, "SELECT market_id, question, ts, p, price, usd_1h, moving FROM pulse "
                            "WHERE ts > ? ORDER BY p DESC", [(last or 0) - PULSE_FRESH_S])
        posts = _query(con, "SELECT count(*) FROM posts")
    active = {t.market_id for t in found if t.type == "forecast" and t.status == "open"}
    return Board(
        run=name, source=s["source"], engine=s["engine"], last_ts=last,
        phase=s["meta"].get("phase"), behind_s=_behind(s),
        markets_watched=counters.get("markets_watched", len(pulse)),
        record=_record(found, last or 0),
        posts=posts[0][0] if posts else 0,
        pulse=[Pulse(market_id=m, question=clean(q) if q else None, ts=ts, p=p, price=price,
                     usd_1h=usd, moving=bool(moving), has_thread=m in active)
               for m, q, ts, p, price, usd, moving in pulse])


@router.get("/live/threads", response_model=list[Thread])
def threads(
    db: Db,
    run: str | None = None,
    type: Literal["forecast", "order", "surprise"] | None = None,
    status: Annotated[str | None, Query(max_length=40)] = None,
    market: Annotated[str | None, Query(max_length=80)] = None,
    limit: Annotated[int, Query(ge=1, le=300)] = 60,
    offset: Annotated[int, Query(ge=0)] = 0,
) -> list[Thread]:
    """Newest first, without the controls. `status` takes several, separated by commas."""
    name = _pick(run)
    if name is None:
        return []
    where, params = ["t.type != 'control'"], []
    if type:
        where.append("t.type = ?")
        params.append(type)
    if status:
        wanted = status.split(",")
        where.append(f"t.status IN ({', '.join('?' * len(wanted))})")
        params += wanted
    if market:
        where.append("t.market_id = ?")
        params.append(market)
    with _db(name) as con:
        rows = _query(con, f"SELECT {COLS}, {FIRST} FROM threads t WHERE {' AND '.join(where)} "
                           "ORDER BY t.opened_ts DESC, t.id LIMIT ? OFFSET ?",
                      [*params, limit, offset])
    known = _known_markets(db, {r[2] for r in rows})
    replay = _summary(name)["source"] == "replay"
    return [_thread(r, replay, known) for r in rows]


@router.get("/live/threads/{thread_id}", response_model=ThreadDetail)
def thread(thread_id: str, db: Db, run: str | None = None) -> ThreadDetail:
    name = _pick(run)
    with _db(name) as con:
        rows = _query(con, f"SELECT {COLS}, {FIRST} FROM threads t WHERE t.id = ?", [thread_id])
        if not rows:
            raise HTTPException(status_code=404, detail="no such thread")
        posts = _query(con, "SELECT seq, ts, wall, kind, body, hash FROM posts WHERE thread_id = ? "
                            "ORDER BY seq", [thread_id])
        mid, opened, due = rows[0][2], rows[0][4], rows[0][5]
        prices = _query(con, "SELECT minute, price FROM ticks WHERE market_id = ? AND minute "
                             "BETWEEN ? AND ? ORDER BY minute",
                        [mid, opened - 3 * 3600, (due or opened + HORIZON_S) + 3600])
    return ThreadDetail(
        thread=_thread(rows[0], _summary(name)["source"] == "replay", _known_markets(db, {mid})),
        posts=[Post(seq=s, ts=ts, wall=w, kind=k, body=_clean_tree(json.loads(b)), hash=h)
               for s, ts, w, k, b, h in posts],
        prices=prices)


@router.get("/live/verify")
def verify_log(run: str | None = None) -> dict:
    """Recompute the fingerprint of every post."""
    with _db(_pick(run)) as con:
        if con is None or not _query(con, "SELECT 1 FROM posts LIMIT 1"):
            return {"posts": 0, "broken_at": None, "last_hash": ""}
        return verify(con)
