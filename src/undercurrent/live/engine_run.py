"""Run the engine on a replay of the warehouse: `undercurrent replay`.

What: loads the models and the warm state, feeds the engine from `WarehouseReplay`, and resumes
from the last checkpoint if the run folder has one.

Why this way: the same function serves the demo, the evaluation and the crash test, so what is
measured is what a user runs. Resuming is the default because a live process is restarted more
often than it is begun; `fresh=True` deletes the run's own output first. The only resume point is
the engine's checkpoint: the source is always told which block to start from. Metadata is in `chain`
mode unless asked otherwise, so a replay knows no more about a market's end than a live run would.
"""

from __future__ import annotations

import json
import time
from datetime import UTC, datetime
from pathlib import Path

import joblib

from undercurrent import config
from undercurrent.live.engine import Engine, EngineConfig, release_memory
from undercurrent.live.engine_meta import MarketProvider, WarehouseProvider
from undercurrent.live.engine_warm import (
    TraderScores,
    load_warm,
    open_warehouse,
    order_threshold,
)
from undercurrent.live.forecast import Forecaster
from undercurrent.live.replay import BLOCKS_PER_BATCH, WarehouseReplay
from undercurrent.live.store import MIN_FREE_GB, RETENTION_H, Store
from undercurrent.trades.stages import Splits


def parse_time(text: str) -> int:
    """"2026-12-08" or "2026-12-08T06:00" (UTC) to unix seconds."""
    return int(datetime.fromisoformat(text).replace(tzinfo=UTC).timestamp())


def peak_rss_mb(reset: bool = False) -> int:
    """Peak resident memory of this process (Linux); `reset` starts a new measurement."""
    try:
        with open("/proc/self/status") as f:
            peak = next(int(x.split()[1]) // 1024 for x in f if x.startswith("VmHWM:"))
        if reset:
            Path("/proc/self/clear_refs").write_text("5")
        return peak
    except (OSError, StopIteration):
        return 0


def run_replay(
    start_ts: int, end_ts: int, name: str = "replay-demo", *, speed: float | None = None,
    fresh: bool = False, record: bool = False, blocks_per_batch: int = BLOCKS_PER_BATCH,
    engine_config: EngineConfig | None = None, warm_cache: bool = True,
    min_free_gb: float = MIN_FREE_GB, on_minute=None, wrap_source=None, log=print,
    metadata: str = "chain", provider: MarketProvider | None = None,
    retention_h: int = RETENTION_H,
) -> dict:
    from threadpoolctl import threadpool_limits

    t0 = time.time()
    store = Store(name, min_free_gb=min_free_gb, retention_h=retention_h)
    if fresh:
        store.reset()
    engine: Engine | None = store.load_checkpoint()
    previous = store.state()
    if previous and previous["start_ts"] != start_ts:
        raise RuntimeError(f"run '{name}' began at another time; use --fresh or another --name")
    resumed = engine is not None
    if resumed and engine.metadata != metadata:
        raise RuntimeError(f"run '{name}' uses {engine.metadata} metadata; use --fresh")
    if engine is None and previous:
        store.reset()  # it stopped before its first checkpoint: start over, nothing is kept
    if start_ts < Splits().test_start:
        log("warning: the trade models saw data from this period (they are fitted and "
            "calibrated up to 25 Nov 2026), so order scores here are not out of sample")

    path = config.warehouse_path()
    source = WarehouseReplay(start_ts, end_ts, blocks_per_batch=blocks_per_batch, speed=speed)
    end_ts = source.end_ts  # the data may end earlier than asked
    con = open_warehouse(path, memory="128MB")
    info = provider or WarehouseProvider(con, metadata)
    models_path = config.models_dir() / "trade_models.joblib"
    models = joblib.load(models_path) if models_path.exists() else None
    if models is None:
        log(f"warning: {models_path} not found; orders are not scored")
    scores = TraderScores(config.wallet_scores_path(), end_ts)
    forecaster = Forecaster.load()
    record_dir = store.dir / "record" if record else None
    if record_dir and not resumed:
        for p in record_dir.glob("*.parquet"):
            p.unlink()
    with threadpool_limits(limits=2):
        if engine is None:
            cfg = engine_config or EngineConfig()
            if engine_config is None:  # before the state is loaded, so the two do not add up
                cfg.order_threshold = order_threshold(config.trade_scores_path(), start_ts)
                release_memory()
            log(f"order alert threshold {cfg.order_threshold:.6f} (from the week before)")
            with open_warehouse(path, memory="600MB") as build:  # its cache is freed after
                cache = config.live_dir() / "_warm" if warm_cache and provider is None else None
                warm = load_warm(build, path, source.first_block, start_ts,
                                 provider or WarehouseProvider(build, metadata),
                                 cache_dir=cache, log=log)
            release_memory()
            engine = Engine(warm, start_ts, store, models=models, info=info, scores=scores,
                            config=cfg, record_dir=record_dir, first_block=source.first_block,
                            forecaster=forecaster)
            del warm
            engine.metadata = metadata
            engine.sizes_at_start = engine.sizes()
        else:
            engine.attach(store, models=models, info=info, scores=scores, record_dir=record_dir,
                          forecaster=forecaster)
            log(f"resuming after block {engine.last_block}")
        engine.lag, engine.on_minute = source.lag, on_minute
        warm_s, warm_peak = time.time() - t0, peak_rss_mb(reset=True)
        fills0, proc0 = engine.counters["fills"], engine.counters["processing_s"]

        t1, next_log = time.time(), time.time() + 30
        src = wrap_source(source) if wrap_source else source
        for batch in src.batches(engine.next_block):
            engine.process(batch)
            if time.time() >= next_log:
                next_log += 60
                c = engine.counters
                log(f"  at {datetime.fromtimestamp(engine.clock, UTC):%m-%d %H:%M} "
                    f"{c['fills']:,} fills, {c['orders_scored']:,} orders scored, "
                    f"peak {peak_rss_mb():,} MB, {time.time() - t1:.0f} s")
        engine.finish(end_ts)
    memory, sizes = engine.memory(), engine.sizes()
    c = engine.counters
    fills, seconds = c["fills"] - fills0, c["processing_s"] - proc0
    by_type = dict(store.db.execute("SELECT type, count(*) FROM alerts GROUP BY type").fetchall())
    summary = {
        "run": name, "start_ts": start_ts, "end_ts": end_ts, "resumed": resumed,
        "fills": fills, "orders_scored": c["orders_scored"], "batches": c["batches"],
        "detector_runs": c["detector_runs"], "alerts": by_type,
        "order_threshold": engine.cfg.order_threshold, "metadata": metadata,
        "state_mb": memory, "sizes_at_start": engine.sizes_at_start, "sizes_at_end": sizes,
        "warm_start_s": round(warm_s, 1), "engine_s": round(seconds, 1),
        "wall_s": round(time.time() - t1, 1),
        "fills_per_s": round(fills / max(seconds, 1e-9)),
        "peak_rss_mb_warm": warm_peak, "peak_rss_mb_engine": peak_rss_mb(),
    }
    source.close()
    con.close()
    store.close()
    (store.dir / "summary.json").write_text(json.dumps(summary, indent=2))
    return summary
