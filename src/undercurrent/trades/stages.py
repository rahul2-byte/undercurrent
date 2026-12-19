"""The trade anomaly pipeline, part 2: the worker functions that read the warehouse.

What: three independent kinds of jobs, all run in separate processes by `run.py`:
  * `wallet_bucket`: for one hash bucket of wallets, group ALL fills of the warehouse into taker
    orders and compute each order's wallet history so far (DuckDB window functions);
  * `market_chunk`: for a chunk of (market, window) pairs, group fills into orders and compute the
    market-relative features and the weak label (numpy, `core.py`);
  * `assemble_chunk`: join the two by the order key and write the chunk's feature file.

Why this split: wallet history crosses markets (a wallet's earlier orders may be anywhere), market
features cross wallets (they need the market's other orders). Chunking by wallet hash for the one
and by market for the other keeps every job small; the order key (block << 20 | log_index, unique
on chain) joins them. See docs/decisions/0007-trade-anomaly-design.md.
"""

from __future__ import annotations

import os
import time
from dataclasses import dataclass
from pathlib import Path

import duckdb
import numpy as np
import pyarrow as pa
import pyarrow.parquet as pq

from undercurrent import config
from undercurrent.moves.run import open_reader
from undercurrent.trades import core
from undercurrent.trades.core import FEATURES_B, LOG_SHIFT, SQL_YES_DIR, Orders

SPLIT_NAMES = ["train", "embargo", "val", "test"]


@dataclass(frozen=True)
class Splits:
    """Time split with embargoes. Cut-offs are unix seconds (UTC).

    election_2024 is entirely `train`. Inside recent_2026: train before `val_start - embargo`,
    val from `val_start` to `test_start - embargo`, test from `test_start`; the `embargo` hours
    before each cut-off belong to no set, because a label looks 6 h ahead and an order just
    before a cut-off would otherwise share its future with the first orders after it.
    """

    val_start: int = 1_794_182_400  # 2026-11-10 00:00 UTC
    test_start: int = 1_795_651_200  # 2026-11-25 00:00 UTC
    embargo_s: int = 6 * 3600
    recent_window: str = "recent_2026"

    def assign(self, window: str, ts: np.ndarray) -> np.ndarray:
        """int8 codes into SPLIT_NAMES."""
        if window != self.recent_window:
            return np.zeros(len(ts), dtype=np.int8)
        code = np.zeros(len(ts), dtype=np.int8)
        code[ts >= self.val_start - self.embargo_s] = 1
        code[ts >= self.val_start] = 2
        code[ts >= self.test_start - self.embargo_s] = 1
        code[ts >= self.test_start] = 3
        return code


# ------------------------------------------------------------------------------------------
# Wallet history
# ------------------------------------------------------------------------------------------

def wallet_bucket(args: tuple) -> dict:
    """Wallet features of every order, for the wallets whose address hashes into bucket `b`.

    Orders of ALL warehouse markets are built (a wallet's history is not limited to the analysed
    markets), then the rows of the analysed markets are written to wallets-<b>.parquet.
    "Prior" always means strictly earlier in chain order (block, log_index), so a wallet's feature
    row never depends on its own later orders.
    """
    b, n_buckets, work_dir, spill, market_ids = args
    t0 = time.time()
    con = open_reader(memory="1GB", spill=Path(spill) / f"w{os.getpid()}")
    con.execute("SET threads = 4")
    try:
        con.register("uni", pa.table({"market_id": pa.array(market_ids)}))
        # First time each wallet appears in the data, as taker or as maker (age feature).
        con.execute(f"""
            CREATE TEMP TABLE first_seen AS
            SELECT w, min(ts) AS first_ts FROM (
              SELECT taker AS w, min(timestamp)::BIGINT AS ts FROM trades_by_market
              WHERE hash(taker) % {n_buckets} = {b} GROUP BY taker
              UNION ALL
              SELECT maker, min(timestamp)::BIGINT FROM trades_by_market
              WHERE hash(maker) % {n_buckets} = {b} GROUP BY maker) GROUP BY w""")
        con.execute(f"""
            CREATE TEMP TABLE ord AS
            SELECT market_id, block_number::BIGINT AS block, taker, ydir,
                   min(timestamp)::BIGINT AS ts, min(log_index)::BIGINT AS first_log,
                   sum(usd_amount) AS usd
            FROM (SELECT market_id, block_number, taker, timestamp, log_index, usd_amount,
                         {SQL_YES_DIR} AS ydir
                  FROM trades_by_market WHERE hash(taker) % {n_buckets} = {b}) f
            GROUP BY market_id, block_number, taker, ydir""")
        con.execute(f"""
            CREATE TEMP TABLE ord2 AS
            SELECT *, (block << {LOG_SHIFT}) + first_log AS okey,
                   coalesce(sum(usd) OVER pm, 0) AS prior_usd_mkt,
                   (row_number() OVER (PARTITION BY taker, market_id ORDER BY block, first_log)
                    = 1)::INT AS first_in_mkt
            FROM ord
            WINDOW pm AS (PARTITION BY taker, market_id ORDER BY block, first_log
                          ROWS BETWEEN UNBOUNDED PRECEDING AND 1 PRECEDING)""")
        out = Path(work_dir) / f"wallets-{b:03d}.parquet"
        con.execute(f"""
            COPY (
              SELECT okey, taker, prior_orders, prior_usd, prior_markets, prior_usd_mkt,
                     (ts - first_ts)::DOUBLE AS age_s
              FROM (
                SELECT o.okey, o.taker, o.market_id, o.ts, o.prior_usd_mkt, f.first_ts,
                       count(*) OVER pw AS prior_orders,
                       coalesce(sum(o.usd) OVER pw, 0) AS prior_usd,
                       coalesce(sum(o.first_in_mkt) OVER pw, 0) AS prior_markets
                FROM ord2 o JOIN first_seen f ON f.w = o.taker
                WINDOW pw AS (PARTITION BY o.taker ORDER BY o.block, o.first_log
                              ROWS BETWEEN UNBOUNDED PRECEDING AND 1 PRECEDING)
              ) WHERE market_id IN (SELECT market_id FROM uni)
            ) TO '{out}.tmp' (FORMAT parquet, COMPRESSION zstd)""")
        Path(f"{out}.tmp").replace(out)
        n = pq.ParquetFile(out).metadata.num_rows
    finally:
        con.close()
    return {"bucket": b, "rows": n, "seconds": time.time() - t0}


# ------------------------------------------------------------------------------------------
# Market features + label
# ------------------------------------------------------------------------------------------

MARKET_FEATURES = [
    "log_usd", "size_rel", "size_pct", "share_24h", "log_fills", "slip_logit", "log_mins_prev",
    "vol_1h", "abs_chg_1h", "align_1h", "side_price_logit", "log_orders_1h", "log_vol_24h",
    "is_buy",
]
HELPERS = ["size_ratio_p99", "slip_pp", "side_price", "mins_prev", "window_count"]


def fetch_orders(
    con: duckdb.DuckDBPyConnection, pairs: list[dict], before_block: int | None = None
) -> dict[str, np.ndarray]:
    """Taker orders of the given (market, window) pairs as numpy arrays, with column `k` = the
    pair's index. One order = fills of one taker in one block of one market with the same direction
    on the YES scale. Sorted by (k, block, first log index). `before_block` leaves out later
    blocks (the live engine's warm start must not see them)."""
    where = "" if before_block is None else f"WHERE t.block_number < {int(before_block)}"
    con.register("chunk", pa.table({
        "k": pa.array(range(len(pairs)), pa.int32()),
        "market_id": pa.array([r["market_id"] for r in pairs]),
        "win": pa.array([r["win"] for r in pairs]),
    }))
    cols = con.execute(f"""
        SELECT k, block::BIGINT AS block, min(ts)::BIGINT AS ts,
               min(log_index)::BIGINT AS first_log,
               sum(usd_amount) AS usd, count(*)::INTEGER AS n_fills,
               coalesce(sum(yes_price * token_amount) / nullif(sum(token_amount), 0),
                        avg(yes_price)) AS vwap,
               arg_max(yes_price, log_index) AS last_price,
               (2 * sum(CASE WHEN taker_direction = 'BUY' THEN usd_amount ELSE 0 END)
                  > sum(usd_amount)) AS is_buy,
               any_value(ydir)::TINYINT AS direction
        FROM (
          SELECT c.k, t.block_number AS block, t.taker, t.timestamp AS ts, t.log_index,
                 t.usd_amount, t.token_amount, t.yes_price, t.taker_direction,
                 {SQL_YES_DIR} AS ydir
          FROM chunk c JOIN trades_by_market t ON t.market_id = c.market_id AND t."window" = c.win
          {where}
        ) GROUP BY k, block, taker, ydir
        ORDER BY k, block, first_log""").fetchnumpy()
    con.unregister("chunk")
    return {k: np.asarray(v) for k, v in cols.items()}


def load_moves(path: Path, market_ids: list[str]) -> dict[str, dict[str, np.ndarray]]:
    """Moves of the given markets, as arrays per market."""
    t = pq.read_table(
        path, filters=[("market_id", "in", market_ids)],
        columns=["market_id", "direction", "kind", "start_ts", "start_block", "start_log_index",
                 "end_ts"],
    )
    ids = t.column("market_id").to_numpy(zero_copy_only=False)
    cols = {c: t.column(c).to_numpy(zero_copy_only=False) for c in t.column_names[1:]}
    out: dict[str, dict[str, np.ndarray]] = {}
    for m in np.unique(ids):
        sel = ids == m
        out[str(m)] = {c: v[sel] for c, v in cols.items()}
    return out


def market_chunk(args: tuple) -> dict:
    """Features, label and split of every order of a chunk of (market, window) pairs."""
    k, pairs, work_dir, spill, moves_path, splits = args
    t0 = time.time()
    con = open_reader(memory="1GB", spill=Path(spill) / f"m{os.getpid()}")
    con.execute("SET threads = 4")
    try:
        o = fetch_orders(con, pairs)
    finally:
        con.close()
    t_load = time.time() - t0
    moves = load_moves(Path(moves_path), [r["market_id"] for r in pairs])
    kk = o["k"]
    bounds = np.concatenate([[0], np.flatnonzero(np.diff(kk)) + 1, [len(kk)]])
    pieces: list[dict[str, np.ndarray]] = []
    ids: list[str] = []
    wins: list[str] = []
    counts: list[int] = []
    for a, b in zip(bounds[:-1], bounds[1:], strict=True):
        pair = pairs[int(kk[a])]
        sl = slice(a, b)
        orders = Orders(
            ts=o["ts"][sl], okey=(o["block"][sl] << LOG_SHIFT) + o["first_log"][sl],
            usd=o["usd"][sl], vwap=o["vwap"][sl], last_price=o["last_price"][sl],
            n_fills=o["n_fills"][sl], direction=o["direction"][sl], is_buy=o["is_buy"][sl],
        )
        f = core.market_features(orders)
        mv = moves.get(pair["market_id"])
        win_end = config.WINDOW_BOUNDS[pair["win"]][1]
        if mv is None:
            label = core.label_orders(orders.ts, orders.okey, orders.direction,
                                      np.zeros(0, np.int64), np.zeros(0, np.int64),
                                      np.zeros(0, np.int64), np.zeros(0, bool), np.zeros(0, bool),
                                      censor_after=win_end - core.HORIZON_S)
        else:
            label = core.label_orders(
                orders.ts, orders.okey, orders.direction,
                (mv["start_block"].astype(np.int64) << LOG_SHIFT) + mv["start_log_index"],
                mv["start_ts"].astype(np.int64), mv["end_ts"].astype(np.int64),
                mv["direction"] == "up", mv["kind"] == "information",
                censor_after=win_end - core.HORIZON_S,
            )
        f.update(ts=orders.ts, okey=orders.okey, block=o["block"][sl],
                 first_log=o["first_log"][sl], direction=orders.direction.astype(np.int8),
                 usd=orders.usd, vwap=orders.vwap, n_fills=orders.n_fills, label=label,
                 split=splits.assign(pair["win"], orders.ts))
        pieces.append(f)
        ids.append(pair["market_id"])
        wins.append(pair["win"])
        counts.append(b - a)
    cols: dict[str, pa.Array] = {
        "market_id": pa.array(np.repeat(np.array(ids, dtype=object), counts).tolist()),
        "window": pa.array(np.repeat(np.array(wins, dtype=object), counts).tolist()),
    }
    names = ["ts", "okey", "block", "first_log", "direction", "usd", "vwap", "n_fills", "label",
             "split", *MARKET_FEATURES, *HELPERS]
    for nme in names:
        arr = np.concatenate([p[nme] for p in pieces]) if pieces else np.zeros(0)
        if nme in ("ts", "okey", "block", "first_log"):
            arr = arr.astype(np.int64)
        elif nme in ("direction", "label", "split"):
            arr = arr.astype(np.int8)
        elif nme == "n_fills":
            arr = arr.astype(np.int32)
        elif nme in ("usd", "vwap"):
            arr = arr.astype(np.float64)
        else:
            arr = arr.astype(np.float32)
        cols[nme] = pa.array(arr)
    table = pa.table(cols)
    out = Path(work_dir) / f"market-{k:04d}.parquet"
    pq.write_table(table, f"{out}.tmp", compression="zstd")
    Path(f"{out}.tmp").replace(out)
    split = table.column("split").to_numpy()
    label = table.column("label").to_numpy()
    return {
        "k": k, "orders": table.num_rows, "fills": sum(r["n"] for r in pairs),
        "by_split": {s: int((split == i).sum()) for i, s in enumerate(SPLIT_NAMES)},
        "train_pos": int(((split == 0) & (label == 1)).sum()),
        "train_neg": int(((split == 0) & (label == 0)).sum()),
        "val_labelled": int(((split == 2) & (label >= 0)).sum()),
        "load_s": t_load, "seconds": time.time() - t0,
    }


# ------------------------------------------------------------------------------------------
# Join with wallet history
# ------------------------------------------------------------------------------------------

WALLET_FEATURES = [
    "log_age", "log_prior_orders", "log_prior_markets", "log_prior_usd", "wallet_mkt_share",
    "is_fresh",
]
WALLET_RAW = ["prior_orders", "age_s"]


def wallet_features(
    window: np.ndarray, ts: np.ndarray, prior_orders: np.ndarray, prior_usd: np.ndarray,
    prior_markets: np.ndarray, prior_usd_mkt: np.ndarray, age_s: np.ndarray,
) -> dict[str, np.ndarray]:
    """Model features from the raw wallet history. Blank (NaN) during the burn-in after a data
    window opens, when "new wallet" cannot be told from "wallet seen before the data began"."""
    names, inv = np.unique(np.asarray(window, dtype=object).astype(str), return_inverse=True)
    starts = np.array([config.WINDOW_BOUNDS[w][0] for w in names], dtype=np.int64)
    start = starts[inv] if len(names) else np.zeros(0, np.int64)
    known = ts >= start + core.WALLET_BURN_IN_S
    nan = np.float32(np.nan)
    f = {
        "log_age": np.log1p(np.maximum(age_s, 0)),
        "log_prior_orders": np.log1p(prior_orders),
        "log_prior_markets": np.log1p(prior_markets),
        "log_prior_usd": np.log1p(prior_usd),
        "wallet_mkt_share": np.where(prior_usd > 0, prior_usd_mkt / np.maximum(prior_usd, 1e-9), 0),
        "is_fresh": ((age_s < 86400) & (prior_orders < 3)).astype(np.float64),
    }
    out = {k: np.where(known, v, nan).astype(np.float32) for k, v in f.items()}
    out["wallet_known"] = known
    return out


def assemble_chunk(args: tuple) -> dict:
    """Join one market chunk with the wallet files and write features-<k>.parquet."""
    k, work_dir, spill = args
    t0 = time.time()
    work = Path(work_dir)
    con = duckdb.connect()
    con.execute("SET memory_limit = '1GB'")
    con.execute("SET threads = 4")
    spill_dir = Path(spill) / f"a{os.getpid()}"
    spill_dir.mkdir(parents=True, exist_ok=True)
    con.execute(f"SET temp_directory = '{spill_dir}'")
    try:
        m_path = work / f"market-{k:04d}.parquet"
        w_glob = str(work / "wallets-*.parquet")
        t = con.sql(f"""
            SELECT m.*, w.taker, w.prior_orders, w.prior_usd, w.prior_markets, w.prior_usd_mkt,
                   w.age_s
            FROM read_parquet('{m_path}') m
            LEFT JOIN read_parquet('{w_glob}') w ON w.okey = m.okey
            ORDER BY m.market_id, m.okey""").to_arrow_table()
    finally:
        con.close()
    n_market_rows = pq.ParquetFile(m_path).metadata.num_rows
    if t.num_rows != n_market_rows:  # the key (block, log_index) is unique on chain; keep it so
        raise RuntimeError(f"join changed the row count ({n_market_rows} -> {t.num_rows}): "
                           "duplicate order keys in the wallet files")
    n_missing = int(t.column("taker").null_count)
    window = t.column("window").to_numpy(zero_copy_only=False)

    def num(name: str) -> np.ndarray:
        return np.nan_to_num(t.column(name).to_numpy(zero_copy_only=False).astype(np.float64))

    wf = wallet_features(
        window, t.column("ts").to_numpy(), num("prior_orders"), num("prior_usd"),
        num("prior_markets"), num("prior_usd_mkt"), num("age_s"),
    )
    wf["prior_orders"] = num("prior_orders").astype(np.float32)
    wf["age_s"] = num("age_s").astype(np.float32)
    drop = ["prior_usd", "prior_markets", "prior_usd_mkt", "prior_orders", "age_s"]
    t = t.drop_columns(drop)
    for name, arr in wf.items():
        t = t.append_column(name, pa.array(arr))
    out = work / f"features-{k:04d}.parquet"
    pq.write_table(t, f"{out}.tmp", compression="zstd")
    Path(f"{out}.tmp").replace(out)
    return {"k": k, "rows": t.num_rows, "missing_wallet_rows": n_missing,
            "seconds": time.time() - t0}


def feature_matrix(t: pa.Table, names: list[str] = FEATURES_B) -> np.ndarray:
    """(rows x features) float32 matrix, NaN where a feature is undefined."""
    if t.num_rows == 0:
        return np.zeros((0, len(names)), np.float32)
    return np.column_stack(
        [t.column(c).to_numpy(zero_copy_only=False).astype(np.float32) for c in names])
