"""Endpoints for the trade anomaly model: the unusual-trades feed, per-market lists and the
orders that came before a move.

Scores are derived data (docs/decisions/0005-derived-outputs.md): data/derived/trade_scores.parquet,
one row per taker order. Like the moves, the file is read with DuckDB's `read_parquet` inside the
same queries and checked on every request, so every endpoint returns empty results before
`score-trades` has run. User input is only ever a bound parameter; the score column and order
come from a fixed whitelist.

The pre-move list comes from a second file when it exists: derived/premove_scores.parquet has the
same rows with the rebuilt model's probability (decision 0016), only for orders later than
everything that model was trained on.
"""

from __future__ import annotations

import json
from typing import Annotated, Literal

from fastapi import APIRouter, HTTPException, Query

from undercurrent import config
from undercurrent.api.db import rows
from undercurrent.api.routes import Db, _require_market
from undercurrent.api.schemas import (
    MarketUnusual,
    Move,
    PreMoveOrder,
    UnusualOrder,
    UnusualOrderRow,
    UnusualPage,
)
from undercurrent.trades.core import HORIZON_S, LOG_SHIFT, V2_FROM_TS

router = APIRouter()

SCORE_COL = {"a": "score_a", "b": "prob_b"}
ORDER_COLS = ("market_id, \"window\", ts, block_number, log_index, taker, direction::INTEGER "
              "AS direction, usd, price, n_fills, label::INTEGER AS label, split, score_a, "
              "prob_b, reasons")
Model = Literal["a", "b"]
PRE_MOVE_LIMIT = 10


def _scores_source() -> str | None:
    """`read_parquet('...')` for the derived scores file, or None when it does not exist yet."""
    path = config.trade_scores_path()
    if not path.exists():
        return None
    return "read_parquet('" + str(path).replace("'", "''") + "')"


def _premove_source() -> str | None:
    """The rebuilt model's file, or None when `score-premove` has not run."""
    path = config.premove_scores_path()
    if not path.exists():
        return None
    return "read_parquet('" + str(path).replace("'", "''") + "')"


def _order_key_sql(prefix: str = "") -> str:
    """Chain order as one integer: (block, log_index) is unique, and timestamps are not strictly
    monotone in the data."""
    return f"({prefix}block_number * {1 << LOG_SHIFT} + {prefix}log_index)"


@router.get("/unusual-trades", response_model=UnusualPage)
def unusual_trades(
    db: Db,
    model: Model = "a",
    window: Literal["election_2024", "recent_2026"] | None = None,
    q: str = "",
    min_usd: Annotated[float, Query(ge=0)] = 0,
    limit: Annotated[int, Query(ge=1, le=200)] = 50,
    offset: Annotated[int, Query(ge=0)] = 0,
) -> UnusualPage:
    """The feed: scored orders, most unusual (model a) or most pre-move-like (model b) first."""
    rebuilt = _premove_source() if model == "b" else None
    src = rebuilt or _scores_source()
    if src is None:
        return UnusualPage(total=0, limit=limit, offset=offset, model=model, items=[])
    if rebuilt:
        window = None  # every order of the file is in one window
    col = SCORE_COL[model]
    where, params = ["s.usd >= ?"], [min_usd]
    if window:
        where.append('s."window" = ?')
        params.append(window)
    frm = f"FROM {src} s"
    if q.strip():
        like = "%" + q.strip().replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_") + "%"
        frm += " JOIN markets m0 ON m0.id = s.market_id"
        where.append("(m0.question ILIKE ? ESCAPE '\\' OR m0.event_title ILIKE ? ESCAPE '\\')")
        params += [like, like]
    clause = " AND ".join(where)
    total = db.execute(f"SELECT count(*) {frm} WHERE {clause}", params).fetchone()[0]
    items = _feed_rows(db, frm, clause, params, col, limit, offset, rebuilt is not None)
    names = _market_names(db, {r["market_id"] for r in items})
    nameless = {"question": None, "event_title": None}
    out = [UnusualOrderRow(**r, **names.get(r["market_id"], nameless)) for r in items]
    return UnusualPage(total=total, limit=limit, offset=offset, model=model, items=out,
                       premove_model="rebuilt" if rebuilt else "first",
                       from_ts=V2_FROM_TS if rebuilt else None)


def _feed_rows(db, frm: str, clause: str, params: list, col: str, limit: int, offset: int,
               rebuilt: bool = False):
    cols = ("s.market_id, s.\"window\", s.ts, s.block_number, s.log_index, s.taker, "
            "s.direction::INTEGER AS direction, s.usd, s.price, s.n_fills, "
            "s.label::INTEGER AS label, s.split, s.score_a, s.prob_b, s.reasons")
    cols += ", s.prob_first" if rebuilt else ""
    return rows(
        db,
        f"SELECT {cols} {frm} WHERE {clause} "
        f"ORDER BY s.{col} DESC, s.usd DESC, s.market_id, s.block_number, s.log_index "
        f"LIMIT ? OFFSET ?",
        [*params, limit, offset],
    )


def _market_names(db, ids: set[str]) -> dict[str, dict]:
    if not ids:
        return {}
    marks = ", ".join("?" for _ in ids)
    found = rows(db, f"SELECT id, question, event_title FROM markets WHERE id IN ({marks})",
                 sorted(ids))
    return {r["id"]: {"question": r["question"], "event_title": r["event_title"]} for r in found}


@router.get("/markets/{market_id}/unusual-trades", response_model=MarketUnusual)
def market_unusual_trades(
    market_id: str,
    db: Db,
    model: Model = "a",
    min_usd: Annotated[float, Query(ge=0)] = 0,
    limit: Annotated[int, Query(ge=1, le=500)] = 100,
) -> MarketUnusual:
    """The top-scored orders of one market (for the chart markers and the market's table)."""
    _require_market(db, market_id)
    query = (f"WHERE market_id = ? AND usd >= ? ORDER BY {SCORE_COL[model]} DESC, usd DESC, "
             "block_number, log_index LIMIT ?")
    values, found = [market_id, min_usd, limit], []
    if model == "b" and (rebuilt := _premove_source()):
        found = rows(db, f"SELECT {ORDER_COLS}, prob_first FROM {rebuilt} {query}", values)
    if not found and (src := _scores_source()):  # a market that ended before the rebuilt file
        found = rows(db, f"SELECT {ORDER_COLS} FROM {src} {query}", values)
    return MarketUnusual(market_id=market_id, model=model,
                         orders=[UnusualOrder(**r) for r in found])


def pre_move_orders(db, mv: Move) -> list[PreMoveOrder]:
    """Same-direction orders in the 6 hours before the move's start trade, best prob_b first.
    "Before" is chain order: the order's (block, log index) is earlier than the start trade's."""
    # The rebuilt model, when its file covers the whole 6 hours before the move.
    rebuilt = _premove_source() if mv.start_ts - HORIZON_S >= V2_FROM_TS else None
    src = rebuilt or _scores_source()
    if src is None:
        return []
    start_key = mv.start_block * (1 << LOG_SHIFT) + mv.start_log_index
    found = rows(
        db,
        f"SELECT {ORDER_COLS}{', prob_first' if rebuilt else ''} FROM {src} "
        f"WHERE market_id = ? AND direction = ? "
        f"AND ts >= ? AND ts <= ? AND {_order_key_sql()} < ? "
        f"ORDER BY prob_b DESC, usd DESC, block_number, log_index LIMIT ?",
        [mv.market_id, 1 if mv.direction == "up" else -1, mv.start_ts - HORIZON_S, mv.start_ts,
         start_key, PRE_MOVE_LIMIT],
    )
    return [PreMoveOrder(**r, minutes_before=max(0.0, (mv.start_ts - r["ts"]) / 60.0))
            for r in found]


@router.get("/eval/trade-anomaly")
def trade_anomaly_eval() -> dict:
    """The evaluation written by `score-trades` (derived/eval/trade_anomaly_eval.json)."""
    path = config.trade_eval_path()
    if not path.exists():
        raise HTTPException(status_code=404,
                            detail="trade anomaly evaluation not found; run score-trades")
    return json.loads(path.read_text())


@router.get("/eval/premove")
def premove_eval() -> dict:
    """Both pre-move models on every order after 26 November (derived/eval/premove_eval.json)."""
    path = config.premove_eval_path()
    if not path.exists():
        raise HTTPException(status_code=404,
                            detail="pre-move evaluation not found; run score-premove")
    return json.loads(path.read_text())
