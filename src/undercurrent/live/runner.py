"""The live runner: `undercurrent live`, the engine and the Polygon source in one process.

What: locks the run, builds or restores the engine, feeds it batches from the chain until Ctrl-C,
saves a checkpoint on the way out, and keeps a small status file (`runner.json`) the API reads.

Why this way (decision 0013):
* The engine's checkpoint is the only resume point. The runner passes `engine.next_block` to the
  source and keeps no block position of its own, so nothing can be skipped or taken twice.
* A lock file held with `flock` says whether a process is driving a run. The kernel releases it
  when the process dies, so "running" can never be left over from a crash.
* A new run first fetches every block since the warehouse ends. Without those days the engine
  has no recent history for most markets and scores almost nothing for hours. `--quick` starts
  at the head of the chain instead and marks its alerts "limited history".
* The source is asked for up to `FOLLOW_MAX_BLOCKS` at once, which needs fewer requests per
  block, and the engine is fed `ENGINE_BLOCKS` at a time, as in the replay, so that it decides
  at the same times whether it reads old blocks or new ones.
* Gaps the source knows about (late gaps, ranges only one node has confirmed) and its node
  errors are written to the status file: a delivered batch is never changed, so a gap has to
  be visible.
* A sample of every scored order is kept (features and scores) for `check-drift`.

The source is anything with `batches(start_block)`, a `stop` event, `client.head()`,
`client.confirmed_head()`, `client.block_timestamp(n)`, a `confirmed` block number, optionally
`late_gaps` and `unaudited_ranges`, and a `resolver.lookup(ids) -> {id: (focus, end_ts,
question)}`: `live.source.PolygonSource`, or a
fake one in the tests.
"""

from __future__ import annotations

import contextlib
import fcntl
import hashlib
import json
import os
import re
import signal
import sys
import threading
import time
from collections import deque
from collections.abc import Callable, Iterator
from datetime import UTC, datetime
from pathlib import Path

import duckdb
import joblib
import numpy as np

from undercurrent import config
from undercurrent.live.engine import Engine, EngineConfig, release_memory
from undercurrent.live.engine_meta import MarketMeta, WarehouseProvider
from undercurrent.live.engine_warm import (
    TraderScores,
    load_warm,
    open_warehouse,
    order_threshold,
)
from undercurrent.live.forecast import Forecaster
from undercurrent.live.store import MIN_FREE_GB, Store, check_free_disk
from undercurrent.live.types import TradeBatch

RETENTION_DAYS = 30
FULL_HISTORY_S = 5 * 86_400  # the move detector's trailing window
LIVE_BLOCKS = 150  # this close to the head (about 4 minutes) is "live", further is catching up
CHECKPOINT_EVERY_S = 900  # wall clock; a restart re-reads at most this much of the chain
RECORD_EVERY = 10  # one scored order in ten is kept for the drift check
FOLLOW_MAX_BLOCKS = 500  # asked of the source at once; it splits this by each node's limit
ENGINE_BLOCKS = 5  # blocks per engine step, the same grid as the replay
RANGES_KEPT = 20  # block ranges listed in the status file; the counts cover all
BLOCKS_PER_S = 40 / 60  # Polygon's pace as measured by `chain-tail`, until measured here
RUN_NAME = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]{0,63}$")


class RunnerError(RuntimeError):
    """The run cannot start; the message says why."""


def run_dir(name: str) -> Path:
    if not RUN_NAME.match(name):
        raise RunnerError(f"bad run name {name!r}: letters, digits, '.', '_' and '-' only")
    return config.live_dir() / name


# --- the lock and the status file -------------------------------------------------------------


@contextlib.contextmanager
def file_lock(path: Path, what: str) -> Iterator[None]:
    """An exclusive lock for as long as the block runs. Freed by the kernel if the process dies."""
    path.parent.mkdir(parents=True, exist_ok=True)
    fd = os.open(path, os.O_RDWR | os.O_CREAT, 0o644)
    try:
        for attempt in range(20):
            try:
                fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
                break
            except BlockingIOError:
                if attempt == 19:  # a reader's shared lock is over in a moment; an owner is not
                    raise RunnerError(f"{what} is already running (lock {path})") from None
                time.sleep(0.05)
        yield
    finally:
        os.close(fd)


def is_locked(directory: Path) -> bool:
    """True while a process drives this run."""
    try:
        fd = os.open(directory / "run.lock", os.O_RDONLY)
    except OSError:
        return False
    try:
        fcntl.flock(fd, fcntl.LOCK_SH | fcntl.LOCK_NB)
        return False
    except BlockingIOError:
        return True
    finally:
        os.close(fd)


def read_meta(directory: Path) -> dict:
    try:
        meta = json.loads((directory / "runner.json").read_text())
    except (OSError, ValueError):
        return {}
    return meta if isinstance(meta, dict) else {}


def write_meta(directory: Path, meta: dict) -> None:
    tmp = directory / "runner.json.tmp"
    tmp.write_text(json.dumps(meta, indent=1, sort_keys=True))
    tmp.replace(directory / "runner.json")


@contextlib.contextmanager
def replay_guard(name: str, **info) -> Iterator[None]:
    """Mark a warehouse replay as running, so the site can tell it apart from the live chain."""
    directory = run_dir(name)
    with file_lock(directory / "run.lock", f"run '{name}'"):
        if read_meta(directory).get("source") == "polygon":
            raise RunnerError(f"run '{name}' holds live data; give the replay another --name")
        now = time.time()
        meta = {"source": "replay", "phase": "replaying", "phase_since_wall": now,
                "pid": os.getpid(), **info}
        write_meta(directory, meta)
        phase = "interrupted"
        try:
            yield
            phase = "finished"
        finally:
            write_meta(directory, {**meta, "phase": phase, "phase_since_wall": time.time()})


# --- what the engine is told, and what it keeps ------------------------------------------------


class LiveProvider:
    """The follower's market names as the engine's `MarketMeta`."""

    def __init__(self, resolver) -> None:
        self.resolver = resolver

    def lookup(self, ids: list[str]) -> dict[str, MarketMeta]:
        return {i: MarketMeta(*v) for i, v in self.resolver.lookup(ids).items()}


class LiveEngine(Engine):
    """The engine, keeping one scored order in `RECORD_EVERY` instead of all of them."""

    def _record_orders(self, res: dict) -> None:
        c = res["cols"]
        keep = (c["block"] * 7919 + c["log_index"]) % RECORD_EVERY == 0
        if not keep.any():
            return
        at = keep.nonzero()[0].tolist()
        super()._record_orders({
            "cols": {k: v[keep] for k, v in c.items()},
            "markets": [res["markets"][i] for i in at], "taker": [res["taker"][i] for i in at],
            "reasons": [res["reasons"][i] for i in at]})


def warehouse_end() -> tuple[int, int]:
    """Block and time of the warehouse's last trade."""
    path = config.warehouse_path()
    if not path.exists():
        raise RunnerError(f"{path} not found. Run `uv run undercurrent build-warehouse` first.")
    with contextlib.closing(duckdb.connect(str(path), read_only=True,
                                           config={"memory_limit": "500MB", "threads": 2})) as c:
        block, ts = c.execute(
            "SELECT max(block_number), max(timestamp) FROM trades_by_market").fetchone()
    return int(block), int(ts)


def _model_id(path: Path) -> str | None:
    if not path.exists():
        return None
    with open(path, "rb") as f:
        return hashlib.file_digest(f, "sha256").hexdigest()[:12]


def _default_source(stop: threading.Event):
    try:
        from undercurrent.live.source import PolygonSource
    except ImportError as err:  # pragma: no cover - only in a build without the follower
        raise RunnerError(f"the Polygon trade source is not in this build ({err})") from None
    return PolygonSource(stop=stop, max_blocks=FOLLOW_MAX_BLOCKS)


def split_batch(batch: TradeBatch, blocks: int = ENGINE_BLOCKS) -> Iterator[TradeBatch]:
    """The batch cut on the block grid. A piece is as old as its last fill; only the last piece
    knows the time of its last block."""
    if batch.to_block - batch.from_block < blocks:
        yield batch
        return
    block = batch.trades.column("block_number").to_numpy()
    ts = batch.trades.column("timestamp").to_numpy()
    low, to_ts = batch.from_block, 0  # 0: an empty first piece does not move the clock
    while low <= batch.to_block:
        high = min(batch.to_block, (low // blocks + 1) * blocks - 1)
        a, b = np.searchsorted(block, [low, high + 1]).tolist()
        if high == batch.to_block:
            to_ts = batch.to_ts
        elif b > a:
            to_ts = int(ts[b - 1])
        yield TradeBatch(batch.trades.slice(a, b - a), low, high, to_ts)
        low = high + 1


def rss_mb() -> int | None:
    """Memory of this process now (Linux)."""
    try:
        with open("/proc/self/status") as f:
            return next(int(line.split()[1]) // 1024 for line in f if line.startswith("VmRSS:"))
    except (OSError, StopIteration, ValueError):
        return None


def source_report(source, first_block: int, last_block: int) -> dict:
    """What the source knows it may be missing within this run's blocks, and its node errors.
    The counts of requests and errors are those of this process."""
    def within(pairs) -> list[list[int]]:
        return sorted([a, b] for a, b in pairs if b >= first_block and a <= last_block)

    late = within((g["from"], g["to"]) for g in getattr(source, "late_gaps", []))
    unaudited = within(getattr(source, "unaudited_ranges", []))
    stats = getattr(source.client, "stats", {})
    return {
        "late_gaps": len(late), "late_gap_ranges": late[-RANGES_KEPT:],
        "unaudited": len(unaudited), "unaudited_blocks": sum(b - a + 1 for a, b in unaudited),
        "unaudited_ranges": unaudited[-RANGES_KEPT:],
        "node": {k: stats.get(k, 0) for k in
                 ("requests", "errors", "rate_limited", "node_switches", "ranges_mismatched")},
        "node_errors": list(getattr(source.client, "errors", []))[-5:],
        "unmapped_fills": getattr(source, "unmapped_fills", 0),
    }


def _eta_text(seconds: float | None) -> str:
    if seconds is None:
        return "ETA measuring"
    minutes = int(seconds // 60)
    return f"ETA {minutes // 60} h {minutes % 60:02d} m" if minutes >= 60 else f"ETA {minutes} m"


class Progress:
    """Blocks per second over the last ten minutes, and the time left to reach the head."""

    def __init__(self) -> None:
        self.marks: deque[tuple[float, int, int]] = deque()  # wall, last block, head

    def add(self, wall: float, last_block: int, head: int) -> None:
        self.marks.append((wall, last_block, head))
        while len(self.marks) > 2 and wall - self.marks[0][0] > 600:
            self.marks.popleft()

    def rate(self) -> float | None:
        if len(self.marks) < 2 or self.marks[-1][0] - self.marks[0][0] < 30:
            return None
        (w0, b0, _), (w1, b1, _) = self.marks[0], self.marks[-1]
        return (b1 - b0) / (w1 - w0)

    def eta_s(self, remaining: int) -> float | None:
        """None until measured, or while the chain grows faster than it is read."""
        rate = self.rate()
        if rate is None:
            return None
        (w0, _, h0), (w1, _, h1) = self.marks[0], self.marks[-1]
        growth = (h1 - h0) / (w1 - w0) if w1 - w0 > 120 else BLOCKS_PER_S
        return remaining / (rate - growth) if rate > growth else None


class _Stop:
    """First Ctrl-C (or SIGTERM): finish the batch and save. Second: give up at once."""

    def __init__(self, stop: threading.Event, log) -> None:
        self.stop, self.log, self.hits, self.old = stop, log, 0, {}

    def _handle(self, signum, frame) -> None:
        self.hits += 1
        if self.hits > 1:
            raise KeyboardInterrupt
        self.log("\nstopping after this batch and saving (Ctrl-C again to abort)")
        # not in the handler itself: `Event.set` takes a lock the interrupted code may hold
        threading.Thread(target=self.stop.set, daemon=True).start()

    def __enter__(self) -> _Stop:
        if threading.current_thread() is threading.main_thread():
            for s in (signal.SIGINT, signal.SIGTERM):
                self.old[s] = signal.signal(s, self._handle)
        return self

    def __exit__(self, *exc) -> None:
        for s, handler in self.old.items():
            signal.signal(s, handler)


# --- the run -----------------------------------------------------------------------------------


def run_live(
    name: str = "live", *, quick: bool = False, fresh: bool = False, history_hours: float = 0,
    retention_days: float = RETENTION_DAYS, source_factory: Callable | None = None,
    min_free_gb: float = MIN_FREE_GB, checkpoint_every_s: float = CHECKPOINT_EVERY_S,
    status_every_s: float | None = None, log=print,
) -> dict:
    """Run until the source is stopped (Ctrl-C). Returns a short summary."""
    directory = run_dir(name)
    config.live_dir().mkdir(parents=True, exist_ok=True)
    try:
        check_free_disk(config.live_dir(), min_free_gb)
    except RuntimeError as err:
        raise RunnerError(str(err)) from None
    stop = threading.Event()
    with file_lock(config.live_dir() / "follower.lock", "a chain follower"), \
            file_lock(directory / "run.lock", f"run '{name}'"):
        return _run(name, directory, quick, fresh, history_hours, retention_days, source_factory,
                    stop, min_free_gb, checkpoint_every_s, status_every_s, log)


def _run(name, directory, quick, fresh, history_hours, retention_days, source_factory, stop,
         min_free_gb, checkpoint_every_s, status_every_s, log) -> dict:
    from threadpoolctl import threadpool_limits

    meta = read_meta(directory)
    if not fresh and (meta.get("source") == "replay"
                      or (not meta and (directory / "live.db").exists())):
        raise RunnerError(f"run '{name}' is a replay; use another --name, or --fresh to delete it")
    store = Store(name, min_free_gb=min_free_gb, retention_h=int(retention_days * 24))
    record_dir = store.dir / "record"
    if fresh:
        store.reset()
        for p in record_dir.glob("*.parquet"):
            p.unlink()
        meta = {}
    engine: Engine | None = store.load_checkpoint()
    forecaster = Forecaster.load()
    if forecaster is None:
        log("note: no live forecast model; run `undercurrent fit-live-forecast` for predictions")
    source = (source_factory or _default_source)(stop)
    models_path = config.models_dir() / "trade_models.joblib"
    models = joblib.load(models_path) if models_path.exists() else None
    if models is None:
        log(f"warning: {models_path} not found; orders are not scored")

    if meta.get("start_block") is None:
        meta = _new_start(source, quick, history_hours)
    elif quick and meta["mode"] != "quick":
        log("note: --quick only applies to a new run; this one goes on catching up "
            "(--fresh starts over)")
    offset = time.time() - source.client.block_timestamp(source.client.head())
    model_id = _model_id(models_path)
    if meta.get("model_id") not in (None, model_id):
        log("warning: the trade model changed since this run began; the order alert threshold "
            "was set for the old one (--fresh starts over)")
    now = time.time()
    meta.update(source="polygon", phase="warming", phase_since_wall=now, pid=os.getpid(),
                clock_offset_s=round(offset, 1), retention_days=retention_days,
                model_id=meta.get("model_id") or model_id, error=None, eta_s=None,
                starts=[*meta.get("starts", []), round(now)][-100:])
    write_meta(directory, meta)
    scores = TraderScores(config.wallet_scores_path(), 2**40)
    info = LiveProvider(source.resolver)

    phase, busy, fills0 = "stopped", False, 0
    with threadpool_limits(limits=2):
        try:
            if engine is None:
                store.reset()  # nothing durable to continue from: start at the same block again
                engine = _build_engine(meta, store, models, info, scores, record_dir, log,
                                       forecaster)
                engine.checkpoint()
            else:
                engine.attach(store, models=models, info=info, scores=scores,
                              record_dir=record_dir, forecaster=forecaster)
                log(f"resuming after block {engine.last_block:,}")
            engine.lag = lambda to_ts: max(0.0, time.time() - offset - to_ts)
            fills0 = engine.counters["fills"]
            head = int(source.client.confirmed_head())
            if head - engine.next_block > LIVE_BLOCKS:  # say so while the first blocks are read
                _track_phase(meta, "catching_up", engine.clock, engine.clock, time.time())
                meta.update(head_block=head, last_block=engine.last_block, last_ts=engine.clock)
                write_meta(directory, meta)
                log(f"catching up {head - engine.next_block:,} blocks "
                    f"(about {(time.time() - offset - engine.clock) / 3600:.0f} hours of chain); "
                    "the time left is printed once it is measured")
            batches = source.batches(engine.next_block)
            progress = Progress()
            tty = sys.stdout.isatty()
            every = status_every_s if status_every_s is not None else (5 if tty else 60)
            last_status, last_saved, last_meta = 0.0, time.time(), 0.0
            with _Stop(stop, log):
                for batch in batches:
                    started_at = engine.clock
                    for piece in split_batch(batch):
                        busy = True
                        engine.process(piece)
                        busy = False
                        if stop.is_set():
                            break
                    batch = piece  # how far the engine got
                    now = time.time()
                    head = max(int(source.confirmed), batch.to_block)
                    progress.add(now, batch.to_block, head)
                    now_phase = "catching_up" if head - batch.to_block > LIVE_BLOCKS else "live"
                    _track_phase(meta, now_phase, started_at, batch.to_ts, now)
                    remaining = head - batch.to_block
                    meta.update(head_block=head, last_batch_wall=now, last_block=batch.to_block,
                                last_ts=batch.to_ts, blocks_per_s=progress.rate(),
                                eta_s=progress.eta_s(remaining) if now_phase != "live" else None,
                                rss_mb=rss_mb(),
                                **source_report(source, meta["start_block"], batch.to_block))
                    if now - last_meta >= 2 or now_phase != "live":
                        write_meta(directory, meta)
                        last_meta = now
                    if now - last_status >= every:
                        last_status = now
                        line = _status_line(meta, engine, store, batch, offset)
                        log(("\r\033[K" if tty else "") + line)
                    if now - last_saved >= checkpoint_every_s:
                        engine.checkpoint()
                        _prune_record(record_dir, engine.clock, retention_days)
                        last_saved = now
                    if stop.is_set():
                        break
                batches.close()
        except BaseException as err:
            phase = "stopped" if isinstance(err, KeyboardInterrupt) else "error"
            meta["error"] = None if phase == "stopped" else f"{type(err).__name__}: {err}"[:300]
            raise
        finally:
            stop.set()
            saved = False
            if engine is not None and not busy:  # a half-processed batch must not be saved
                engine.checkpoint()
                saved = True
            summary = {"run": name, "mode": meta["mode"], "saved": saved,
                       "last_block": None if engine is None else engine.last_block,
                       "fills": 0 if engine is None else engine.counters["fills"] - fills0}
            meta.update(phase=phase, phase_since_wall=time.time(), eta_s=None)
            write_meta(directory, meta)
            if engine is not None:
                store.close()
    return summary


def _new_start(source, quick: bool, history_hours: float = 0) -> dict:
    """Where a new run begins, and how much of the past it will not have. `history_hours` moves a
    quick start back in time: the live forecast's inputs look back 24 hours."""
    block, ts = warehouse_end()
    if not quick:
        return {"mode": "catch_up", "start_block": block + 1, "start_ts": ts + 1,
                "data_end_ts": ts, "full_history_ts": None, "catchup_spans": []}
    head = int(source.client.confirmed_head())
    if history_hours:  # a guess from the pace of the last 1,000 blocks, good to a few minutes
        now = int(source.client.block_timestamp(head))
        pace = (now - int(source.client.block_timestamp(head - 1_000))) / 1_000
        head = max(block + 1, head - int(history_hours * 3600 / pace))
    start_ts = int(source.client.block_timestamp(head))
    gap = head - block - 1 > LIVE_BLOCKS
    return {"mode": "quick", "start_block": head, "start_ts": start_ts, "data_end_ts": ts,
            "full_history_ts": start_ts + FULL_HISTORY_S if gap else None, "catchup_spans": []}


def _build_engine(meta, store, models, info, scores, record_dir, log, forecaster) -> Engine:
    start_block, start_ts = meta["start_block"], meta["start_ts"]
    if meta["mode"] == "quick":
        log(f"quick start at block {start_block:,}: the warehouse ends "
            f"{_utc(meta['data_end_ts'])}, so alerts are marked 'limited history' for 5 days")
    else:
        log(f"catch-up from block {start_block:,} ({_utc(start_ts)}), where the warehouse ends")
    cfg = EngineConfig()
    # the threshold comes from the last scored week, which can end before the start
    cfg.order_threshold = order_threshold(config.trade_scores_path(),
                                          min(start_ts, meta["data_end_ts"] + 1))
    release_memory()
    log(f"order alert threshold {cfg.order_threshold:.6f}")
    path = config.warehouse_path()
    with open_warehouse(path, memory="600MB") as build:
        warm = load_warm(build, path, start_block, start_ts, WarehouseProvider(build, "chain"),
                         cache_dir=None, log=log)
    release_memory()
    engine = LiveEngine(warm, start_ts, store, models=models, info=info, scores=scores,
                        config=cfg, record_dir=record_dir, first_block=start_block,
                        forecaster=forecaster)
    engine.metadata = "chain"
    return engine


def _track_phase(meta: dict, phase: str, from_ts: int, to_ts: int, wall: float) -> None:
    """Note the stretches of chain time that were read late: their alerts were not seen live."""
    spans = meta["catchup_spans"]
    open_span = bool(spans) and spans[-1][1] is None
    if phase == "catching_up" and not open_span:
        spans.append([from_ts, None])
    elif phase == "live" and open_span:
        spans[-1][1] = to_ts
    if meta.get("phase") != phase:
        meta.update(phase=phase, phase_since_wall=wall)


def _prune_record(record_dir: Path, now_ts: int, retention_days: float) -> None:
    for p in record_dir.glob("orders-*.parquet"):
        with contextlib.suppress(ValueError):
            if int(p.stem.split("-")[1]) < now_ts - retention_days * 86_400:
                p.unlink()


def _utc(ts: int) -> str:
    return datetime.fromtimestamp(int(ts), UTC).strftime("%Y-%m-%d %H:%M UTC")


def _status_line(meta: dict, engine: Engine, store: Store, batch, offset: float) -> str:
    counts = dict(store.db.execute("SELECT type, count(*) FROM alerts GROUP BY type").fetchall())
    alerts = "  ".join(f"{k} {counts.get(k, 0)}" for k in ("move", "order", "wash"))
    lag = max(0.0, time.time() - offset - batch.to_ts)
    node = meta.get("node", {})
    if meta["phase"] == "live":
        where = f"live, {lag:.0f} s behind"
    else:
        done = batch.to_block - meta["start_block"] + 1
        total = meta["head_block"] - meta["start_block"] + 1
        rate = meta.get("blocks_per_s")
        where = (f"catching up {done / max(total, 1):.0%}, {lag / 3600:.1f} h behind, "
                 f"at {_utc(batch.to_ts)}"
                 f"{'' if rate is None else f', {rate:.0f} blocks/s'}, "
                 f"{_eta_text(meta.get('eta_s'))}")
    gaps = f"  late gaps {meta['late_gaps']}" if meta.get("late_gaps") else ""
    if meta.get("unaudited"):
        gaps += f"  one-node ranges {meta['unaudited']}"
    return (f"block {batch.to_block:,} | {where} | {engine.counters['fills']:,} fills | "
            f"alerts: {alerts}{gaps} | mem {meta.get('rss_mb')} MB | node errors "
            f"{node.get('errors', 0)} (429: {node.get('rate_limited', 0)})")
