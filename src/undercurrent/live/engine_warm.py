"""Warm start of the live engine: everything it knows at the start time, and nothing later.

What: reads the warehouse for blocks before the start block: every wallet's history, and for each
analysed market that traded in the last 14 days its trade and USD counts, the last 5 days of fills
and the recent orders. Also the lookups the engine uses while running: trader scores computed
before the alert, and the order alert threshold from the week before the start. Which markets are
analysed, and their names, come from the metadata provider (`engine_meta`).

Why this way: a detector that starts with empty memory would call every wallet new and every
market thin. Blocks, not timestamps, separate "before" from "after", the same cut the replay uses.
The result is cached per start block, because the wallet history scans the whole archive; the
provider's answers are applied again after loading, so the cache serves both metadata modes.
"""

from __future__ import annotations

import pickle
import shutil
from dataclasses import dataclass
from pathlib import Path

import duckdb
import numpy as np
import pyarrow as pa
import pyarrow.parquet as pq

from undercurrent.live.engine_meta import UNKNOWN, MarketProvider
from undercurrent.live.engine_state import (
    FILL,
    KEEP_ORDER_SECONDS,
    KEEP_ORDERS,
    MASK,
    ORDER,
    PAIR_MULT,
    Buf,
    Market,
    Wallets,
    market_code,
    window_of,
)
from undercurrent.moves.run import make_chunks
from undercurrent.trades import stages
from undercurrent.trades.core import MIN_HISTORY, WINDOW_SECONDS
from undercurrent.wallets.periods import P2_START, period_start_end

N_BUCKETS = 8
ACTIVE_DAYS = 14  # markets idle longer than this before the start begin empty
PAIR_DAYS = 30  # (wallet, market) history is kept for markets that traded this recently
TRAIL_DAYS = 5
CHUNK_FILLS = 2_000_000
CACHE_VERSION = 5
ORDER_USD_FLOOR = 1_000.0
ORDER_ALERTS_PER_DAY = 100
DEFAULT_THRESHOLD = 0.999
_W64 = "('0x' || right({}, 16))::UBIGINT"  # the same rule as engine_state.wallet_id


def open_warehouse(path: Path, memory: str = "900MB") -> duckdb.DuckDBPyConnection:
    """Read-only access to the warehouse; temporary tables live in an in-memory database."""
    con = duckdb.connect()
    con.execute(f"ATTACH '{path}' AS w (READ_ONLY)")
    con.execute("USE w")
    con.execute(f"SET memory_limit = '{memory}'")
    con.execute("SET threads = 4")
    return con


# --- wallet history ---------------------------------------------------------------------------

def warm_wallets(
    con: duckdb.DuckDBPyConnection, start_block: int, pair_markets: list[str]
) -> Wallets:
    """Orders, USD and markets per wallet before `start_block` (all markets, both windows: the
    batch job's definition), and USD per (wallet, market) for the markets that can trade again."""
    b0 = int(start_block)
    res = con.execute(f"""
        SELECT {_W64.format('w')} AS w, min(ts)::BIGINT AS ts FROM (
          SELECT taker AS w, min(timestamp) AS ts FROM trades_by_market
          WHERE block_number < {b0} GROUP BY taker
          UNION ALL
          SELECT maker, min(timestamp) FROM trades_by_market
          WHERE block_number < {b0} GROUP BY maker) GROUP BY 1 ORDER BY 1""").fetchnumpy()
    ids = np.asarray(res["w"], np.uint64)
    cols = {"ids": ids, "first": np.asarray(res["ts"], np.int32),
            "n": np.zeros(len(ids), np.int32), "usd": np.zeros(len(ids)),
            "mkts": np.zeros(len(ids), np.int32)}
    del res
    con.register("pm", pa.table({"market_id": pa.array(pair_markets, pa.string())}))
    keys, usds = [], []
    for b in range(N_BUCKETS):
        con.execute(f"""
            CREATE OR REPLACE TEMP TABLE p AS
            SELECT taker, market_id, count(*) AS n, sum(usd) AS usd FROM (
              SELECT taker, market_id, block_number,
                     (taker_direction = 'BUY') = (nonusdc_side = 'token1') AS up,
                     sum(usd_amount) AS usd
              FROM trades_by_market
              WHERE block_number < {b0} AND hash(taker) % {N_BUCKETS} = {b}
              GROUP BY taker, market_id, block_number, up)
            GROUP BY taker, market_id""")
        agg = con.execute(
            f"SELECT {_W64.format('taker')} AS w, sum(n)::BIGINT AS n, sum(usd) AS usd, "
            "count(*) AS m FROM p GROUP BY taker").fetchnumpy()
        at = ids.searchsorted(np.asarray(agg["w"], np.uint64))
        cols["n"][at], cols["usd"][at], cols["mkts"][at] = agg["n"], agg["usd"], agg["m"]
        del agg, at
        pairs = con.execute(
            f"SELECT {_W64.format('p.taker')} AS w, p.market_id AS m, p.usd AS usd FROM p "
            "SEMI JOIN pm ON pm.market_id = p.market_id").fetchnumpy()
        codes = np.fromiter((market_code(m) for m in pairs["m"]), np.uint64, len(pairs["m"]))
        keys.append(pairs["w"].astype(np.uint64) * np.uint64(PAIR_MULT & MASK) + codes)
        usds.append(np.asarray(pairs["usd"], np.float64))
    con.execute("DROP TABLE p")
    con.unregister("pm")
    key = np.concatenate(keys)
    keys.clear()
    usd = np.concatenate(usds)
    usds.clear()
    order = np.argsort(key, kind="stable")
    return Wallets(cols, key[order], usd[order])


# --- market state -----------------------------------------------------------------------------

def _columns(con: duckdb.DuckDBPyConnection, sql: str) -> list[np.ndarray]:
    return [np.asarray(v) for v in con.execute(sql).fetchnumpy().values()]


def warm_markets(
    con: duckdb.DuckDBPyConnection, start_block: int, start_ts: int, info: MarketProvider,
    log=print,
) -> list[Market]:
    """State of every market that traded in the 14 days before the start, except those the
    provider says are not analysed."""
    b0, window = int(start_block), window_of(start_ts)
    block_at = lambda t: con.execute(  # noqa: E731
        "SELECT coalesce(min(block_number), ?) FROM trades_by_market WHERE timestamp >= ? "
        "AND block_number < ?", [b0, int(t), b0]).fetchall()[0][0]
    recent_block = block_at(start_ts - ACTIVE_DAYS * 86_400)
    fill_block = block_at(start_ts - TRAIL_DAYS * 86_400)
    pairs = [{"market_id": r[0], "win": window, "n": r[1]} for r in con.execute(f"""
        SELECT market_id, count(*) FROM trades_by_market
        WHERE "window" = '{window}' AND block_number < {b0}
        GROUP BY market_id HAVING max(block_number) >= {recent_block}
        ORDER BY market_id""").fetchall()]
    meta = info.lookup([p["market_id"] for p in pairs])
    pairs = [p for p in pairs if meta.get(p["market_id"], UNKNOWN).focus is not False]
    markets = []
    for i, p in enumerate(pairs):
        m = Market(i, p["market_id"], *meta.get(p["market_id"], UNKNOWN))
        m.window = window
        markets.append(m)
    offset = 0
    chunks = make_chunks(pairs, CHUNK_FILLS)
    for c, chunk in enumerate(chunks):
        _warm_orders(con, chunk, markets[offset : offset + len(chunk)], b0, start_ts)
        _warm_fills(con, chunk, markets[offset : offset + len(chunk)], b0, fill_block, window)
        offset += len(chunk)
        log(f"  warm markets: chunk {c + 1}/{len(chunks)}")
    return markets


def _bounds(k: np.ndarray):
    """(key, start, end) of every run in a sorted key column."""
    if not len(k):
        return []
    cut = np.concatenate([[0], np.flatnonzero(np.diff(k)) + 1, [len(k)]])
    return zip(k[cut[:-1]].tolist(), cut[:-1].tolist(), cut[1:].tolist(), strict=True)


def _warm_orders(con, chunk, markets, b0: int, start_ts: int) -> None:
    o = stages.fetch_orders(con, chunk, before_block=b0)
    for k, a, b in _bounds(o["k"]):
        m = markets[k]
        m.n_fills, m.usd = int(o["n_fills"][a:b].sum()), float(o["usd"][a:b].sum())
        ts = np.maximum.accumulate(o["ts"][a:b].astype(np.int64))
        m.order_ts_max = m.last_ts = int(ts[-1])
        # keep the last 500, everything of the last 24 h and one order before it
        day = int(np.searchsorted(ts, start_ts - KEEP_ORDER_SECONDS, side="left")) - 1
        lo = max(0, min(b - a - KEEP_ORDERS, day))
        if ts[-1] < start_ts - WINDOW_SECONDS:  # idle: only "20 earlier orders" still matters
            lo = max(lo, b - a - MIN_HISTORY - 1)
        rows = np.empty(b - a - lo, ORDER)
        sl = slice(a + lo, b)
        rows["ts"] = ts[lo:]
        rows["usd"], rows["vwap"], rows["last"] = o["usd"][sl], o["vwap"][sl], o["last_price"][sl]
        rows["nf"], rows["dir"], rows["buy"] = o["n_fills"][sl], o["direction"][sl], o["is_buy"][sl]
        m.orders = Buf(ORDER)
        m.orders.extend(rows)


def _warm_fills(con, chunk, markets, b0: int, fill_block: int, window: str) -> None:
    con.register("chunk", pa.table({
        "k": pa.array(range(len(chunk)), pa.int32()),
        "market_id": pa.array([r["market_id"] for r in chunk])}))
    cols = _columns(con, f"""
        SELECT c.k, t.timestamp::BIGINT, t.block_number::BIGINT, t.log_index::BIGINT,
               t.yes_price, t.usd_amount, t.token_amount,
               {_W64.format('t.maker')}, {_W64.format('t.taker')}
        FROM chunk c JOIN trades_by_market t ON t.market_id = c.market_id
        WHERE t."window" = '{window}' AND t.block_number < {b0} AND t.block_number >= {fill_block}
        ORDER BY c.k, 2, 3, 4""")
    con.unregister("chunk")
    for k, a, b in _bounds(cols[0]):
        rows = np.empty(b - a, FILL)
        for name, col in zip(FILL.names, cols[1:], strict=True):
            rows[name] = col[a:b] & 0xFFFFFFFF if name in ("wa", "wb") else col[a:b]
        markets[k].add_fills(rows)


# --- cache ------------------------------------------------------------------------------------

@dataclass
class Warm:
    wallets: Wallets
    markets: list[Market]


def apply_meta(markets: list[Market], info: MarketProvider) -> list[Market]:
    """The provider's current answers, on markets that may come from the cache."""
    meta = info.lookup([m.mid for m in markets])
    kept = []
    for m in markets:
        m.focus, m.end_ts, m.question = meta.get(m.mid, UNKNOWN)
        if m.focus is not False:
            m.idx = len(kept)
            kept.append(m)
    return kept


def _pair_markets(
    con: duckdb.DuckDBPyConnection, start_block: int, start_ts: int, info: MarketProvider
) -> list[str]:
    """Markets whose (wallet, market) history is kept, decided on the past only: traded in the
    last day, or analysed and traded in the last 30 days."""
    rows = con.execute(f"""
        SELECT market_id, max(timestamp) >= {int(start_ts) - 86_400} FROM trades_by_market
        WHERE block_number < {int(start_block)} GROUP BY market_id
        HAVING max(timestamp) >= {int(start_ts) - PAIR_DAYS * 86_400}""").fetchall()
    meta = info.lookup([r[0] for r in rows])
    return [i for i, today in rows if today or meta.get(i, UNKNOWN).focus is not False]


def load_warm(
    con: duckdb.DuckDBPyConnection, warehouse: Path, start_block: int, start_ts: int,
    info: MarketProvider, cache_dir: Path | None = None, log=print,
) -> Warm:
    """Build the warm state, or read it from `cache_dir` if this warehouse already gave it."""
    path = None
    if cache_dir is not None:
        stamp = warehouse.stat()
        path = cache_dir / (f"warm-v{CACHE_VERSION}-b{start_block}-{stamp.st_size}"
                            f"-{int(stamp.st_mtime)}.pkl")
        if path.exists():
            log(f"warm start: cached state {path.name}")
            with open(path, "rb") as f:
                warm = pickle.load(f)
            warm.markets = apply_meta(warm.markets, info)
            return warm
    spill = (cache_dir or warehouse.parent) / "_spill"
    spill.mkdir(parents=True, exist_ok=True)
    con.execute(f"SET temp_directory = '{spill}'")
    con.execute("SET max_temp_directory_size = '6GB'")
    try:
        log("warm start: market state")
        markets = warm_markets(con, start_block, start_ts, info, log)
        log(f"warm start: wallet history ({len(markets):,} markets in memory)")
        wallets = warm_wallets(con, start_block, _pair_markets(con, start_block, start_ts, info))
    finally:
        shutil.rmtree(spill, ignore_errors=True)
    warm = Warm(wallets, markets)
    if path is not None:
        cache_dir.mkdir(parents=True, exist_ok=True)
        tmp = path.with_suffix(".tmp")
        with open(tmp, "wb") as f:
            pickle.dump(warm, f, protocol=pickle.HIGHEST_PROTOCOL)
        tmp.replace(path)
    return warm


# --- trader scores and the order threshold ----------------------------------------------------

def score_through(period: str) -> int:
    """The time up to which a period's scores read data: they exist only after it."""
    return P2_START if period == "p1" else period_start_end(period)[1]


class TraderScores:
    """Trader scores from the batch job, served only if computed before the time asked about."""

    PRIORITY = ("recent_2026", "p2", "p1", "election_2024")  # newest data first

    def __init__(self, path: Path, upto: int) -> None:
        self.tables: list[tuple[str, int, np.ndarray, dict[str, np.ndarray]]] = []
        if not path.exists():
            return
        con = duckdb.connect()
        for period in self.PRIORITY:
            through = score_through(period)
            if through > upto:
                continue
            c = con.execute(f"""
                SELECT {_W64.format('wallet')} AS w, n_orders, edge_6h, q_value, anom_pct
                FROM read_parquet('{path}') WHERE period = ? ORDER BY w""",
                            [period]).fetchnumpy()
            cols = {k: np.ma.filled(np.ma.asarray(c[k], np.float64), np.nan)
                    for k in ("n_orders", "edge_6h", "q_value", "anom_pct")}
            self.tables.append((period, through, np.asarray(c["w"], np.uint64), cols))
        con.close()

    def lookup(self, wallet: int, at: int) -> dict | None:
        key = np.uint64(wallet)
        for period, through, ids, cols in self.tables:
            if through > at:
                continue
            i = int(ids.searchsorted(key))
            if i < len(ids) and ids[i] == key:
                val = {k: None if np.isnan(v[i]) else round(float(v[i]), 5)
                       for k, v in cols.items()}
                return {"period": period, "data_through": through, **val}
        return None


def order_threshold(
    scores_path: Path, start_ts: int, per_day: int = ORDER_ALERTS_PER_DAY,
    min_usd: float = ORDER_USD_FLOOR, days: int = 7,
) -> float:
    """The unusual score an order must reach: the value that would have given about `per_day`
    alerts a day among orders of at least `min_usd` in the `days` before the start."""
    if not scores_path.exists():
        return DEFAULT_THRESHOLD
    want = per_day * days
    top = np.zeros(0, np.float32)
    # read in pieces and keep only the best: a database sort here cost the process 800 MB
    for b in pq.ParquetFile(scores_path).iter_batches(columns=["ts", "usd", "score_a"]):
        ts, usd, score = (b.column(i).to_numpy(zero_copy_only=False) for i in range(3))
        keep = (ts >= start_ts - days * 86_400) & (ts < start_ts) & (usd >= min_usd)
        top = np.concatenate([top, score[keep].astype(np.float32)])
        if len(top) > want:
            top = np.partition(top, len(top) - want)[-want:]
    return float(top.min()) if len(top) == want else DEFAULT_THRESHOLD
