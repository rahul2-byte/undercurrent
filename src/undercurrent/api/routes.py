"""API endpoints. Each one is a short SQL query over the warehouse plus a response model.

Why plain SQL strings (no ORM): the warehouse is analytical, read-only and small in schema.
SQL is the clearest way to show how each number is computed, and DuckDB runs it as-is.
User input only ever goes in as bound parameters (`?`); sort order comes from a fixed
whitelist, so nothing user-typed is pasted into SQL text.
"""

from __future__ import annotations

import base64
from typing import Annotated, Literal

import duckdb
from fastapi import APIRouter, Depends, HTTPException, Query

from undercurrent.api.db import get_db, rows
from undercurrent.api.schemas import (
    BarsResponse,
    MarketDetail,
    MarketPage,
    MarketSummary,
    Overview,
    TradesResponse,
    WindowStat,
)

router = APIRouter()
Db = Annotated[duckdb.DuckDBPyConnection, Depends(get_db)]

SUMMARY_COLS = """id, question, event_title, event_slug, closed = 1 AS closed, winner, is_focus,
    "window", n_trades, usd_volume, n_unique_wallets, last_yes_price, first_ts, last_ts"""
DETAIL_COLS = f"""{SUMMARY_COLS}, slug, condition_id, answer1, answer2, neg_risk = 1 AS neg_risk,
    created_at::VARCHAR AS created_at, end_date::VARCHAR AS end_date"""

SORTS = {
    "volume": "usd_volume DESC",
    "trades": "n_trades DESC",
    "recent": "last_ts DESC",
}


@router.get("/health")
def health(db: Db) -> dict:
    n = db.execute("SELECT count(*) FROM markets").fetchone()[0]
    return {"status": "ok", "markets": n}


@router.get("/overview", response_model=Overview)
def overview(db: Db) -> Overview:
    totals = rows(
        db,
        """SELECT sum(n_trades)::BIGINT AS n_trades, sum(usd_volume) AS usd_volume,
                  count(*) AS n_markets, min(first_ts) AS first_ts, max(last_ts) AS last_ts
           FROM market_stats""",
    )[0]
    n_focus = db.execute("SELECT count(*) FROM markets WHERE is_focus").fetchone()[0]
    n_wallets = db.execute("SELECT n_wallets FROM build_info").fetchone()[0]
    windows = rows(db, 'SELECT * FROM window_stats ORDER BY first_ts')
    top = rows(
        db,
        f"SELECT {SUMMARY_COLS} FROM market_summary WHERE is_focus "
        "ORDER BY usd_volume DESC LIMIT 10",
    )
    return Overview(
        **totals,
        n_focus_markets=n_focus,
        n_wallets=n_wallets,
        windows=[WindowStat(**w) for w in windows],
        top_markets=[MarketSummary(**m) for m in top],
    )


@router.get("/markets", response_model=MarketPage)
def list_markets(
    db: Db,
    q: str = "",
    window: Literal["election_2024", "recent_2026"] | None = None,
    focus: bool = True,
    sort: Literal["volume", "trades", "recent"] = "volume",
    limit: Annotated[int, Query(ge=1, le=200)] = 50,
    offset: Annotated[int, Query(ge=0)] = 0,
) -> MarketPage:
    where, params = ["true"], []
    if focus:
        where.append("is_focus")
    if window:
        where.append('"window" = ?')
        params.append(window)
    if q.strip():
        # ILIKE = case-insensitive LIKE; escape so a typed % or _ is matched literally.
        like = "%" + q.strip().replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_") + "%"
        where.append("(question ILIKE ? ESCAPE '\\' OR event_title ILIKE ? ESCAPE '\\')")
        params += [like, like]
    clause = " AND ".join(where)
    total = db.execute(f"SELECT count(*) FROM market_summary WHERE {clause}", params).fetchone()[0]
    # id as a tie-breaker keeps pages stable when many markets share the same value.
    items = rows(
        db,
        f"SELECT {SUMMARY_COLS} FROM market_summary WHERE {clause} "
        f"ORDER BY {SORTS[sort]}, id LIMIT ? OFFSET ?",
        [*params, limit, offset],
    )
    return MarketPage(total=total, limit=limit, offset=offset, items=items)


def _require_market(db: duckdb.DuckDBPyConnection, market_id: str) -> None:
    if db.execute("SELECT 1 FROM markets WHERE id = ?", [market_id]).fetchone() is None:
        raise HTTPException(status_code=404, detail=f"market {market_id} not found")


@router.get("/markets/{market_id}", response_model=MarketDetail)
def get_market(market_id: str, db: Db) -> MarketDetail:
    found = rows(db, f"SELECT {DETAIL_COLS} FROM market_summary WHERE id = ?", [market_id])
    if not found:
        raise HTTPException(status_code=404, detail=f"market {market_id} not found")
    return MarketDetail(**found[0])


@router.get("/markets/{market_id}/bars", response_model=BarsResponse)
def get_bars(market_id: str, db: Db, interval: Literal["5m", "1h"] = "5m") -> BarsResponse:
    _require_market(db, market_id)
    if interval == "5m":
        sql = """SELECT bucket_ts AS t, open, high, low, close, vwap, usd_volume, n_trades
                 FROM bars WHERE market_id = ? ORDER BY bucket_ts"""
    else:
        # 1-hour bars are computed on request from the stored 5-minute bars (a market has at
        # most ~17k of them). Open/close come from the first/last 5-minute bar of the hour;
        # VWAP is re-weighted by token volume so it equals a VWAP over the raw trades.
        sql = """SELECT (bucket_ts // 3600) * 3600 AS t,
                        arg_min(open, bucket_ts) AS open, max(high) AS high, min(low) AS low,
                        arg_max(close, bucket_ts) AS close,
                        sum(vwap * token_volume) / nullif(sum(token_volume), 0) AS vwap,
                        sum(usd_volume) AS usd_volume, sum(n_trades)::BIGINT AS n_trades
                 FROM bars WHERE market_id = ? GROUP BY t ORDER BY t"""
    return BarsResponse(market_id=market_id, interval=interval, bars=rows(db, sql, [market_id]))


def _encode_cursor(t: dict) -> str:
    raw = f"{t['timestamp']}.{t['block_number']}.{t['log_index']}"
    return base64.urlsafe_b64encode(raw.encode()).decode()


def _decode_cursor(cursor: str) -> tuple[int, int, int]:
    try:
        ts, block, log = (int(x) for x in base64.urlsafe_b64decode(cursor.encode()).split(b"."))
    except ValueError as exc:
        raise HTTPException(status_code=422, detail="invalid cursor") from exc
    return ts, block, log


def attach_hashes(db: duckdb.DuckDBPyConnection, market_id: str, trades: list[dict]) -> None:
    """Add `transaction_hash` to trade rows (in place).

    The sorted table does not store transaction hashes (see LEAN_COLUMNS in build.py), so they
    are fetched from the parquet view for just these rows: the timestamp range is narrow, so
    parquet min/max statistics let DuckDB skip nearly all files."""
    if not trades:
        return
    times = [t["timestamp"] for t in trades]
    hashes = {
        (r["timestamp"], r["block_number"], r["log_index"]): r["transaction_hash"]
        for r in rows(
            db,
            """SELECT timestamp, block_number, log_index, transaction_hash FROM trades
               WHERE market_id = ? AND timestamp BETWEEN ? AND ?""",
            [market_id, min(times), max(times)],
        )
    }
    for t in trades:
        t["transaction_hash"] = hashes[(t["timestamp"], t["block_number"], t["log_index"])]


@router.get("/markets/{market_id}/trades", response_model=TradesResponse)
def get_trades(
    market_id: str,
    db: Db,
    limit: Annotated[int, Query(ge=1, le=500)] = 100,
    cursor: str | None = None,
) -> TradesResponse:
    _require_market(db, market_id)
    # Newest first. The cursor is the full sort key (timestamp, block, log index) of the last
    # row of the previous page, and the next page is everything strictly older as a tuple, so
    # trades that share a second are neither skipped nor repeated.
    params: list = [market_id]
    cond = ""
    if cursor is not None:
        cond = "AND (timestamp, block_number, log_index) < (?, ?, ?)"
        params += _decode_cursor(cursor)
    trades = rows(
        db,
        f"""SELECT timestamp, block_number, log_index, maker, taker,
                   taker_direction,
                   CASE WHEN nonusdc_side = 'token1' THEN 'YES' ELSE 'NO' END AS side,
                   price, yes_price, usd_amount
            FROM trades_by_market WHERE market_id = ? {cond}
            ORDER BY timestamp DESC, block_number DESC, log_index DESC LIMIT ?""",
        [*params, limit],
    )
    attach_hashes(db, market_id, trades)
    next_cursor = _encode_cursor(trades[-1]) if len(trades) == limit else None
    return TradesResponse(market_id=market_id, trades=trades, next_cursor=next_cursor)
