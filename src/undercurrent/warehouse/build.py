"""Build the DuckDB warehouse (data/warehouse.duckdb) from the raw parquet files.

What: reads markets.parquet and the downloaded trade parts and creates the tables the API
and later ML tickets use: markets, market_stats, bars, window_stats, build_info,
trades_by_market (trades sorted by market), plus a `trades` VIEW.

Why this way: the trades are ~5 GB of parquet. A VIEW lets DuckDB read them in place (no
second copy, no load step); only small derived tables (stats, bars) are materialised so the
website is fast. The build is "rebuild from scratch": it writes a temporary file and renames
it over the old warehouse at the end, so a failed build never leaves a half-written database.
See docs/decisions/0002-duckdb-views.md and 0003-focus-markets.md.
"""

from __future__ import annotations

import shutil
import time
from pathlib import Path

import duckdb

from undercurrent import config

# --- Focus rule -------------------------------------------------------------------------
# Crypto "Up or Down" markets (5-minute, 15-minute, hourly, 4-hour and daily price ticks) are
# created in huge numbers and dominate trade counts, but each one is a coin flip on a short
# price move. They are noise for finding unusual traders, so they are excluded.
# Rule: the question contains "Up or Down" (e.g. "Bitcoin Up or Down - October 14, 10:30PM-10:45PM
# ET"). Checking the question catches every horizon; the URL slug pattern ("btc-updown-5m-...")
# is not used because hourly markets use a different slug and a few unrelated events share it.
# Measured effect: docs/decisions/0003-focus-markets.md. `m` is the raw markets table.
# `is_short_horizon` is the same rule for code that has no database (the live engine).
SHORT_HORIZON_MARK = "up or down"
SHORT_HORIZON_SQL = f"coalesce(m.question ILIKE '%{SHORT_HORIZON_MARK}%', false)"


def is_short_horizon(question: str | None) -> bool:
    return SHORT_HORIZON_MARK in (question or "").lower()


# --- Disk guards (enforced in code; the first full build once filled the disk) -----------
MIN_FREE_GB = 25  # refuse to start with less free disk than this
MAX_TEMP_GB = 15  # DuckDB aborts the build if spill files exceed this
N_BUCKETS = 16  # trades_by_market is sorted in this many independent pieces

BAR_SECONDS = 300  # base bar size: 5 minutes. 1-hour bars are derived from these at query time.


def _window_case(ts_expr: str) -> str:
    """SQL CASE turning a unix-second expression into a window name."""
    whens = " ".join(
        f"WHEN {ts_expr} >= {lo} AND {ts_expr} < {hi} THEN '{name}'"
        for name, (lo, hi) in config.WINDOW_BOUNDS.items()
    )
    return f"CASE {whens} END"


def _create_trades_view(con: duckdb.DuckDBPyConnection, trades_glob: str) -> None:
    """The `trades` view: raw columns + yes_price + window, read straight from parquet.

    yes_price puts every trade on the same scale: a trade on the NO token at price p is
    the same bet as YES at 1 - p. (Prices are per-token, so NO trades must be flipped
    before they can be compared or charted.)
    """
    con.execute(f"""
        CREATE VIEW trades AS
        SELECT *,
               CASE WHEN nonusdc_side = 'token1' THEN price ELSE 1 - price END AS yes_price,
               {_window_case("timestamp")} AS "window"
        FROM read_parquet('{trades_glob}')
    """)


def check_free_disk(path: Path) -> None:
    """Refuse to start a build when the disk is nearly full."""
    free_gb = shutil.disk_usage(path).free / 1e9
    if free_gb < MIN_FREE_GB:
        raise RuntimeError(
            f"only {free_gb:.0f} GB free on {path}; the build needs at least {MIN_FREE_GB} GB "
            "(warehouse file plus temporary sort space). Free some disk and retry."
        )


def build_warehouse() -> dict:
    """Rebuild the warehouse from scratch and return summary numbers."""
    markets_file = config.markets_path()
    if not markets_file.exists():
        raise FileNotFoundError(f"{markets_file} not found; run scripts/download_data.py first")
    if not list(markets_file.parent.joinpath("trades").glob("part-*.parquet")):
        raise FileNotFoundError("no trade parts found; run scripts/download_data.py first")
    config.data_dir().mkdir(parents=True, exist_ok=True)
    check_free_disk(config.data_dir())

    target = config.warehouse_path()
    tmp = target.with_suffix(".duckdb.building")
    spill = config.data_dir() / "duckdb_tmp"
    shutil.rmtree(spill, ignore_errors=True)
    for leftover in (tmp, Path(str(tmp) + ".wal")):
        leftover.unlink(missing_ok=True)
    spill.mkdir(parents=True)

    con = duckdb.connect(str(tmp))
    try:
        summary = _build(con, spill)
        con.close()
        for stale in (target, Path(str(target) + ".wal")):
            stale.unlink(missing_ok=True)
        tmp.rename(target)
        summary["warehouse"] = str(target)
        return summary
    finally:
        # Runs on success, errors and Ctrl-C: never leave a half-built file or spill behind.
        try:
            con.close()
        except Exception:  # noqa: BLE001 - already closed
            pass
        for leftover in (tmp, Path(str(tmp) + ".wal")):
            leftover.unlink(missing_ok=True)
        shutil.rmtree(spill, ignore_errors=True)


# Columns kept in trades_by_market: what the API and the planned models read. Left out on
# purpose: transaction_hash (66 random characters per row, ~10 GB at full size; the API looks
# up the hashes of the 100 rows it shows from the parquet view), asset_id, condition_id,
# event_id, contract, maker_direction (all derivable from market_id / the view).
LEAN_COLUMNS = (
    "market_id, timestamp, block_number, log_index, maker, taker, taker_direction, "
    'nonusdc_side, price, yes_price, usd_amount, token_amount, "window"'
)


def _build(con: duckdb.DuckDBPyConnection, spill: Path) -> dict:
    t0 = time.time()
    trades_glob = config.trades_glob()
    markets_file = config.markets_path()
    # Modest memory (the laptop is shared); big sorts and GROUP BYs spill to disk, but the
    # spill is capped so a runaway build fails with an error instead of filling the disk.
    con.execute("SET memory_limit = '4GB'")
    con.execute(f"SET temp_directory = '{spill}'")
    con.execute(f"SET max_temp_directory_size = '{MAX_TEMP_GB}GB'")

    _create_trades_view(con, trades_glob)

    # trades_by_market: trades sorted by (market, time, chain order), so a per-market read
    # touches a few row groups instead of scanning every parquet file. One global sort of all
    # rows spills tens of GB, so it is done in buckets: each bucket holds the markets whose
    # hash(market_id) % N equals k, is sorted on its own (small), and keeps every market's
    # rows contiguous. Buckets are appended one after another.
    con.execute(f"CREATE TABLE trades_by_market AS SELECT {LEAN_COLUMNS} FROM trades LIMIT 0")
    for k in range(N_BUCKETS):
        tb = time.time()
        con.execute(f"""
            INSERT INTO trades_by_market
            SELECT {LEAN_COLUMNS} FROM trades
            WHERE "window" IS NOT NULL AND hash(market_id) % {N_BUCKETS} = {k}
            ORDER BY market_id, timestamp, block_number, log_index
        """)
        print(f"  trades_by_market bucket {k + 1}/{N_BUCKETS} done in {time.time() - tb:.0f} s",
              flush=True)
    # The remaining steps do not depend on row order.
    con.execute("SET preserve_insertion_order = false")

    # Pass 1 over trades: one row per (market, window) with everything cheap to aggregate.
    # "Last price" must be the chronologically last trade, so ties inside one second are
    # broken by block number and log index (the chain order).
    con.execute("""
        CREATE TEMP TABLE market_window AS
        SELECT market_id, "window",
               count(*) AS n_trades,
               sum(usd_amount) AS usd_volume,
               min(timestamp) AS first_ts,
               max(timestamp) AS last_ts,
               arg_max(yes_price, (timestamp, block_number, log_index)) AS last_yes_price
        FROM trades_by_market
        GROUP BY market_id, "window"
    """)

    # Pass 2: distinct wallets (maker or taker) per market. Exact, not approximate, so the
    # numbers can be explained and reproduced; DuckDB spills to disk if it runs out of RAM.
    con.execute("""
        CREATE TEMP TABLE wallets AS
        SELECT market_id, count(DISTINCT wallet) AS n_unique_wallets
        FROM (
            SELECT market_id, maker AS wallet FROM trades_by_market WHERE "window" IS NOT NULL
            UNION ALL
            SELECT market_id, taker AS wallet FROM trades_by_market WHERE "window" IS NOT NULL
        )
        GROUP BY market_id
    """)

    # markets: only markets that actually traded in our windows (the full table has 6.4M rows).
    # winner comes from the final outcome prices, e.g. ['1', '0'] means answer1 won (the real
    # data uses Python-style quotes, so numbers are pulled out with a regex, not a JSON parser).
    # Only clearly resolved markets get a winner; 50/50 or unresolved stay NULL.
    con.execute(f"""
        CREATE TABLE markets AS
        SELECT m.id, m.question, m.slug, m.condition_id, m.token1, m.token2, m.answer1, m.answer2,
               m.closed, m.active, m.archived, m.outcome_prices, m.volume AS reported_volume,
               m.event_id, m.event_slug, m.event_title, m.created_at, m.end_date, m.updated_at,
               m.neg_risk,
               CASE
                   WHEN m.closed = 1 AND p1 >= 0.95 THEN m.answer1
                   WHEN m.closed = 1 AND p2 >= 0.95 THEN m.answer2
               END AS winner,
               NOT {SHORT_HORIZON_SQL} AS is_focus
        FROM (
            SELECT *,
                   TRY_CAST(prices[1] AS DOUBLE) AS p1,
                   TRY_CAST(prices[2] AS DOUBLE) AS p2
            FROM (
                SELECT *,
                       regexp_extract_all(outcome_prices, '-?[0-9.]+(?:[eE][-+]?[0-9]+)?') AS prices
                FROM read_parquet('{markets_file}')
            )
        ) m
        WHERE m.id IN (SELECT market_id FROM market_window)
    """)

    # market_stats: one row per market. A long-lived market can trade in both windows; its
    # `window` is the one with most trades and its last price is from its latest trade.
    con.execute("""
        CREATE TABLE market_stats AS
        SELECT mw.market_id,
               sum(mw.n_trades)::BIGINT AS n_trades,
               sum(mw.usd_volume) AS usd_volume,
               min(mw.first_ts) AS first_ts,
               max(mw.last_ts) AS last_ts,
               arg_max(mw."window", mw.n_trades) AS "window",
               max(w.n_unique_wallets)::BIGINT AS n_unique_wallets,
               arg_max(mw.last_yes_price, mw.last_ts) AS last_yes_price
        FROM market_window mw
        JOIN wallets w USING (market_id)
        GROUP BY mw.market_id
    """)

    # window_stats: the per-window breakdown shown on the overview page.
    con.execute("""
        CREATE TABLE window_stats AS
        SELECT mw."window", sum(mw.n_trades)::BIGINT AS n_trades, sum(mw.usd_volume) AS usd_volume,
               count(*) AS n_markets,
               sum(mw.n_trades) FILTER (WHERE m.is_focus)::BIGINT AS focus_trades,
               coalesce(sum(mw.usd_volume) FILTER (WHERE m.is_focus), 0) AS focus_usd_volume,
               count(*) FILTER (WHERE m.is_focus) AS focus_markets,
               min(mw.first_ts) AS first_ts, max(mw.last_ts) AS last_ts
        FROM market_window mw JOIN markets m ON m.id = mw.market_id
        GROUP BY mw."window"
    """)

    # bars: 5-minute OHLC of yes_price for focus markets only. Sorted by market so a
    # single-market lookup reads a tiny slice of the file. token_volume is kept so
    # 1-hour bars can compute an exact VWAP from 5-minute bars without touching trades.
    con.execute(f"""
        CREATE TABLE bars AS
        SELECT t.market_id,
               (t.timestamp // {BAR_SECONDS}) * {BAR_SECONDS} AS bucket_ts,
               arg_min(t.yes_price, (t.timestamp, t.block_number, t.log_index)) AS open,
               max(t.yes_price) AS high,
               min(t.yes_price) AS low,
               arg_max(t.yes_price, (t.timestamp, t.block_number, t.log_index)) AS close,
               sum(t.yes_price * t.token_amount) / nullif(sum(t.token_amount), 0) AS vwap,
               sum(t.token_amount) AS token_volume,
               sum(t.usd_amount) AS usd_volume,
               count(*)::BIGINT AS n_trades
        FROM trades_by_market t
        JOIN markets m ON m.id = t.market_id AND m.is_focus
        WHERE t."window" IS NOT NULL
        GROUP BY t.market_id, bucket_ts
        ORDER BY t.market_id, bucket_ts
    """)

    # Totals that need a whole-table distinct count (cheap after the above: ~1 more scan).
    n_wallets = con.execute("""
        SELECT count(DISTINCT wallet) FROM (
            SELECT maker AS wallet FROM trades_by_market WHERE "window" IS NOT NULL
            UNION ALL
            SELECT taker FROM trades_by_market WHERE "window" IS NOT NULL)
    """).fetchone()[0]
    n_parts = len(list(Path(trades_glob).parent.glob("part-*.parquet")))
    con.execute(
        "CREATE TABLE build_info AS SELECT now() AS built_at, ? AS n_wallets, ? AS n_parts",
        [n_wallets, n_parts],
    )

    # market_summary: markets + their stats in one place, which most API queries read.
    con.execute("""
        CREATE VIEW market_summary AS
        SELECT m.*, s.n_trades, s.usd_volume, s.first_ts, s.last_ts, s."window",
               s.n_unique_wallets, s.last_yes_price
        FROM markets m JOIN market_stats s ON s.market_id = m.id
    """)

    summary = _summarise(con)
    summary["build_seconds"] = round(time.time() - t0, 1)
    return summary


def _summarise(con: duckdb.DuckDBPyConnection) -> dict:
    n_trades, volume, first_ts, last_ts = con.execute(
        "SELECT sum(n_trades), sum(usd_volume), min(first_ts), max(last_ts) FROM market_stats"
    ).fetchone()
    n_markets, n_focus = con.execute(
        "SELECT count(*), count(*) FILTER (WHERE is_focus) FROM markets"
    ).fetchone()
    n_bars = con.execute("SELECT count(*) FROM bars").fetchone()[0]
    return {
        "trades": n_trades, "usd_volume": volume, "markets": n_markets, "focus_markets": n_focus,
        "bars_5m": n_bars, "first_ts": first_ts, "last_ts": last_ts,
    }


def format_summary(s: dict) -> str:
    from datetime import UTC, datetime

    def day(ts: int) -> str:
        return datetime.fromtimestamp(ts, UTC).strftime("%Y-%m-%d %H:%M UTC")

    return (
        f"Warehouse built: {s['warehouse']}\n"
        f"  trades        {s['trades']:,}\n"
        f"  usd volume    ${s['usd_volume']:,.0f}\n"
        f"  markets       {s['markets']:,} ({s['focus_markets']:,} focus)\n"
        f"  5m bars       {s['bars_5m']:,}\n"
        f"  time span     {day(s['first_ts'])} -> {day(s['last_ts'])}\n"
        f"  build time    {s['build_seconds']} s"
    )
