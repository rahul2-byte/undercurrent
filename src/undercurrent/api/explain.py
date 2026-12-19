"""Endpoints for the move explainer: one move's evidence timeline and explanation, the
explanations feed and the explainer evaluation.

Data: derived/explain/packs.parquet (one JSON evidence pack per move), explanations.parquet (one
flat row per move) and, when it exists, llm_explanations.jsonl (written by `explain-moves`).
Like the other derived endpoints, every file is optional and read with `read_parquet` inside the
query: before `explain-rules` has run the feed is empty and a single move is a 404. The website
is useful without the LLM file: the response always carries the deterministic timeline and the
rule-based explanation, and `llm.status` says "not_generated" until credentials exist.
User input is only ever a bound parameter; the sort comes from a fixed whitelist.
"""

from __future__ import annotations

import json
from typing import Annotated, Any, Literal

from fastapi import APIRouter, HTTPException, Query
from pydantic import BaseModel

from undercurrent import config
from undercurrent.api.db import rows
from undercurrent.api.routes import Db

router = APIRouter()

SORTS = {
    "size": "abs(delta_pp) DESC",
    "volume": "usd_volume DESC",
    "recent": "start_ts DESC",
    "lead": "lead_min ASC NULLS LAST",
}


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
    """Either explanation: the rule-based one (extra fields rule/strength/facts) or the LLM's."""

    driver: str
    confidence: str
    summary: str
    timeline: list[TimelineClaim]
    caveats: list[str]
    rule: str | None = None
    strength: str | None = None
    facts: dict[str, Any] | None = None
    grounding: dict[str, Any] | None = None


class LLMBlock(BaseModel):
    status: str  # not_generated | ok | refusal | max_tokens | parse_error | api_error ...
    note: str | None = None
    model: str | None = None
    via: str | None = None
    created_at: int | None = None
    explanation: Explanation | None = None


class MoveExplanation(BaseModel):
    move_id: str
    move: dict[str, Any]
    start_trade: dict[str, Any]
    headline: Headline
    timeline: list[TimelineEvent]
    news: NewsBlock
    rule_explanation: Explanation
    llm: LLMBlock
    wallets: list[dict[str, Any]]
    orders: list[dict[str, Any]]
    related_moves: list[dict[str, Any]]


class ExplanationRow(BaseModel):
    move_id: str
    market_id: str
    window: str
    kind: str
    direction: str
    question: str
    event_title: str | None
    start_ts: int
    delta_pp: float
    usd_volume: float
    driver: str
    rule: str
    coverage: str
    has_news: bool
    n_relevant: int
    lead_min: float | None
    trading_before_news: bool
    flow_signal: bool
    n_unusual: int
    llm_driver: str | None = None


class ExplanationPage(BaseModel):
    total: int
    limit: int
    offset: int
    items: list[ExplanationRow]


def _src(name: str) -> str | None:
    path = config.explain_dir() / name
    if not path.exists():
        return None
    return "read_parquet('" + str(path).replace("'", "''") + "')"


_LLM_CACHE: dict[str, tuple[float, dict[str, dict]]] = {}


def _llm_outputs() -> dict[str, dict]:
    """llm_explanations.jsonl as {move_id: record}; re-read only when the file changes."""
    path = config.explain_dir() / "llm_explanations.jsonl"
    if not path.exists():
        return {}
    mtime = path.stat().st_mtime
    hit = _LLM_CACHE.get(str(path))
    if hit and hit[0] == mtime:
        return hit[1]
    latest: dict[str, dict] = {}
    for line in path.read_text().splitlines():
        if line.strip():
            r = json.loads(line)
            latest[r["move_id"]] = r
    _LLM_CACHE[str(path)] = (mtime, latest)
    return latest


def _llm_block(move_id: str) -> LLMBlock:
    rec = _llm_outputs().get(move_id)
    if rec is None:
        return LLMBlock(status="not_generated",
                        note="LLM explanation not generated yet. It needs Anthropic credentials; "
                             "run `uv run undercurrent explain-moves` once they exist.")
    if rec["status"] != "ok" or not rec.get("output"):
        return LLMBlock(status=rec["status"], model=rec.get("model"), via=rec.get("via"),
                        created_at=rec.get("created_at"),
                        note=f"The model call did not give a usable answer ({rec['status']}).")
    out = rec["output"]
    return LLMBlock(status="ok", model=rec.get("model"), via=rec.get("via"),
                    created_at=rec.get("created_at"),
                    explanation=Explanation(**out, grounding=rec.get("grounding")))


@router.get("/moves/{move_id}/explanation", response_model=MoveExplanation)
def move_explanation(move_id: str, db: Db) -> MoveExplanation:
    src = _src("packs.parquet")
    found = [] if src is None else rows(
        db, f"SELECT pack_json FROM {src} WHERE move_id = ?", [move_id])
    if not found:
        raise HTTPException(status_code=404,
                            detail=f"no explanation for move {move_id} (it is outside the "
                                   "explainer universe, or `explain-rules` has not run)")
    p = json.loads(found[0]["pack_json"])
    rule = dict(p["rule_explanation"])
    return MoveExplanation(
        move_id=move_id, move=p["move"], start_trade=p["start_trade"],
        headline=Headline(**p["headline"]),
        timeline=[TimelineEvent(**e) for e in p["timeline"]],
        news=NewsBlock(**{k: v for k, v in p["news"].items() if k in NewsBlock.model_fields}),
        rule_explanation=Explanation(**{k: v for k, v in rule.items()
                                        if k in Explanation.model_fields}),
        llm=_llm_block(move_id), wallets=p["wallets"], orders=p["orders"],
        related_moves=p["related_moves"],
    )


@router.get("/explanations", response_model=ExplanationPage)
def explanations(
    db: Db,
    driver: Literal["news", "flow", "unclear"] | None = None,
    window: Literal["election_2024", "recent_2026"] | None = None,
    kind: Literal["information", "reverted"] | None = None,
    has_news: bool | None = None,
    trading_before_news: bool | None = None,
    min_lead_min: float | None = None,
    max_lead_min: float | None = None,
    q: str = "",
    sort: Literal["size", "volume", "recent", "lead"] = "volume",
    limit: Annotated[int, Query(ge=1, le=200)] = 50,
    offset: Annotated[int, Query(ge=0)] = 0,
) -> ExplanationPage:
    """The feed. `lead` filters are minutes from the move's start to the first relevant article
    seen (positive = news came after the first trade); they exclude moves without news."""
    src = _src("explanations.parquet")
    if src is None:
        return ExplanationPage(total=0, limit=limit, offset=offset, items=[])
    where, params = ["1 = 1"], []
    for col, val in (("driver", driver), ('"window"', window), ("kind", kind),
                     ("has_news", has_news), ("trading_before_news", trading_before_news)):
        if val is not None:
            where.append(f"{col} = ?")
            params.append(val)
    if min_lead_min is not None:
        where.append("lead_min >= ?")
        params.append(min_lead_min)
    if max_lead_min is not None:
        where.append("lead_min <= ?")
        params.append(max_lead_min)
    if q.strip():
        like = "%" + q.strip().replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_") + "%"
        where.append("(question ILIKE ? ESCAPE '\\' OR event_title ILIKE ? ESCAPE '\\')")
        params += [like, like]
    clause = " AND ".join(where)
    total = db.execute(f"SELECT count(*) FROM {src} WHERE {clause}", params).fetchone()[0]
    cols = ", ".join('"window"' if c == "window" else c
                     for c in ExplanationRow.model_fields if c != "llm_driver")
    found = rows(db, f"SELECT {cols} FROM {src} WHERE {clause} "
                     f"ORDER BY {SORTS[sort]}, move_id LIMIT ? OFFSET ?",
                 [*params, limit, offset])
    llm = _llm_outputs()
    items = []
    for r in found:
        rec = llm.get(r["move_id"])
        drv = rec["output"]["driver"] if rec and rec.get("status") == "ok" else None
        items.append(ExplanationRow(**r, llm_driver=drv))
    return ExplanationPage(total=total, limit=limit, offset=offset, items=items)


@router.get("/eval/explainer")
def explainer_eval() -> dict:
    """The evaluation written by `undercurrent explain-rules` (derived/eval/explainer_eval.json)."""
    path = config.explainer_eval_path()
    if not path.exists():
        raise HTTPException(status_code=404,
                            detail="explainer evaluation not found; run explain-rules")
    return json.loads(path.read_text())
