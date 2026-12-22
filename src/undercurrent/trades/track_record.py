"""A wallet's own past, as inputs for the pre-move model: how its earlier orders turned out.

What: for a sample of orders, how many earlier orders the wallet had whose result was already
known, how far the price went their way, how often, and what the wallet did in this market so far.

Why this method: the original wallet inputs say how old and how busy a wallet is, not whether it
was ever right. The trader scores (docs/methods/traders.md) show that a good record carries over to
later weeks, so it belongs in the order model as well. "Result known" is taken literally: an order
counts only once its own 6-hour check has passed (plus a minute, because block times wobble), so
nothing after the scored order can enter. A test changes later prices and checks that.

The averages are pulled towards the middle for wallets with few finished orders: without that, one
lucky order looks like a perfect record.
"""

from __future__ import annotations

import multiprocessing as mp
import os
import shutil
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path

import duckdb
import numpy as np
import pyarrow as pa
import pyarrow.parquet as pq

from undercurrent import config
from undercurrent.moves import core as moves_core
from undercurrent.moves.run import make_chunks, open_reader, universe
from undercurrent.trades.core import HORIZON_S, SQL_YES_DIR
from undercurrent.wallets.markouts import future_markouts

RECORD = ["rec_log_n", "rec_mean", "rec_hit", "rec_t"]
OWN = ["own_log_n_1h", "own_net_1h", "own_log_usd_1h", "own_position"]
TRACK = RECORD + OWN
PRIOR_ORDERS = 20.0  # a wallet's average starts as if it had this many ordinary orders
PRIOR_HIT = 0.45  # the usual share of orders the price moved towards within 6 hours
KNOWN_AFTER_S = HORIZON_S + 60


def _markout_job(args: tuple) -> str:
    """Orders of one chunk of markets with their 6-hour markout, as one parquet file."""
    k, pairs, work = args
    con = open_reader(memory="1GB", spill=Path(work) / f"spill{os.getpid()}")
    con.execute("SET threads = 3")
    try:
        con.register("c", pa.table({
            "k": pa.array(range(len(pairs)), pa.int32()),
            "market_id": [p["market_id"] for p in pairs], "win": [p["win"] for p in pairs]}))
        fills = f"""SELECT c.k, c.market_id, c.win, t.block_number AS block, t.taker,
                           t.timestamp AS ts, t.log_index, t.usd_amount, t.token_amount,
                           t.yes_price, {SQL_YES_DIR} AS ydir
                    FROM c JOIN trades_by_market t
                      ON t.market_id = c.market_id AND t."window" = c.win"""
        o = con.sql(f"""
            SELECT k, market_id, win, taker, block::BIGINT AS block, min(ts)::BIGINT AS ts,
                   min(log_index)::BIGINT AS first_log, any_value(ydir)::BIGINT AS direction,
                   sum(usd_amount)::DOUBLE AS usd,
                   coalesce(sum(yes_price * token_amount) / nullif(sum(token_amount), 0),
                            avg(yes_price))::DOUBLE AS price
            FROM ({fills}) GROUP BY k, market_id, win, taker, block, ydir""").to_arrow_table()
        t = con.execute(f"""SELECT k, ts::BIGINT AS ts, block::BIGINT AS block, yes_price AS price
                            FROM ({fills}) ORDER BY k, block, log_index""").fetchnumpy()
    finally:
        con.close()
    c = {n: o.column(n).to_numpy() for n in ("k", "ts", "block", "direction", "price")}
    ends = np.array([config.WINDOW_BOUNDS[p["win"]][1] for p in pairs])
    mo, _ = future_markouts(c["k"], c["ts"], c["block"], c["direction"], c["price"], ends[c["k"]],
                            t["k"], t["ts"], t["block"], t["price"], {"6h": HORIZON_S})
    m = mo["6h"]
    out = Path(work) / f"markouts-{k:04d}.parquet"
    pq.write_table(o.drop_columns(["k", "price"]).append_column(
        "mo_6h", pa.array(m.astype(np.float32), mask=np.isnan(m))), out, compression="zstd")
    return str(out)


def build_markouts(out: Path, work: Path, workers: int = 4) -> Path:
    """Every order of the analysed markets with its 6-hour markout (built when missing)."""
    if out.exists():
        return out
    work.mkdir(parents=True, exist_ok=True)
    con = open_reader()
    pairs = universe(con, moves_core.MoveParams())
    con.close()
    jobs = [(k, c, str(work)) for k, c in enumerate(make_chunks(pairs))]
    with ProcessPoolExecutor(workers, mp_context=mp.get_context("spawn")) as pool:
        files = list(pool.map(_markout_job, jobs))
    with pq.ParquetWriter(f"{out}.tmp", pq.read_schema(files[0]), compression="zstd") as w:
        for f in files:
            w.write_table(pq.read_table(f))
    Path(f"{out}.tmp").replace(out)
    shutil.rmtree(work)
    return out


def record_sql(orders: str, sample: str) -> str:
    """Past record of the orders in `sample` (block, first_log). `orders` has every order: taker,
    win, market_id, ts, block, first_log, direction, usd, mo_6h (NULL = result unknown)."""
    k, h = PRIOR_ORDERS, PRIOR_HIT
    return f"""
      WITH f AS (
        SELECT block, first_log, direction AS d,
               count(mo_6h) OVER r AS n, coalesce(sum(mo_6h) OVER r, 0) AS s,
               coalesce(sum((mo_6h > 0)::INT) OVER r, 0) AS hits,
               coalesce(sum(mo_6h * mo_6h) OVER r, 0) AS ss,
               count(*) OVER h AS n1, coalesce(sum(direction) OVER h, 0) AS net1,
               coalesce(sum(usd) OVER h, 0) AS usd1, coalesce(sum(direction * usd) OVER p, 0) AS pos
        FROM {orders}
        WINDOW r AS (PARTITION BY taker, win ORDER BY ts
                     RANGE BETWEEN UNBOUNDED PRECEDING AND {KNOWN_AFTER_S} PRECEDING),
               h AS (PARTITION BY taker, win, market_id ORDER BY ts
                     RANGE BETWEEN 3600 PRECEDING AND 1 PRECEDING),
               p AS (PARTITION BY taker, win, market_id ORDER BY ts
                     RANGE BETWEEN UNBOUNDED PRECEDING AND 1 PRECEDING))
      SELECT block, first_log, ln(1 + n)::FLOAT AS rec_log_n, (s / (n + {k}))::FLOAT AS rec_mean,
             ((hits + {k * h}) / (n + {k}))::FLOAT AS rec_hit, (s / sqrt(ss + 1))::FLOAT AS rec_t,
             ln(1 + n1)::FLOAT AS own_log_n_1h, (d * net1)::FLOAT AS own_net_1h,
             ln(1 + usd1)::FLOAT AS own_log_usd_1h,
             (d * sign(pos) * ln(1 + abs(pos)))::FLOAT AS own_position
      FROM f SEMI JOIN {sample} s USING (block, first_log)"""


def build(sample: Path, workers: int = 4, n_buckets: int = 12) -> Path:
    """Track-record inputs for every order of a feature sample; cached next to it."""
    out = sample.with_name(sample.name.replace("sample-", "record-"))
    if out.exists():
        return out
    work = out.with_suffix(".work")
    markouts = build_markouts(sample.with_name("order-results.parquet"), work / "m", workers)
    work.mkdir(exist_ok=True)
    con = duckdb.connect(config={"memory_limit": "3GB", "threads": 8, "temp_directory": str(work)})
    con.execute("SET enable_progress_bar = false")
    files = []
    for b in range(n_buckets):  # wallet by wallet, so the window sort stays small
        orders = f"(SELECT * FROM '{markouts}' WHERE hash(taker) % {n_buckets} = {b})"
        files.append(str(work / f"part-{b:02d}.parquet"))
        con.execute(f"COPY ({record_sql(orders, repr(str(sample)))}) TO '{files[-1]}' "
                    "(FORMAT parquet)")
    con.execute(f"COPY (SELECT * FROM read_parquet({files})) TO '{out}.tmp' (FORMAT parquet)")
    want, got = (con.execute(f"SELECT count(*) FROM read_parquet('{p}')").fetchone()[0]
                 for p in (sample, f"{out}.tmp"))
    con.close()
    if want != got:
        raise RuntimeError(f"track record has {got} rows for {want} orders")
    Path(f"{out}.tmp").replace(out)
    shutil.rmtree(work)
    return out
