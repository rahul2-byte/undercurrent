"""Read-only endpoints for the live layer: runs, status, the alert feed, one alert, health, and
the live, chain and drift evaluation files.

What: reads each run's SQLite database (`data/live/<run>/live.db`), its status file and, for a
price chart, its hourly trade files. Nothing here writes, and nothing here talks to the chain.

Why this way: the engine is the only writer, so the API opens the database read-only (WAL lets it
read while the engine writes). A run that does not exist, is being reset or has no tables yet is
an empty answer, never a 500. Market questions come from the chain, where anyone can create a
market with any text, so they are treated as untrusted data: control and direction-override
characters are removed, long text is cut, and links are only offered for markets and wallets
the warehouse knows.
"""

from __future__ import annotations

import base64
import json
import re
import sqlite3
import time
import unicodedata
from collections.abc import Iterator
from contextlib import contextmanager
from datetime import UTC, datetime
from pathlib import Path
from typing import Annotated, Literal

import pyarrow as pa
import pyarrow.compute as pc
import pyarrow.parquet as pq
from fastapi import APIRouter, HTTPException, Query
from pydantic import BaseModel

from undercurrent import config
from undercurrent.api.routes import Db
from undercurrent.live import runner

router = APIRouter()

STALLED_S = 180  # a running engine that has read nothing for this long is stalled
MAX_TEXT = 300
ADDRESS = re.compile(r"^0x[0-9a-f]{40}$")
COLS = "id, type, market_id, created_ts, event_ts, updated_ts, status, severity, payload"
CHART_PAD_S = 2 * 3600
CHART_MAX_HOURS = 48

AlertType = Literal["move", "order", "wash"]
AlertStatus = Literal["open", "final", "withdrawn"]
AlertKind = Literal["pending", "information", "reverted", "resolution", "pair", "ring"]


class LiveRun(BaseModel):
    name: str
    source: str  # live | replay
    engine: str  # running | warming | stalled | stopped
    last_ts: int | None
    alerts: int


class LiveStatus(BaseModel):
    run: str | None
    exists: bool
    now: int  # server wall clock
    source: str | None = None
    engine: str = "stopped"
    phase: str | None = None  # warming | catching_up | live | replaying | finished | ...
    mode: str | None = None  # quick | catch_up
    start_ts: int | None = None
    last_ts: int | None = None  # time of the newest trade data processed
    last_block: int | None = None
    head_block: int | None = None
    behind_s: int | None = None  # live only: wall clock behind the data
    fills: int = 0
    fills_per_minute: float | None = None  # per minute of data, last 5 minutes
    blocks_per_s: float | None = None
    eta_s: int | None = None
    progress: float | None = None  # of a catch-up
    limited_history_until: int | None = None
    data_end_ts: int | None = None  # where the warehouse ends
    late_gaps: int = 0  # block ranges in which a later check found fills missing
    unaudited: int = 0  # block ranges that only one node has confirmed so far
    unaudited_blocks: int = 0
    node_errors: int = 0  # failed node requests of the running process
    starts: int = 0  # times this run was started or resumed
    speed: float | None = None
    error: str | None = None
    counts: dict[str, int] = {}
    move_kinds: dict[str, int] = {}  # withdrawn moves counted apart
    withdrawn: int = 0


class LiveAlert(BaseModel):
    id: str
    type: str
    market_id: str
    question: str | None
    created_ts: int
    event_ts: int
    updated_ts: int
    status: str
    severity: int
    kind: str | None  # move: pending | information | reverted | resolution; wash: pair | ring
    direction: str | None  # up | down, of the YES price
    usd: float | None
    delta_pp: float | None
    p_before: float | None
    p_end: float | None
    yes_price: float | None
    n_wallets: int | None
    reason: str | None  # first reason of an unusual order
    delay_s: int  # event time from what happened to the alert
    restarted: bool
    unnamed: bool
    withdrawn_reason: str | None
    limited_history: bool  # raised before the engine had its full history
    caught_up: bool  # raised while reading old blocks: nobody saw it at that time
    market_known: bool  # the warehouse has a page for this market


class LiveAlertPage(BaseModel):
    run: str | None
    items: list[LiveAlert]
    next_cursor: str | None
    updated_through: int | None  # newest change in the run: pass as ?updated_since=


class LiveWallet(BaseModel):
    address: str
    known: bool  # the site has a page for this wallet


class LiveAlertDetail(BaseModel):
    alert: LiveAlert
    payload: dict
    wallets: list[LiveWallet]


class LiveSeriesPoint(BaseModel):
    t: int
    p: float
    usd_volume: float
    n_trades: int


class LiveSeries(BaseModel):
    series: list[LiveSeriesPoint]
    start_ts: int
    end_ts: int
    complete_through: int | None  # trades are written hourly; None when there are none yet


class LiveHealthPoint(BaseModel):
    minute: int
    fills: int
    lag_s: float
    processing_s: float


class LiveHealth(BaseModel):
    run: str | None
    points: list[LiveHealthPoint]
    late_gap_ranges: list[tuple[int, int]] = []  # first and last block, newest 20
    unaudited_ranges: list[tuple[int, int]] = []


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


@router.get("/live/runs", response_model=list[LiveRun])
def runs() -> list[LiveRun]:
    out = []
    for name in _runs():
        s = _summary(name)
        with _db(name) as con:
            n = _query(con, "SELECT count(*) FROM alerts")
        out.append(LiveRun(name=name, source=s["source"], engine=s["engine"],
                           last_ts=s["state"][2] if s["state"] else None,
                           alerts=n[0][0] if n else 0))
    return out


@router.get("/live/status", response_model=LiveStatus)
def status(run: str | None = None) -> LiveStatus:
    now = time.time()
    name = _pick(run)
    if name is None:
        return LiveStatus(run=run, exists=False, now=int(now))
    s = _summary(name)
    meta, state = s["meta"], s["state"]
    with _db(name) as con:
        counts = _query(con, "SELECT type, count(*) FROM alerts GROUP BY type")
        kinds = _query(con, "SELECT json_extract(payload, '$.kind'), count(*) FROM alerts "
                            "WHERE type='move' AND status!='withdrawn' GROUP BY 1")
        gone = _query(con, "SELECT count(*) FROM alerts WHERE status='withdrawn'")
        recent = _query(con, "SELECT sum(fills) FROM health WHERE minute > "
                             "(SELECT max(minute) FROM health) - 300")
    counters = json.loads(state[3]) if state and state[3] else {}
    last_ts = state[2] if state else meta.get("last_ts")
    last_block = state[1] if state else meta.get("last_block")
    live = s["source"] == "live"
    catching = meta.get("phase") == "catching_up" and s["engine"] != "stopped"
    behind = None
    if live and last_ts:
        behind = max(0, int(now - (meta.get("clock_offset_s") or 0) - last_ts))
    progress = None
    head = meta.get("head_block")
    if catching and head and last_block and meta.get("start_block") is not None:
        progress = max(0.0, min(1.0, (last_block - meta["start_block"])
                                / max(1, head - meta["start_block"])))
    eta = meta.get("eta_s")
    return LiveStatus(
        run=name, exists=True, now=int(now), source=s["source"], engine=s["engine"],
        phase=meta.get("phase"), mode=meta.get("mode"),
        start_ts=state[0] if state else meta.get("start_ts"),
        last_ts=last_ts, last_block=last_block, head_block=head, behind_s=behind,
        fills=counters.get("fills", 0),
        fills_per_minute=round(recent[0][0] / 5, 1) if recent and recent[0][0] is not None
        else None,
        blocks_per_s=meta.get("blocks_per_s") if catching else None,
        eta_s=int(eta) if catching and eta is not None else None, progress=progress,
        limited_history_until=meta.get("full_history_ts"), data_end_ts=meta.get("data_end_ts"),
        late_gaps=meta.get("late_gaps") or 0, unaudited=meta.get("unaudited") or 0,
        unaudited_blocks=meta.get("unaudited_blocks") or 0,
        node_errors=(meta.get("node") or {}).get("errors", 0),
        starts=len(meta.get("starts") or []),
        speed=meta.get("speed") if not live else None,
        error=clean(meta["error"]) if meta.get("error") else None,
        counts=dict(counts),
        move_kinds={str(k): n for k, n in kinds if k is not None},
        withdrawn=gone[0][0] if gone else 0)


# --- alerts ------------------------------------------------------------------------------------


def _limited(meta: dict, type_: str, created: int) -> bool:
    until = meta.get("full_history_ts")
    if until is None:
        return False
    if type_ == "wash":  # the wash rules need only the current UTC day
        until = (meta.get("start_ts", 0) // 86_400 + 1) * 86_400
    return created < until


def _caught_up(meta: dict, created: int) -> bool:
    return any(a <= created and (b is None or created < b)
               for a, b in meta.get("catchup_spans") or [])


def _known_markets(db, ids: set[str]) -> set[str]:
    if not ids:
        return set()
    marks = ", ".join("?" for _ in ids)
    return {r[0] for r in db.execute(f"SELECT id FROM markets WHERE id IN ({marks})",
                                     sorted(ids)).fetchall()}


def _alert(row: tuple, meta: dict, known: set[str]) -> tuple[LiveAlert, dict]:
    rid, type_, market, created, event, updated, state, severity, text = row
    try:
        p = json.loads(text)
    except ValueError:
        p = {}
    question = clean(p["question"]) if isinstance(p.get("question"), str) else None
    direction = p.get("direction")
    delay = p.get("detection_delay_s") if type_ == "move" else None
    reasons = p.get("reasons") or []
    alert = LiveAlert(
        id=rid, type=type_, market_id=market, question=question, created_ts=created,
        event_ts=event, updated_ts=updated, status=state, severity=severity,
        kind=p.get("kind"),
        direction={"yes_up": "up", "yes_down": "down"}.get(direction, direction),
        usd=p.get("usd_volume") if type_ == "move" else p.get("usd"),
        delta_pp=p.get("delta_pp"), p_before=p.get("p_before"), p_end=p.get("p_end"),
        yes_price=p.get("yes_price"), n_wallets=p.get("n_wallets"),
        reason=clean(reasons[0]) if reasons else None,
        delay_s=int(delay if delay is not None else max(0, created - event)),
        restarted=bool(p.get("restarted")), unnamed=bool(p.get("unnamed")),
        withdrawn_reason=clean(str(p["withdrawn_reason"])) if p.get("withdrawn_reason") else (
            _last_withdrawal(p) if state == "withdrawn" else None),
        limited_history=_limited(meta, type_, created),
        caught_up=_caught_up(meta, created), market_known=market in known)
    return alert, p


def _last_withdrawal(p: dict) -> str | None:
    for entry in reversed(p.get("history") or []):
        if str(entry[-1]).startswith("withdrawn: "):
            return clean(entry[-1].removeprefix("withdrawn: "))
    return None


def _encode(ts: int, rid: str) -> str:
    return base64.urlsafe_b64encode(f"{ts}|{rid}".encode()).decode()


def _decode(cursor: str) -> tuple[int, str]:
    try:
        ts, rid = base64.urlsafe_b64decode(cursor.encode()).decode().split("|", 1)
        return int(ts), rid
    except (ValueError, UnicodeError):
        raise HTTPException(status_code=422, detail="bad cursor") from None


@router.get("/live/alerts", response_model=LiveAlertPage)
def alerts(
    db: Db,
    run: str | None = None,
    type: AlertType | None = None,
    status: AlertStatus | None = None,
    kind: AlertKind | None = None,
    min_severity: Annotated[int, Query(ge=1, le=3)] = 1,
    market: Annotated[str | None, Query(max_length=80)] = None,
    hide_resolution: bool = False,
    hide_reverted: bool = False,
    hide_withdrawn: bool = False,
    updated_since: Annotated[int | None, Query(ge=0)] = None,
    cursor: str | None = None,
    limit: Annotated[int, Query(ge=1, le=500)] = 50,
) -> LiveAlertPage:
    """Newest first; with `updated_since`, everything changed from that time on, oldest change
    first. `next_cursor` continues either order without gaps or repeats."""
    key, order, compare = "created_ts", "DESC", "<"
    where, params = ["severity >= ?"], [min_severity]
    if updated_since is not None:
        key, order, compare = "updated_ts", "ASC", ">"
        where.append("updated_ts >= ?")
        params.append(updated_since)
    for column, value in (("type", type), ("status", status), ("market_id", market),
                          ("json_extract(payload, '$.kind')", kind)):
        if value is not None:
            where.append(f"{column} = ?")
            params.append(value)
    for hidden, name in ((hide_resolution, "resolution"), (hide_reverted, "reverted")):
        if hidden:  # only moves have these kinds
            where.append("NOT (type = 'move' AND json_extract(payload, '$.kind') IS ?)")
            params.append(name)
    if hide_withdrawn:
        where.append("status != 'withdrawn'")
    if cursor:
        ts, rid = _decode(cursor)
        where.append(f"({key}, id) {compare} (?, ?)")
        params += [ts, rid]
    name = _pick(run)
    with _db(name) as con:
        found = _query(con, f"SELECT {COLS} FROM alerts WHERE {' AND '.join(where)} "
                            f"ORDER BY {key} {order}, id {order} LIMIT ?", [*params, limit + 1])
        newest = _query(con, "SELECT max(updated_ts) FROM alerts")
    meta = runner.read_meta(config.live_dir() / name) if name else {}
    more, found = len(found) > limit, found[:limit]
    known = _known_markets(db, {r[2] for r in found})
    items = [_alert(r, meta, known)[0] for r in found]
    last = items[-1] if items else None
    return LiveAlertPage(
        run=name, items=items,
        next_cursor=_encode(getattr(last, key), last.id) if more and last else None,
        updated_through=newest[0][0] if newest else None)


def _find(run: str | None, alert_id: str) -> tuple[str, tuple]:
    name = _pick(run)
    with _db(name) as con:
        found = _query(con, f"SELECT {COLS} FROM alerts WHERE id = ?", [alert_id])
    if not found:
        raise HTTPException(status_code=404, detail="alert not found")
    return name, found[0]


def _wallet_addresses(type_: str, payload: dict) -> list[str]:
    raw = [payload.get("taker")] if type_ == "order" else payload.get("wallets") or []
    return [a for a in raw if isinstance(a, str) and ADDRESS.match(a)]


def _known_wallets(db, addresses: list[str]) -> set[str]:
    """Wallets with a page: scored by the batch job (the wallet page needs both files)."""
    scores, markouts = config.wallet_scores_path(), config.order_markouts_path()
    if not addresses or not scores.exists() or not markouts.exists():
        return set()
    marks = ", ".join("?" for _ in addresses)
    path = str(scores).replace("'", "''")
    return {r[0] for r in db.execute(
        f"SELECT DISTINCT wallet FROM read_parquet('{path}') WHERE wallet IN ({marks})",
        addresses).fetchall()}


@router.get("/live/alerts/{alert_id}", response_model=LiveAlertDetail)
def alert_detail(alert_id: str, db: Db, run: str | None = None) -> LiveAlertDetail:
    name, row = _find(run, alert_id)
    meta = runner.read_meta(config.live_dir() / name)
    alert, payload = _alert(row, meta, _known_markets(db, {row[2]}))
    addresses = _wallet_addresses(alert.type, payload)
    known = _known_wallets(db, addresses)
    return LiveAlertDetail(
        alert=alert, payload=_clean_tree(payload),
        wallets=[LiveWallet(address=a, known=a in known) for a in addresses])


@router.get("/live/alerts/{alert_id}/series", response_model=LiveSeries)
def alert_series(alert_id: str, run: str | None = None) -> LiveSeries:
    """1-minute YES price around one alert, from the run's own trade files."""
    name, row = _find(run, alert_id)
    market, event = row[2], row[4]
    try:
        end = int(json.loads(row[8]).get("end_ts") or event)
    except (ValueError, AttributeError):
        end = event
    low, high = event - CHART_PAD_S, max(end, event) + CHART_PAD_S
    low = max(low, high - CHART_MAX_HOURS * 3600)
    tables = []
    # a file can hold a few seconds of the next hour, so start one hour early
    for hour in range((low // 3600 - 1) * 3600, high + 1, 3600):
        path = config.live_dir() / name / "trades" / (
            datetime.fromtimestamp(hour, UTC).strftime("%Y%m%d%H") + ".parquet")
        try:
            t = pq.read_table(path, columns=["timestamp", "yes_price", "usd_amount",
                                             "token_amount"],
                              filters=[("market_id", "=", market)])
        except (OSError, pa.ArrowException):  # not written yet, or just pruned
            continue
        tables.append(t)
    points: list[LiveSeriesPoint] = []
    through = None
    if tables:
        t = pa.concat_tables(tables)
        t = t.filter(pc.and_(pc.greater_equal(t["timestamp"], low),
                             pc.less_equal(t["timestamp"], high)))
        if t.num_rows:
            through = pc.max(t["timestamp"]).as_py()
            minute = pa.array(t["timestamp"].to_numpy() // 60 * 60)
            weighted = pc.multiply(t["yes_price"], t["token_amount"])
            grouped = pa.table({
                "t": minute, "w": weighted, "tok": t["token_amount"], "p": t["yes_price"],
                "usd": t["usd_amount"],
            }).group_by("t").aggregate(
                [("w", "sum"), ("tok", "sum"), ("p", "mean"), ("usd", "sum"), ("usd", "count")])
            for r in sorted(grouped.to_pylist(), key=lambda r: r["t"]):
                price = r["w_sum"] / r["tok_sum"] if r["tok_sum"] else r["p_mean"]
                points.append(LiveSeriesPoint(t=r["t"], p=price, usd_volume=r["usd_sum"],
                                              n_trades=r["usd_count"]))
    return LiveSeries(series=points, start_ts=event, end_ts=end, complete_through=through)


@router.get("/live/health", response_model=LiveHealth)
def health(run: str | None = None,
           minutes: Annotated[int, Query(ge=1, le=10_080)] = 180) -> LiveHealth:
    name = _pick(run)
    with _db(name) as con:
        found = _query(con, "SELECT minute, fills, lag_s, processing_s FROM health WHERE minute > "
                            "(SELECT max(minute) FROM health) - ? ORDER BY minute",
                       [minutes * 60])
    meta = runner.read_meta(config.live_dir() / name) if name else {}
    return LiveHealth(run=name, points=[
        LiveHealthPoint(minute=m, fills=f, lag_s=lag, processing_s=p) for m, f, lag, p in found],
        late_gap_ranges=meta.get("late_gap_ranges") or [],
        unaudited_ranges=meta.get("unaudited_ranges") or [])


# --- evaluation files --------------------------------------------------------------------------


def _eval_file(path: Path, how: str) -> dict:
    try:
        value = json.loads(path.read_text())
    except (OSError, ValueError):
        raise HTTPException(status_code=404, detail=f"not available; run {how}") from None
    return value


@router.get("/eval/live")
def live_eval() -> dict:
    return _eval_file(config.live_eval_path(), "eval-live")


@router.get("/eval/chain")
def chain_eval() -> dict:
    return _eval_file(config.derived_dir() / "eval" / "chain_eval.json", "chain-check")


@router.get("/eval/drift")
def drift_eval() -> dict:
    return _eval_file(config.derived_dir() / "eval" / "drift.json", "check-drift")
