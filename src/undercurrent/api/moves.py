"""Endpoints for the price-move detector (HUB-44): the feed, per-market lists and one move.

Moves are derived data (docs/decisions/0005-derived-outputs.md): they live in
data/derived/moves.parquet, not in the warehouse. The warehouse connection is read-only, so the
parquet file is read with DuckDB's `read_parquet` inside the same queries (joined to `markets`
for the question text). The file is checked on every request, so the API keeps working,
with empty results, before `detect-moves` has ever run, and picks the file up once it exists.
User input is only ever a bound parameter; the sort order comes from a fixed whitelist.
"""

from __future__ import annotations

import json
from typing import Annotated, Literal

from fastapi import APIRouter, HTTPException, Query

from undercurrent import config
from undercurrent.api.db import rows
from undercurrent.api.routes import DETAIL_COLS, Db, _require_market, attach_hashes
from undercurrent.api.schemas import (
    MarketDetail,
    MarketMoves,
    Move,
    MoveDetail,
    MovePage,
    MoveRow,
)
from undercurrent.api.trades import pre_move_orders

router = APIRouter()

SORTS = {
    "size": "abs(mv.delta_pp) DESC",
    "recent": "mv.start_ts DESC",
    "z": "mv.z DESC",
}
MOVE_COLS = ", ".join(f"mv.{c}" for c in Move.model_fields)
CONTEXT_S = 2 * 3600  # chart context before the start and after the end of a move


def _moves_source() -> str | None:
    """`read_parquet('...')` for the derived moves file, or None when it does not exist yet."""
    path = config.moves_path()
    if not path.exists():
        return None
    return "read_parquet('" + str(path).replace("'", "''") + "')"


@router.get("/moves", response_model=MovePage)
def list_moves(
    db: Db,
    window: Literal["election_2024", "recent_2026"] | None = None,
    kind: Literal["information", "reverted", "resolution"] | None = None,
    direction: Literal["up", "down"] | None = None,
    min_pp: Annotated[float, Query(ge=0)] = 0,
    q: str = "",
    sort: Literal["size", "recent", "z"] = "size",
    limit: Annotated[int, Query(ge=1, le=200)] = 50,
    offset: Annotated[int, Query(ge=0)] = 0,
) -> MovePage:
    src = _moves_source()
    if src is None:
        return MovePage(total=0, limit=limit, offset=offset, items=[])
    where, params = ["abs(mv.delta_pp) >= ?"], [min_pp]
    for col, val in (('mv."window"', window), ("mv.kind", kind), ("mv.direction", direction)):
        if val:
            where.append(f"{col} = ?")
            params.append(val)
    if q.strip():
        like = "%" + q.strip().replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_") + "%"
        where.append("(m.question ILIKE ? ESCAPE '\\' OR m.event_title ILIKE ? ESCAPE '\\')")
        params += [like, like]
    clause = " AND ".join(where)
    frm = f"FROM {src} mv JOIN markets m ON m.id = mv.market_id WHERE {clause}"
    total = db.execute(f"SELECT count(*) {frm}", params).fetchone()[0]
    items = rows(
        db,
        f"SELECT {MOVE_COLS}, m.question, m.event_title {frm} "
        f"ORDER BY {SORTS[sort]}, mv.move_id LIMIT ? OFFSET ?",
        [*params, limit, offset],
    )
    return MovePage(total=total, limit=limit, offset=offset, items=[MoveRow(**r) for r in items])


@router.get("/markets/{market_id}/moves", response_model=MarketMoves)
def market_moves(market_id: str, db: Db) -> MarketMoves:
    _require_market(db, market_id)
    src = _moves_source()
    found = [] if src is None else rows(
        db,
        f"SELECT {MOVE_COLS} FROM {src} mv WHERE mv.market_id = ? ORDER BY mv.start_ts",
        [market_id],
    )
    return MarketMoves(market_id=market_id, moves=[Move(**r) for r in found])


@router.get("/moves/{move_id}", response_model=MoveDetail)
def get_move(move_id: str, db: Db) -> MoveDetail:
    src = _moves_source()
    found = [] if src is None else rows(
        db, f"SELECT {MOVE_COLS} FROM {src} mv WHERE mv.move_id = ?", [move_id]
    )
    if not found:
        raise HTTPException(status_code=404, detail=f"move {move_id} not found")
    mv = Move(**found[0])
    market = rows(db, f"SELECT {DETAIL_COLS} FROM market_summary WHERE id = ?", [mv.market_id])
    if not market:
        raise HTTPException(status_code=404, detail=f"market {mv.market_id} not found")

    # Trades of the move: from the start trade (exact tuple order) to the end time.
    start = (mv.start_ts, mv.start_block, mv.start_log_index)
    in_move = ("market_id = ? AND (timestamp, block_number, log_index) >= (?, ?, ?) "
               "AND timestamp <= ?")
    p = [mv.market_id, *start, mv.end_ts]
    total_usd = db.execute(
        f"SELECT coalesce(sum(usd_amount), 0) FROM trades_by_market WHERE {in_move}", p
    ).fetchone()[0]

    # Both sides of a trade are wallets: the taker, and the maker on the opposite side. The
    # taker's YES-equivalent direction is + when buying YES or selling NO; the maker gets -.
    wallets = rows(
        db,
        f"""WITH t AS (
              SELECT maker, taker, usd_amount, token_amount,
                     CASE WHEN (taker_direction = 'BUY') = (nonusdc_side = 'token1')
                          THEN token_amount ELSE -token_amount END AS taker_yes
              FROM trades_by_market WHERE {in_move}),
            sides AS (
              SELECT taker AS wallet, usd_amount, taker_yes AS yes FROM t
              UNION ALL
              SELECT maker, usd_amount, -taker_yes FROM t WHERE maker <> taker)
            SELECT wallet, sum(usd_amount) AS usd_volume, count(*) AS n_trades,
                   sum(yes) AS net_yes_tokens
            FROM sides GROUP BY wallet
            ORDER BY usd_volume DESC, wallet LIMIT 10""",
        p,
    )
    for w in wallets:
        w["share"] = w["usd_volume"] / total_usd if total_usd else 0.0

    trades = rows(
        db,
        """SELECT timestamp, block_number, log_index, maker, taker, taker_direction,
                  CASE WHEN nonusdc_side = 'token1' THEN 'YES' ELSE 'NO' END AS side,
                  price, yes_price, usd_amount
           FROM trades_by_market
           WHERE market_id = ? AND (timestamp, block_number, log_index) >= (?, ?, ?)
           ORDER BY timestamp, block_number, log_index LIMIT 25""",
        [mv.market_id, *start],
    )
    attach_hashes(db, mv.market_id, trades)

    series = rows(
        db,
        """SELECT (timestamp // 60) * 60 AS t,
                  sum(yes_price * token_amount) / nullif(sum(token_amount), 0) AS p_w,
                  avg(yes_price) AS p_plain, sum(usd_amount) AS usd_volume,
                  count(*)::BIGINT AS n_trades
           FROM trades_by_market
           WHERE market_id = ? AND timestamp BETWEEN ? AND ?
           GROUP BY t ORDER BY t""",
        [mv.market_id, mv.start_ts - CONTEXT_S, mv.end_ts + CONTEXT_S],
    )
    for r in series:
        r["p"] = r.pop("p_w") if r["p_w"] is not None else r["p_plain"]
        r.pop("p_plain", None)
    return MoveDetail(
        move=mv, market=MarketDetail(**market[0]), total_usd=total_usd,
        top_wallets=wallets, first_trades=trades, series=series,
        pre_move_orders=pre_move_orders(db, mv),
    )


@router.get("/eval/moves")
def moves_eval() -> dict:
    """The evaluation written by `undercurrent detect-moves` (derived/eval/moves_eval.json)."""
    path = config.moves_eval_path()
    if not path.exists():
        raise HTTPException(status_code=404, detail="moves evaluation not found; run detect-moves")
    return json.loads(path.read_text())
