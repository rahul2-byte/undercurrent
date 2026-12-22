"""One endpoint for the move explainer: a move's evidence timeline and its explanation.

Data: derived/explain/packs.parquet, one JSON evidence pack per move, written by `undercurrent
explain`. Like the other derived files it is optional: before that command has run, a move's
explanation is a 404.
"""

from __future__ import annotations

import json
from typing import Any

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel

from undercurrent import config
from undercurrent.api.db import rows
from undercurrent.api.routes import Db

router = APIRouter()


class TimelineEvent(BaseModel):
    ts: int
    kind: str  # order | move_start | news | move_end | persist
    id: str
    label: str
    unusual: bool = False
    uncertainty_s: int = 0  # 0 for trades; 900 for GDELT seen times
    block: int | None = None
    log_index: int | None = None
    url: str | None = None
    domain: str | None = None
    match: str | None = None
    background: bool = False  # news seen more than 3 h before the start: context, not a trigger


class Headline(BaseModel):
    claim: bool  # true only when trading clearly came before the first news seen
    text: str


class NewsItem(BaseModel):
    id: str
    url: str
    title: str
    domain: str
    seen_ts: int
    lead_s: int  # seen minus move start; positive = after the first trade
    score: float
    match: str  # strong | weak | loose (names the subject, does not count as relevant)
    matched: list[str] = []


class NewsBlock(BaseModel):
    coverage: str  # gdelt | out_of_range | not_searched | no_query | too_general | error
    query: str | None = None
    source: str | None = None  # gkg_raw (title-only match) | doc_api
    files_present: int | None = None  # gkg_raw: 15-minute files of the window that were read
    files_expected: int | None = None
    n_articles: int | None = None
    truncated: bool = False
    n_relevant_in_frame: int = 0
    items: list[NewsItem] = []
    first_relevant: NewsItem | None = None


class TimelineClaim(BaseModel):
    ts: int
    claim: str
    evidence_ids: list[str]


class Explanation(BaseModel):
    """The rule-based explanation, with the rule it came from and its facts."""

    driver: str
    confidence: str
    summary: str
    timeline: list[TimelineClaim]
    caveats: list[str]
    rule: str | None = None
    strength: str | None = None
    facts: dict[str, Any] | None = None
    grounding: dict[str, Any] | None = None


class MoveExplanation(BaseModel):
    move_id: str
    move: dict[str, Any]
    start_trade: dict[str, Any]
    headline: Headline
    timeline: list[TimelineEvent]
    news: NewsBlock
    rule_explanation: Explanation
    wallets: list[dict[str, Any]]
    orders: list[dict[str, Any]]
    related_moves: list[dict[str, Any]]


@router.get("/moves/{move_id}/explanation", response_model=MoveExplanation)
def move_explanation(move_id: str, db: Db) -> MoveExplanation:
    path = config.explain_dir() / "packs.parquet"
    found = rows(db, "SELECT pack_json FROM read_parquet(?) WHERE move_id = ?",
                 [str(path), move_id]) if path.exists() else []
    if not found:
        raise HTTPException(status_code=404,
                            detail=f"no explanation for move {move_id} (it is outside the "
                                   "explainer universe, or `undercurrent explain` has not run)")
    p = json.loads(found[0]["pack_json"])
    rule = dict(p["rule_explanation"])
    return MoveExplanation(
        move_id=move_id, move=p["move"], start_trade=p["start_trade"],
        headline=Headline(**p["headline"]),
        timeline=[TimelineEvent(**e) for e in p["timeline"]],
        news=NewsBlock(**{k: v for k, v in p["news"].items() if k in NewsBlock.model_fields}),
        rule_explanation=Explanation(**{k: v for k, v in rule.items()
                                        if k in Explanation.model_fields}),
        wallets=p["wallets"], orders=p["orders"],
        related_moves=p["related_moves"],
    )
