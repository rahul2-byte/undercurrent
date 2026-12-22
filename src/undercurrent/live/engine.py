"""The live engine: trade batches in, alerts out, with the batch detectors and saved models.

What: each batch updates market and wallet state. When a minute of event time closes, new orders
are scored and markets that traded are checked for price moves; when an hour closes, the wash
rules run, the hour's trades are written and, now and then, the state is saved.

Why this way: everything is decided at event-time boundaries, on data before the boundary, so the
result does not depend on how fast the trades arrive or how a source cuts its batches, only on
the trades themselves (and on when the metadata provider learns a market's name). That is what
makes a replay a fair test and a restart repeatable. An alert's `created_ts` is the time of the
newest batch the engine had when it showed the alert.

Blocks: the engine says where a source starts (`next_block`: the block after the last one in its
checkpoint) and refuses a batch that does not start there, so no block is taken twice or missed.
A source must not choose from a resume file of its own when the engine drives it.

Markets (see `engine_meta`): "no" markets get no state beyond the wallet history they add to.
While a market is "unknown yet" its state is kept and its alerts are held back; when the answer
comes they are shown or dropped, and after `hold_unnamed_s` they are shown with `unnamed`.
"""

from __future__ import annotations

import ctypes
import time
from dataclasses import dataclass, field
from pathlib import Path

import numpy as np
import pyarrow as pa
import pyarrow.compute as pc
import pyarrow.parquet as pq

from undercurrent.live import engine_moves, engine_orders, engine_wash
from undercurrent.live.engine_meta import UNKNOWN, MarketMeta
from undercurrent.live.engine_state import (
    FILL,
    ORDER,
    Buf,
    Market,
    market_code,
    wallet_id,
    window_of,
)
from undercurrent.live.engine_warm import ORDER_USD_FLOOR, Warm
from undercurrent.live.threads import ThreadBook
from undercurrent.live.types import TradeBatch
from undercurrent.moves.core import MoveParams

MINUTE, HOUR, DAY = 60, 3600, 86_400
IDLE_EVICT_S = 14 * DAY
HOLD_UNNAMED_S = 30 * MINUTE  # how long an alert of an unnamed market waits for the name
NOT_ANALYSED = "short-horizon or price-feed market"


class BlockOrderError(RuntimeError):
    """A source repeated or skipped blocks."""


@dataclass
class EngineConfig:
    order_threshold: float = 0.999
    order_min_usd: float = ORDER_USD_FLOOR
    wash_min_usd: float = engine_wash.MIN_ALERT_USD
    checkpoint_every_s: int = 6 * HOUR
    hold_unnamed_s: int = HOLD_UNNAMED_S
    move_params: MoveParams = field(default_factory=MoveParams)


def release_memory() -> None:
    """Hand freed memory back to the system: hourly passes leave large holes behind."""
    pa.default_memory_pool().release_unused()
    try:
        ctypes.CDLL("libc.so.6").malloc_trim(0)
    except (OSError, AttributeError):  # not glibc
        pass


def _strings(table: pa.Table, name: str) -> tuple[np.ndarray, list[str]]:
    """A string column as (index per row, distinct values)."""
    d = pc.dictionary_encode(table.column(name)).combine_chunks()
    return d.indices.to_numpy(zero_copy_only=False), d.dictionary.to_pylist()


class Engine:
    """State plus the code that advances it. `store`, `models`, `info` and `scores` are services
    that are not part of the state (they are attached again after a restart)."""

    _SERVICES = ("store", "info", "scores", "scorer", "forecaster", "lag", "record_dir",
                 "on_minute")

    def __init__(
        self, warm: Warm, start_ts: int, store, *, models=None, info=None, scores=None,
        config: EngineConfig | None = None, record_dir: Path | None = None,
        first_block: int | None = None, forecaster=None,
    ) -> None:
        self.cfg = config or EngineConfig()
        self.start_ts = start_ts
        self.markets: list[Market] = warm.markets
        self.by_id = {m.mid: m for m in self.markets}
        self.skipped: set[str] = set()  # markets known not to be analysed
        self.unresolved = {m.mid: m for m in self.markets if m.focus is None}
        # alerts of unresolved markets: market -> id -> [row, found at, shown at or None]
        self.waiting: dict[str, dict[str, list]] = {}
        self.held_at: dict[str, int] = {}  # id -> when found, for alerts that had to wait
        self.wallets = warm.wallets
        self.moves = engine_moves.MoveTracker(self.cfg.move_params)
        self.wash = engine_wash.WashBook(min_alert_usd=self.cfg.wash_min_usd)
        self.threads = ThreadBook()
        self.clock = start_ts
        self.closed = start_ts // MINUTE * MINUTE
        # None until the first batch, if the caller did not say where the warm state ends
        self.last_block: int | None = None if first_block is None else first_block - 1
        self.last_checkpoint = self.closed
        self.dirty: dict[str, Market] = {}  # focus markets with fills not yet screened
        self.pending: dict[str, Market] = {}  # focus markets with orders not yet scored
        self.hour_tables: list[pa.Table] = []
        self.counters = {"batches": 0, "fills": 0, "orders": 0, "orders_scored": 0,
                         "alerts_order": 0, "detector_runs": 0, "processing_s": 0.0}
        self._since_health = [0, 0.0]  # fills, seconds
        self._record: list[pa.Table] = []
        self._checkpoint_due = False
        self.attach(store, models=models, info=info, scores=scores, record_dir=record_dir,
                    forecaster=forecaster)
        self._register_known_moves()

    def attach(self, store, *, models=None, info=None, scores=None, record_dir=None,
               forecaster=None) -> None:
        self.store, self.info, self.scores = store, info, scores
        self.scorer = engine_orders.Scorer(models)
        self.forecaster = forecaster  # None: no predictions, everything else works
        if "threads" not in self.__dict__:  # a checkpoint from before there were threads
            self.threads = ThreadBook()
        self.record_dir = record_dir
        self.lag = None  # callable(to_ts) -> seconds behind the source
        self.on_minute = None  # callable(boundary), used by the evaluation

    def __getstate__(self):
        state = {k: v for k, v in self.__dict__.items() if k not in self._SERVICES}
        # The hour's tables are slices of the source's batches, and pickling a slice writes all
        # it was cut from (a checkpoint of 3.8 GB instead of 0.5 GB): save a copy of the rows.
        if self.hour_tables:
            hour = pa.concat_tables(self.hour_tables)
            state["hour_tables"] = [hour.take(np.arange(hour.num_rows))]
        return state

    def _register_known_moves(self) -> None:
        """Moves already visible at the start are remembered, not announced."""
        cutoff = self.closed
        for m in self.markets:
            m.eligible = self.moves.eligible(m)
            if m.eligible and m.fills is not None and m.last_fill_ts >= cutoff - 3 * HOUR:
                self.moves.step(m, cutoff, cutoff, silent=True)

    # --- ingest ---------------------------------------------------------------------------
    @property
    def next_block(self) -> int | None:
        """What to pass to `source.batches`: the block after the last one processed. After a
        restart the state is the checkpoint's, so this is the last durable block plus one."""
        return None if self.last_block is None else self.last_block + 1

    def _check_blocks(self, batch: TradeBatch) -> None:
        expected = self.next_block
        if batch.to_block < batch.from_block or expected not in (None, batch.from_block):
            raise BlockOrderError(f"expected a batch from block {expected}, got blocks "
                                  f"{batch.from_block} to {batch.to_block}")
        if batch.trades.num_rows:
            seen = pc.min_max(batch.trades.column("block_number")).as_py()
            if seen["min"] < batch.from_block or seen["max"] > batch.to_block:
                raise BlockOrderError(f"batch {batch.from_block} to {batch.to_block} holds "
                                      f"fills of blocks {seen['min']} to {seen['max']}")

    def process(self, batch: TradeBatch) -> None:
        t0 = time.perf_counter()
        self._check_blocks(batch)  # before any state changes
        if batch.trades.num_rows:
            self._ingest(batch.trades)
        self.clock = max(self.clock, int(batch.to_ts))
        self.last_block = int(batch.to_block)
        self.counters["batches"] += 1
        cutoff = self.clock // MINUTE * MINUTE
        if cutoff > self.closed:
            self._close(cutoff)
        seconds = time.perf_counter() - t0
        self.counters["processing_s"] += seconds
        self._since_health[1] += seconds
        if self._checkpoint_due:
            self.checkpoint()

    def _market(self, mids: list[str]) -> list[Market | None]:
        """The state of each id, made on first sight; None for a market that is not analysed."""
        new = [i for i in mids if i not in self.by_id and i not in self.skipped]
        if new:
            # without a provider (tests, tools) every market is analysed
            meta = self.info.lookup(new) if self.info else dict.fromkeys(new, MarketMeta(True))
            for mid in new:
                focus, end_ts, question = meta.get(mid, UNKNOWN)
                if focus is False:
                    self.skipped.add(mid)
                    # only after a restart can it have alerts: shown before the answer changed
                    self.store.withdraw_market(mid, self.clock, NOT_ANALYSED)
                    continue
                m = Market(len(self.markets), mid, focus, end_ts, question)
                self.markets.append(m)
                self.by_id[mid] = m
                if focus is None:
                    self.unresolved[mid] = m
        return [self.by_id.get(i) for i in mids]

    def _ingest(self, table: pa.Table) -> None:
        n = table.num_rows

        def num(name: str) -> np.ndarray:
            return table.column(name).to_numpy()

        ts = num("timestamp").astype(np.int64)
        block = num("block_number").astype(np.int64)
        log = num("log_index").astype(np.int64)
        price, usd, tok = num("yes_price"), num("usd_amount"), num("token_amount")
        buys = pc.equal(table.column("taker_direction"), "BUY").to_numpy(zero_copy_only=False)
        side1 = pc.equal(table.column("nonusdc_side"), "token1").to_numpy(zero_copy_only=False)
        mcode, mids = _strings(table, "market_id")
        ms = self._market(mids)
        midx = np.array([-1 if m is None else m.idx for m in ms], np.int64)[mcode]

        maker_i, makers = _strings(table, "maker")
        taker_i, takers = _strings(table, "taker")
        maker_w = np.array([wallet_id(a) for a in makers], np.uint64)
        taker_w = np.array([wallet_id(a) for a in takers], np.uint64)
        wa, wb = maker_w[maker_i], taker_w[taker_i]
        for w, a in zip(maker_w.tolist(), makers, strict=True):
            self.wash.addr[w] = a
        for w, a in zip(taker_w.tolist(), takers, strict=True):
            self.wash.addr[w] = a

        # when each wallet was first seen, as maker or taker
        for inverse, wallets in ((maker_i, maker_w), (taker_i, taker_w)):
            first = np.full(len(wallets), np.iinfo(np.int64).max)
            np.minimum.at(first, inverse, ts)
            self.wallets.seen_many(wallets, first)

        washrows = np.empty(n, engine_wash.WASH)
        for name, col in (("m", midx), ("ts", ts), ("block", block), ("log", log), ("wa", wa),
                          ("wb", wb), ("buys", buys), ("side1", side1), ("q", tok),
                          ("p", price), ("usd", usd)):
            washrows[name] = col
        self.wash.add(washrows[midx >= 0])

        self._add_fills(mcode, ms, ts, block, log, price, usd, tok, wa, wb)
        self._add_orders(mcode, mids, ms, takers, taker_i, taker_w, buys, side1, ts, block, log,
                         price, usd, tok)
        self.hour_tables.append(table)
        self.counters["fills"] += n
        self._since_health[0] += n

    def _add_fills(self, mcode, ms, ts, block, log, price, usd, tok, wa, wb) -> None:
        rows = np.empty(len(ts), FILL)
        wa, wb = wa.astype(np.uint32), wb.astype(np.uint32)
        for name, col in zip(FILL.names, (ts, block, log, price, usd, tok, wa, wb), strict=True):
            rows[name] = col
        order = np.argsort(mcode, kind="stable")
        rows, codes = rows[order], mcode[order]
        cut = np.concatenate([[0], np.flatnonzero(np.diff(codes)) + 1, [len(codes)]])
        for a, b in zip(cut[:-1].tolist(), cut[1:].tolist(), strict=True):
            m = ms[int(codes[a])]
            if m is None:
                continue
            part = rows[a:b]
            m.start_window(window_of(int(part["ts"][0])))
            m.n_fills += b - a
            m.usd += float(part["usd"].sum())
            m.last_ts = max(m.last_ts, int(part["ts"].max()))
            m.add_fills(part)
            first = int(part["ts"].min()) // MINUTE * MINUTE
            if m.screen_from is None or first < m.screen_from:
                m.screen_from = first
            self.dirty[m.mid] = m

    def _add_orders(self, mcode, mids, ms, takers, taker_i, taker_w, buys, side1, ts, block, log,
                    price, usd, tok) -> None:
        ydir = np.where(buys == side1, 1, -1).astype(np.int8)
        o = engine_orders.group_orders(mcode, block, taker_w[taker_i], ydir, ts, log, price, usd,
                                       tok, buys)
        self.counters["orders"] += len(o["ts"])
        codes = [market_code(i) for i in mids]
        cols = [o[c].tolist() for c in ("market", "block", "first_log", "taker", "direction",
                                        "ts", "usd", "n_fills", "vwap", "last_price", "is_buy",
                                        "row")]
        for mc, blk, first_log, taker, d, t, u, nf, vwap, last, is_buy, row in zip(*cols,
                                                                                  strict=True):
            history = self.wallets.order(taker, codes[mc], u, t)  # every market feeds history
            m = ms[mc]
            if m is None:
                continue
            if m.orders is None:
                m.orders = Buf(ORDER)
            m.order_ts_max = max(m.order_ts_max, t)
            m.orders.append((m.order_ts_max, u, vwap, last, nf, d, is_buy))
            m.pending.append((t, blk, first_log, *history, takers[taker_i[row]]))
            self.pending[m.mid] = m

    # --- boundaries -------------------------------------------------------------------------
    def _close(self, cutoff: int) -> None:
        now, prev = self.clock, self.closed
        self._resolve(now)
        self._score(now)
        for mid, m in list(self.dirty.items()):
            eligible = self.moves.eligible(m)
            if eligible:
                if not m.eligible:  # look back: a candidate may have formed just before
                    m.screen_from = min(m.screen_from, cutoff - 3 * HOUR)
                self.moves.step(m, cutoff, now)
            m.eligible = eligible
            if m.last_fill_ts >= cutoff:
                m.screen_from = cutoff
            else:
                m.screen_from = None
                del self.dirty[mid]
        self.moves.run_due(self.by_id, cutoff, now)
        if cutoff // HOUR > prev // HOUR:
            self._close_hour(prev, cutoff, now)
        changed = self.moves.drain()
        for row in [*changed, *self.wash.drain()]:
            self._publish(row, now)
        self._expire(now)
        self._tell(changed, now)
        self.closed = cutoff
        self.counters["detector_runs"] = self.moves.detector_runs
        self.store.health(cutoff, self._since_health[0], self.lag(now) if self.lag else 0.0,
                          round(self._since_health[1], 4), 0)
        self._since_health = [0, 0.0]
        self.store.set_state(self.start_ts, self.last_block, self.clock, self.counters)
        self.store.commit()
        if self.on_minute:
            self.on_minute(cutoff)

    def _tell(self, moves: list[dict], now: int) -> None:
        """Settle the threads with this minute's moves, then publish new forecasts. In this
        order, so that a forecast is never opened on a move the engine has just seen."""
        res, self.scored = self.scored, None
        if self.forecaster is None:
            return
        for row in moves:
            m = self.by_id.get(row["market_id"])
            if m is not None and m.focus:
                self.threads.on_move(row, self.store, now)
        if res is not None:
            self.threads.look(res, self.moves, self.forecaster, self.store, now)
        self.threads.tick(self.by_id, self.store, now)
        self.counters["markets_watched"] = len(self.threads.watched)

    def _score(self, now: int) -> None:
        self.scored = None
        if not self.pending:
            return
        todo, self.pending = list(self.pending.values()), {}
        res = self.scorer.score([m for m in todo if self.moves.eligible(m)])
        for m in todo:
            m.pending = []
            m.trim_orders()
        if res is None:
            return
        c, self.scored = res["cols"], res
        self.counters["orders_scored"] += len(c["ts"])
        if self.record_dir is not None:
            self._record_orders(res)
        hit = np.flatnonzero((c["score_a"] >= np.float32(self.cfg.order_threshold))
                             & (c["usd"] >= self.cfg.order_min_usd))
        for i in hit.tolist():
            trader = self.scores.lookup(wallet_id(res["taker"][i]), now) if self.scores else None
            a = engine_orders.alert_of(res, i, self.cfg.order_threshold, trader)
            row = {"id": a["id"], "type": "order", "market_id": res["markets"][i].mid,
                   "created_ts": now, "event_ts": int(c["ts"][i]), "updated_ts": now,
                   "status": "final", "severity": a["severity"], "payload": a["payload"]}
            self._publish(row, now)
            if self.forecaster is not None and res["markets"][i].focus:
                self.threads.on_order(row, self.store, now)
            self.counters["alerts_order"] += 1

    # --- markets that are not named yet -------------------------------------------------------
    def _write(self, row: dict) -> None:
        m = self.by_id[row["market_id"]]
        row["payload"]["question"] = m.question
        if row["id"] in self.held_at:
            row["payload"]["detected_ts"] = self.held_at[row["id"]]
        if m.focus is None:
            row["payload"]["unnamed"] = True
        else:
            row["payload"].pop("unnamed", None)
        self.store.upsert_alert(**row)

    def _publish(self, row: dict, now: int) -> None:
        """Write an alert, or hold it while its market may turn out not to be analysed."""
        m = self.by_id.get(row["market_id"])
        if m is None:
            return
        if m.focus is None:
            queue = self.waiting.setdefault(m.mid, {})
            entry = queue.setdefault(row["id"], [row, now, None])
            entry[0] = row
            if entry[2] is None:
                if row["status"] == "withdrawn":
                    del queue[row["id"]]  # never shown, so nothing to take back
                return
            row = {**row, "created_ts": entry[2]}
        self._write(row)

    def _expire(self, now: int) -> None:
        for queue in self.waiting.values():
            for rid, entry in queue.items():
                if entry[2] is None and now - entry[1] >= self.cfg.hold_unnamed_s:
                    entry[2], self.held_at[rid] = now, entry[1]
                    self._write({**entry[0], "created_ts": now})

    def _resolve(self, now: int) -> None:
        """Ask again about markets that were unknown."""
        if not self.unresolved:
            return
        meta = self.info.lookup(list(self.unresolved))
        for mid, m in list(self.unresolved.items()):
            got = meta.get(mid, UNKNOWN)
            if got.focus is None:
                continue
            del self.unresolved[mid]
            queue = self.waiting.pop(mid, {})
            if not got.focus:
                self._drop(m, now)
                continue
            m.focus, m.end_ts, m.question = got
            for rid, (row, found, shown) in queue.items():
                if shown is None:
                    self.held_at[rid] = found
                self._write({**row, "created_ts": shown or now, "updated_ts": now})

    def _drop(self, m: Market, now: int) -> None:
        """A market turned out not to be analysed: forget it and take back what was shown."""
        self.store.withdraw_market(m.mid, now, NOT_ANALYSED)
        self.wash.forget(m.idx)
        self.moves.forget(m.mid)
        m.focus, m.fills, m.orders, m.pending = False, None, None, []
        for d in (self.by_id, self.dirty, self.pending):
            d.pop(m.mid, None)
        self.skipped.add(m.mid)

    def memory(self) -> dict:
        """What the state holds, in MB (arrays by allocated size; dicts estimated)."""
        mb = lambda n: round(n / 2**20, 1)  # noqa: E731
        w = self.wallets
        live = [m for m in self.markets if m.focus is not False]
        fills = [m.fills.a.nbytes for m in live if m.fills is not None]
        orders = [m.orders.a.nbytes for m in live if m.orders is not None]
        return {
            "wallet_history": mb(sum(getattr(w, n).nbytes for n, _ in w.COLS)
                                 + 200 * len(w.delta)),
            "wallet_market_pairs": mb(w.base_keys.nbytes + w.base_usd.nbytes + 100 * len(w.new)),
            "recent_fills": mb(sum(fills)),
            "recent_orders": mb(sum(orders)),
            # the object, its two buffers and two array headers, and the question text
            "market_objects": mb(550 * len(self.markets)
                                 + sum(len(m.question or "") for m in self.markets)),
            "wash_day_fills": mb(self.wash.buf.a.nbytes),
            "wash_addresses": mb(180 * len(self.wash.addr)),
            "hour_of_trades": mb(sum(t.get_total_buffer_size() for t in self.hour_tables)),
        }

    def sizes(self) -> dict:
        """Counts that grow with time, to project memory on a long run."""
        self.wallets.compact()
        return {"wallets": len(self.wallets.ids), "wallet_market_pairs":
                len(self.wallets.base_keys), "markets": len(self.markets),
                "skipped_markets": len(self.skipped), "unresolved_markets": len(self.unresolved)}

    def _close_hour(self, prev: int, cutoff: int, now: int) -> None:
        hour = cutoff // HOUR * HOUR
        for day in range(prev // DAY, cutoff // DAY):  # days that ended since the last close
            self.wash.run((day + 1) * DAY, now, self.markets, self.scores)
            self.wash.end_day(day, now)
        if hour % DAY:
            self.wash.run(hour, now, self.markets, self.scores)
        self.store.write_trades(hour - HOUR, self.hour_tables)
        self.hour_tables = []
        self.store.prune(cutoff)
        self._flush_record(hour - HOUR)
        if self.record_dir is None:  # day totals are only for the evaluation's record
            self.wash.finished_days.clear()
        self.wallets.compact()
        if cutoff // DAY > prev // DAY:
            self._evict(cutoff)
        release_memory()
        if cutoff - self.last_checkpoint >= self.cfg.checkpoint_every_s:
            self._checkpoint_due = True

    def _evict(self, cutoff: int) -> None:
        for m in self.markets:
            if m.fills is not None:
                m.trim_fills(cutoff - engine_moves.TRAIL_S - HOUR)
                if not len(m.fills):
                    m.fills, m.last_fill_ts, m.unsorted = None, 0, False
            if m.orders is not None and not m.pending and m.last_ts < cutoff - IDLE_EVICT_S:
                m.orders = None
        self.moves.evict(cutoff - engine_moves.TRAIL_S - DAY)

    def checkpoint(self) -> None:
        """Save the state. Trades of closed hours are on disk by then, and replaying from
        `last_block` rebuilds the rest."""
        self._checkpoint_due = False
        self.last_checkpoint = self.closed
        self.store.save_checkpoint(self)

    def finish(self, end_ts: int) -> None:
        """The source has nothing more before `end_ts`: close what that time closes."""
        self.clock = max(self.clock, end_ts)
        cutoff = self.clock // MINUTE * MINUTE
        if cutoff > self.closed:
            self._close(cutoff)
        self.store.write_trades(self.clock // HOUR * HOUR, self.hour_tables)
        self._flush_record(self.clock // HOUR * HOUR, final=True)

    # --- records for the evaluation -----------------------------------------------------------
    def _record_orders(self, res: dict) -> None:
        cols = {k: v for k, v in res["cols"].items() if k != "wallet_known"}
        cols["market_id"] = pa.array([m.mid for m in res["markets"]])
        cols["reasons"] = pa.array(res["reasons"], pa.list_(pa.string()))
        self._record.append(pa.table(cols))

    def _flush_record(self, hour: int, final: bool = False) -> None:
        if self.record_dir is None:
            return
        self.record_dir.mkdir(parents=True, exist_ok=True)
        if self._record:
            pq.write_table(pa.concat_tables(self._record),
                           self.record_dir / f"orders-{hour}.parquet", compression="zstd")
            self._record = []
        days = list(self.wash.finished_days)
        if final:  # the day still running when the source ended
            today = (self.closed - 1) // DAY
            days += [(today, m, w, u) for m, (w, u) in self.wash.market_usd.items()]
        if days:
            day, m, wash, usd = zip(*days, strict=True)
            pq.write_table(pa.table({
                "day": day, "market_id": [self.markets[i].mid for i in m], "wash_usd": wash,
                "usd": usd}), self.record_dir / "wash_days.parquet")
