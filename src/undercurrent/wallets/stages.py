"""Worker jobs of the trader pipeline: markouts per market chunk, wallet aggregates per address
bucket, and the one scan of raw fills for maker share and first appearance.

Why this split: markouts need all trades of a market (chunk by market, like the move and trade
jobs); wallet statistics need all orders of a wallet (bucket by the first hex digit of the address,
which the sorted order_markouts file can serve with row-group pruning). Both stay far below the 3
GB DuckDB limit per job.
"""

from __future__ import annotations

import os
import time
from pathlib import Path

import duckdb
import numpy as np
import pyarrow as pa
import pyarrow.parquet as pq

from undercurrent import config
from undercurrent.moves.run import open_reader
from undercurrent.wallets import markouts
from undercurrent.wallets.periods import P1_END, P2_START

MARKOUT_SCHEMA = pa.schema([
    ("taker", pa.string()), ("market_id", pa.string()), ("window", pa.string()),
    ("ts", pa.int64()), ("block_number", pa.int64()), ("log_index", pa.int64()),
    ("direction", pa.int8()), ("usd", pa.float32()), ("price", pa.float32()),
    ("mo_5m", pa.float32()), ("mo_1h", pa.float32()), ("mo_6h", pa.float32()),
    ("mo_24h", pa.float32()), ("cut", pa.uint8()),
    ("res_ret", pa.float32()), ("res_ts", pa.int64()), ("label", pa.int8()),
    ("mkt_start", pa.int64()),
])
HEX = "0123456789abcdef"
N_BUCKETS = len(HEX)


def _nullable(arr: np.ndarray, typ) -> pa.Array:
    return pa.array(arr, type=typ, mask=np.isnan(arr))


# ------------------------------------------------------------------------------------------
# Markouts
# ------------------------------------------------------------------------------------------

def markout_table(orders: dict[str, np.ndarray], trades: dict[str, np.ndarray],
                  res_ts: np.ndarray, yes_won: np.ndarray,
                  mkt_start: np.ndarray) -> pa.Table:
    """Markouts and resolution return for a batch of orders. Pure given its arrays (tested
    directly). `orders`: k, ts, block_number, log_index, direction, usd, price, end, plus
    string columns taker/market_id/window and label (float, NaN when undefined)."""
    mo, cut = markouts.future_markouts(
        orders["k"], orders["ts"], orders["block_number"], orders["direction"], orders["price"],
        orders["end"], trades["k"], trades["ts"], trades["block_number"], trades["price"])
    ret = markouts.resolution_return(orders["direction"], orders["price"], yes_won)
    label = orders["label"]
    return pa.table({
        "taker": orders["taker"], "market_id": orders["market_id"], "window": orders["window"],
        "ts": orders["ts"], "block_number": orders["block_number"],
        "log_index": orders["log_index"],
        "direction": pa.array(orders["direction"], pa.int8()),
        "usd": pa.array(orders["usd"], pa.float32()),
        "price": pa.array(orders["price"], pa.float32()),
        "mo_5m": _nullable(mo["5m"], pa.float32()), "mo_1h": _nullable(mo["1h"], pa.float32()),
        "mo_6h": _nullable(mo["6h"], pa.float32()), "mo_24h": _nullable(mo["24h"], pa.float32()),
        "cut": pa.array(cut, pa.uint8()),
        "res_ret": _nullable(ret, pa.float32()), "res_ts": pa.array(res_ts, pa.int64()),
        "label": pa.array(np.where(np.isnan(label), 0, label).astype(np.int8), pa.int8(),
                          mask=np.isnan(label)),
        "mkt_start": pa.array(mkt_start, pa.int64()),
    }, schema=MARKOUT_SCHEMA)


def markout_chunk(args: tuple) -> dict:
    """Worker: markouts of every order (from trade_scores.parquet) of one chunk of markets."""
    k, chunk, work_dir, spill, scores_path = args
    t0 = time.time()
    con = open_reader(memory="700MB", spill=Path(spill) / f"w{os.getpid()}")
    try:
        ids = pa.table({
            "k": pa.array(range(len(chunk)), pa.int32()),
            "market_id": pa.array([r["market_id"] for r in chunk]),
            "win": pa.array([r["win"] for r in chunk]),
        })
        con.register("chunk", ids)
        tr = con.execute(
            """SELECT c.k, t.timestamp::BIGINT AS ts, t.block_number::BIGINT AS block_number,
                      t.yes_price AS price
               FROM chunk c JOIN trades_by_market t
                 ON t.market_id = c.market_id AND t."window" = c.win
               ORDER BY c.k, t.block_number, t.log_index""").fetchnumpy()
        lo = min(r["market_id"] for r in chunk)
        hi = max(r["market_id"] for r in chunk)
        # the BETWEEN lets DuckDB skip row groups of the sorted scores file; the join is exact
        o = con.sql(
            """SELECT c.k, s.market_id, s."window", s.ts, s.block_number, s.log_index, s.taker,
                      s.direction::INTEGER AS direction, s.usd::DOUBLE AS usd,
                      s.price::DOUBLE AS price, s.label::DOUBLE AS label,
                      CASE WHEN m.winner = m.answer1 THEN 1.0
                           WHEN m.winner = m.answer2 THEN 0.0 END AS yes_won
               FROM chunk c
               JOIN read_parquet(?) s ON s.market_id = c.market_id AND s."window" = c.win
               JOIN markets m ON m.id = c.market_id
               WHERE s.market_id BETWEEN ? AND ?""", params=[scores_path, lo, hi]).to_arrow_table()
    finally:
        con.close()
    n = o.num_rows
    if n == 0:
        return {"k": k, "orders": 0, "seconds": time.time() - t0}
    col = {name: o.column(name).to_numpy(zero_copy_only=False) for name in o.column_names}
    t_k = tr["k"].astype(np.int64)
    starts = np.concatenate([[0], np.flatnonzero(np.diff(t_k)) + 1])
    last_ts = np.zeros(len(chunk), dtype=np.int64)
    last_ts[t_k[starts]] = np.maximum.reduceat(tr["ts"], starts)
    first_ts = np.zeros(len(chunk), dtype=np.int64)
    first_ts[t_k[starts]] = np.minimum.reduceat(tr["ts"], starts)
    ends = np.array([config.WINDOW_BOUNDS[w][1] for w in ids.column("win").to_pylist()])
    orders = {
        "k": col["k"], "ts": col["ts"], "block_number": col["block_number"],
        "log_index": col["log_index"], "direction": col["direction"].astype(np.int64),
        "usd": col["usd"], "price": col["price"], "end": ends[col["k"]],
        "taker": o.column("taker"), "market_id": o.column("market_id"),
        "window": o.column("window"), "label": col["label"],
    }
    trades = {"k": t_k, "ts": tr["ts"], "block_number": tr["block_number"],
              "price": tr["price"]}
    t = markout_table(orders, trades, last_ts[col["k"]], col["yes_won"].astype(np.float64),
                      first_ts[col["k"]])
    out = Path(work_dir) / f"markouts-{k:04d}.parquet"
    pq.write_table(t, f"{out}.tmp", compression="zstd")
    Path(f"{out}.tmp").replace(out)
    return {"k": k, "orders": n, "seconds": time.time() - t0}


def sort_markouts(work: Path, spill: Path, out: Path, memory: str = "3GB") -> int:
    """Concatenate the chunk files, sorted by wallet then time: a wallet's orders are then
    contiguous, so wallet-profile lookups only read a few row groups."""
    con = duckdb.connect()
    con.execute(f"SET memory_limit = '{memory}'")
    con.execute("SET threads = 3")
    con.execute(f"SET temp_directory = '{spill}'")
    con.execute("SET max_temp_directory_size = '20GB'")
    tmp = out.with_suffix(".parquet.tmp")
    con.execute(
        f"""COPY (SELECT * FROM read_parquet('{work}/markouts-*.parquet')
                  ORDER BY taker, ts, block_number, log_index)
            TO '{tmp}' (FORMAT parquet, COMPRESSION zstd, ROW_GROUP_SIZE 122880)""")
    con.close()
    tmp.replace(out)
    return pq.ParquetFile(out).metadata.num_rows


# ------------------------------------------------------------------------------------------
# Wallet aggregates
# ------------------------------------------------------------------------------------------

HORIZON_COLS = {"1": "mo_1h", "6": "mo_6h", "24": "mo_24h"}
ELIGIBLE_N, ELIGIBLE_M = 30, 20  # orders and markets (with an observed 6 h markout) to be tested


def _horizon_sql(tag: str, col: str) -> str:
    v = f"{col} IS NOT NULL"
    return f"""
      count({col}) AS n{tag},
      coalesce(sum(usd) FILTER (WHERE {v}), 0) AS w{tag},
      coalesce(sum(usd * {col}), 0) AS s{tag},
      coalesce(sum(usd * usd) FILTER (WHERE {v}), 0) AS q{tag},
      coalesce(sum(usd * {col} * {col}), 0) AS ss{tag},
      count(*) FILTER (WHERE {col} > 0) AS h{tag}"""


def wallet_bucket(args: tuple) -> dict:
    """Aggregate every order of the wallets whose address starts with hex digit `b`, per period.

    Two tables: wal-<b> (one row per wallet and period: sums for the USD-weighted mean, the
    cluster-robust variance, hit rate, concentration, pre-move share, resolution return) and
    cells-<b> (the per-market 6 h sums of wallets that qualify for the permutation test)."""
    b, om_path, work_dir, spill, memory, elig_n, elig_m = args
    t0 = time.time()
    con = duckdb.connect()
    con.execute(f"SET memory_limit = '{memory}'")
    con.execute("SET threads = 3")
    tdir = Path(spill) / f"b{b}"
    tdir.mkdir(parents=True, exist_ok=True)
    con.execute(f"SET temp_directory = '{tdir}'")
    con.execute("SET max_temp_directory_size = '8GB'")
    lo = "0x" + HEX[b]
    hi = "0x" + (HEX[b + 1] if b + 1 < len(HEX) else "g")
    con.execute(f"""
        CREATE TEMP TABLE o AS
        SELECT taker, market_id, "window" AS win, ts, block_number, log_index,
               usd::DOUBLE AS usd, mo_1h::DOUBLE AS mo_1h, mo_6h::DOUBLE AS mo_6h,
               mo_24h::DOUBLE AS mo_24h, res_ret::DOUBLE AS res_ret, res_ts, label, mkt_start
        FROM read_parquet('{om_path}') WHERE taker >= '{lo}' AND taker < '{hi}'""")
    n_rows = con.execute("SELECT count(*) FROM o").fetchone()[0]
    con.execute("""
        CREATE TEMP TABLE first_order AS
        SELECT taker, min(ts) AS first_order_ts,
               arg_min(usd, (ts, block_number, log_index)) AS first_order_usd
        FROM o GROUP BY taker""")
    # p1 may only use outcomes known before p1 ended: a market that finished trading inside the
    # one-day gap (or later) would feed its eventual result into the p1 ROI ranking.
    res_known = f"res_ret IS NOT NULL AND (per <> 'p1' OR res_ts < {P1_END})"
    con.execute(f"""
        CREATE TEMP TABLE cells AS
        WITH p AS (
          SELECT 'election_2024' AS per, * FROM o WHERE win = 'election_2024'
          UNION ALL SELECT 'recent_2026', * FROM o WHERE win = 'recent_2026'
          UNION ALL SELECT 'p1', * FROM o WHERE win = 'recent_2026' AND ts < {P1_END}
          UNION ALL SELECT 'p2', * FROM o WHERE win = 'recent_2026' AND ts >= {P2_START}
          UNION ALL SELECT 'p2_new', * FROM o
                    WHERE win = 'recent_2026' AND ts >= {P2_START} AND mkt_start >= {P2_START})
        SELECT per, taker, market_id, count(*) AS n, sum(usd) AS usd,
               min(ts) AS min_ts, max(ts) AS max_ts,
               {_horizon_sql("1", "mo_1h")}, {_horizon_sql("6", "mo_6h")},
               {_horizon_sql("24", "mo_24h")},
               count(*) FILTER (WHERE {res_known}) AS nr,
               coalesce(sum(usd) FILTER (WHERE {res_known}), 0) AS wr,
               coalesce(sum(usd * res_ret) FILTER (WHERE {res_known}), 0) AS sr,
               coalesce(sum(usd) FILTER (WHERE label IS NOT NULL), 0) AS lab_usd,
               coalesce(sum(usd) FILTER (WHERE label = 1), 0) AS pre_usd
        FROM p GROUP BY per, taker, market_id""")
    con.execute("""
        CREATE TEMP TABLE wal AS
        SELECT per, taker, sum(n) AS n_orders, count(*) AS n_markets, sum(usd) AS usd,
               sum(usd * usd) / (sum(usd) * sum(usd)) AS hhi, max(usd) / sum(usd) AS top_share,
               min(min_ts) AS first_ts, max(max_ts) AS last_ts,
               sum(n1) AS n1, sum(w1) AS w1, sum(s1) AS s1, sum(q1) AS q1, sum(ss1) AS ss1,
               sum(h1) AS h1, count(*) FILTER (WHERE n1 > 0) AS g1,
               sum(n6) AS n6, sum(w6) AS w6, sum(s6) AS s6, sum(q6) AS q6, sum(ss6) AS ss6,
               sum(h6) AS h6, count(*) FILTER (WHERE n6 > 0) AS g6,
               sum(n24) AS n24, sum(w24) AS w24, sum(s24) AS s24, sum(q24) AS q24,
               sum(ss24) AS ss24, sum(h24) AS h24, count(*) FILTER (WHERE n24 > 0) AS g24,
               sum(nr) AS nr, sum(wr) AS wr, sum(sr) AS sr,
               sum(lab_usd) AS lab_usd, sum(pre_usd) AS pre_usd
        FROM cells GROUP BY per, taker""")
    u = ", ".join(
        f"coalesce(sum(power(c.s{t} - (w.s{t} / nullif(w.w{t}, 0)) * c.w{t}, 2)), 0) AS u{t}"
        for t in HORIZON_COLS)
    out = Path(work_dir) / f"wal-{b:02d}.parquet"
    con.execute(f"""
        COPY (
          SELECT w.*, u.u1, u.u6, u.u24, f.first_order_ts, f.first_order_usd
          FROM wal w
          JOIN (SELECT c.per, c.taker, {u} FROM cells c JOIN wal w USING (per, taker)
                GROUP BY c.per, c.taker) u USING (per, taker)
          JOIN first_order f USING (taker)
        ) TO '{out}.tmp' (FORMAT parquet, COMPRESSION zstd)""")
    Path(f"{out}.tmp").replace(out)
    cout = Path(work_dir) / f"cells-{b:02d}.parquet"
    con.execute(f"""
        COPY (
          SELECT c.per, c.taker, c.s6, c.w6
          FROM cells c JOIN wal w USING (per, taker)
          WHERE w.n6 >= {elig_n} AND w.g6 >= {elig_m} AND c.n6 > 0
          ORDER BY c.per, c.taker
        ) TO '{cout}.tmp' (FORMAT parquet, COMPRESSION zstd)""")
    Path(f"{cout}.tmp").replace(cout)
    n_wal = pq.ParquetFile(out).metadata.num_rows
    con.close()
    return {"bucket": b, "orders": n_rows, "wallet_periods": n_wal,
            "seconds": time.time() - t0}


# ------------------------------------------------------------------------------------------
# Maker share and first appearance (one scan of the raw fills)
# ------------------------------------------------------------------------------------------

def fills_scan(wallets: pa.Table, pairs: list[dict], spill: Path, out: Path,
               memory: str = "3GB") -> dict:
    """Per wallet: first time seen in ANY role in ANY market, and USD filled as a maker in the
    analysed markets, split into the base periods p1 / gap / p2 / election.

    `wallets` has one column `w`. Done in one DuckDB query with semi-joins on the (small) wallet
    list, so the aggregation only holds the wallets we care about.
    """
    t0 = time.time()
    con = open_reader(memory=memory, spill=spill)
    con.execute("SET threads = 3")
    try:
        con.register("wl", wallets)
        con.register("pairs", pa.table({"market_id": [p["market_id"] for p in pairs],
                                         "win": [p["win"] for p in pairs]}))
        con.execute("""
            CREATE TEMP TABLE fs AS
            SELECT w, min(ts) AS first_seen FROM (
              SELECT maker AS w, min(timestamp)::BIGINT AS ts FROM trades_by_market
              WHERE maker IN (SELECT w FROM wl) GROUP BY maker
              UNION ALL
              SELECT taker, min(timestamp)::BIGINT FROM trades_by_market
              WHERE taker IN (SELECT w FROM wl) GROUP BY taker) GROUP BY w""")
        con.execute(f"""
            CREATE TEMP TABLE mk AS
            SELECT t.maker AS w,
                   CASE WHEN t."window" = 'election_2024' THEN 'election_2024'
                        WHEN t.timestamp < {P1_END} THEN 'p1'
                        WHEN t.timestamp < {P2_START} THEN 'gap' ELSE 'p2' END AS per,
                   sum(t.usd_amount) AS maker_usd
            FROM trades_by_market t
            JOIN pairs p ON p.market_id = t.market_id AND p.win = t."window"
            WHERE t.maker IN (SELECT w FROM wl)
            GROUP BY 1, 2""")
        con.execute(f"""
            COPY (SELECT fs.w, fs.first_seen, mk.per, mk.maker_usd
                  FROM fs LEFT JOIN mk ON mk.w = fs.w)
            TO '{out}.tmp' (FORMAT parquet, COMPRESSION zstd)""")
    finally:
        con.close()
    Path(f"{out}.tmp").replace(out)
    return {"seconds": time.time() - t0, "rows": pq.ParquetFile(out).metadata.num_rows}
