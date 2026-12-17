"""Endpoints for wash-like trading and linked wallets (HUB-51).

The outputs of `detect-wash` are derived data (docs/decisions/0005): market_wash.parquet,
wash_pairs.parquet, wash_clusters.parquet, wash_edges.parquet, wallet_links.parquet and
wallet_wash.parquet in data/derived/. They are read with DuckDB's `read_parquet` inside the
same queries (joined to `markets` for the question text) and looked up on every request, so
every endpoint answers with empty results before `detect-wash` has run. User input is only ever
a bound parameter; sort orders come from fixed whitelists. The response schemas live here, not
in schemas.py, so this piece does not collide with other tickets.

Wording: "wash-like" and "linked" describe patterns in fills, never intent.
"""

from __future__ import annotations

import json
from typing import Annotated, Literal

from fastapi import APIRouter, HTTPException, Query
from pydantic import BaseModel

from undercurrent import config
from undercurrent.api.db import rows
from undercurrent.api.routes import Db, _require_market

router = APIRouter()
MAX_EDGES = 300


class WashMarketRow(BaseModel):
    market_id: str
    question: str | None
    window: str | None
    is_focus: bool
    reported_usd: float
    self_usd: float
    round_trip_usd: float
    ring_usd: float
    wash_usd: float
    wash_share: float
    adjusted_usd: float
    n_fills: int


class WashTotals(BaseModel):
    markets: int
    reported_usd: float
    wash_usd: float
    wash_share: float


class WashMarketPage(BaseModel):
    total: int
    limit: int
    offset: int
    available: bool
    totals: WashTotals
    items: list[WashMarketRow]


class ClusterRow(BaseModel):
    id: str
    kind: Literal["cluster", "linked"]
    n_wallets: int
    n_markets: int
    volume: float | None
    cancellation: float | None
    score: float | None
    n_pairs: int | None
    n_rings: int | None
    wallets: list[str]


class ClusterPage(BaseModel):
    total: int
    limit: int
    offset: int
    items: list[ClusterRow]


class Member(BaseModel):
    wallet: str
    volume: float
    net_tokens: float
    gross_tokens: float
    net_share: float | None
    n_markets: int
    wash_share: float | None


class Edge(BaseModel):
    wallet_a: str
    wallet_b: str
    usd: float
    n_markets: int
    lift: float | None = None


class ClusterMarket(BaseModel):
    market_id: str
    question: str | None
    usd: float
    kind: str


class ClusterDetail(BaseModel):
    id: str
    kind: Literal["cluster", "linked"]
    n_wallets: int
    n_markets: int
    volume: float | None
    cancellation: float | None
    score: float | None
    reasons: list[str]
    members: list[Member]
    edges: list[Edge]
    edges_total: int
    markets: list[ClusterMarket]


class PairRow(BaseModel):
    wallet_a: str
    wallet_b: str
    matched_usd: float
    n_matches: int
    median_lag_s: float
    cancellation: float
    share: float
    gross_usd: float
    n_fills: int


class MarketWash(BaseModel):
    market_id: str
    available: bool
    reported_usd: float | None
    self_usd: float | None
    round_trip_usd: float | None
    ring_usd: float | None
    round_trip_24h_usd: float | None
    wash_usd: float | None
    wash_share: float | None
    adjusted_usd: float | None
    top_pairs: list[PairRow]
    cluster_ids: list[str]


def _src(name: str) -> str | None:
    """`read_parquet('...')` for a derived file, or None when it does not exist yet."""
    path = config.wash_path(name)
    if not path.exists():
        return None
    return "read_parquet('" + str(path).replace("'", "''") + "')"


MARKET_SORTS = {"share": "w.wash_share DESC, w.wash_usd DESC", "usd": "w.wash_usd DESC",
                "volume": "w.reported_usd DESC"}


@router.get("/wash/markets", response_model=WashMarketPage)
def wash_markets(
    db: Db,
    min_volume: Annotated[float, Query(ge=0)] = 1000,
    focus: bool | None = None,
    window: Literal["election_2024", "recent_2026"] | None = None,
    q: str = "",
    sort: Literal["share", "usd", "volume"] = "usd",
    flagged_only: bool = True,
    limit: Annotated[int, Query(ge=1, le=200)] = 50,
    offset: Annotated[int, Query(ge=0)] = 0,
) -> WashMarketPage:
    """Markets ranked by wash-like share or USD, with volume, focus and window filters."""
    src = _src("market_wash")
    zero = WashTotals(markets=0, reported_usd=0.0, wash_usd=0.0, wash_share=0.0)
    if src is None:
        return WashMarketPage(total=0, limit=limit, offset=offset, available=False, totals=zero,
                              items=[])
    where, params = ["w.reported_usd >= ?"], [min_volume]
    if flagged_only:
        where.append("w.wash_usd > 0")
    if focus is not None:
        where.append("w.is_focus = ?")
        params.append(focus)
    if window:
        where.append('w."window" = ?')
        params.append(window)
    if q.strip():
        like = "%" + q.strip().replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_") + "%"
        where.append("(m.question ILIKE ? ESCAPE '\\' OR m.event_title ILIKE ? ESCAPE '\\')")
        params += [like, like]
    clause = " AND ".join(where)
    frm = f"FROM {src} w LEFT JOIN markets m ON m.id = w.market_id WHERE {clause}"
    t = rows(db, f"SELECT count(*) AS n, coalesce(sum(w.reported_usd), 0) AS rep, "
                 f"coalesce(sum(w.wash_usd), 0) AS wash {frm}", params)[0]
    items = rows(
        db,
        f"""SELECT w.market_id, m.question, w."window" AS window, w.is_focus, w.reported_usd,
                   w.self_usd, w.round_trip_usd, w.ring_usd, w.wash_usd, w.wash_share,
                   w.adjusted_usd, w.n_fills {frm}
            ORDER BY {MARKET_SORTS[sort]}, w.market_id LIMIT ? OFFSET ?""",
        [*params, limit, offset])
    totals = WashTotals(markets=t["n"], reported_usd=t["rep"], wash_usd=t["wash"],
                        wash_share=t["wash"] / t["rep"] if t["rep"] else 0.0)
    return WashMarketPage(total=t["n"], limit=limit, offset=offset, available=True, totals=totals,
                          items=[WashMarketRow(**r) for r in items])


@router.get("/wash/clusters", response_model=ClusterPage)
def wash_clusters(
    db: Db,
    kind: Literal["cluster", "linked"] | None = None,
    limit: Annotated[int, Query(ge=1, le=200)] = 50,
    offset: Annotated[int, Query(ge=0)] = 0,
) -> ClusterPage:
    """Feed of wash-like clusters (by wash USD) and linked wallet groups (by size)."""
    parts, params = [], []
    cl, lk = _src("wash_clusters"), _src("wallet_links")
    if cl and kind in (None, "cluster"):
        parts.append(f"""SELECT cluster_id AS id, 'cluster' AS kind, n_wallets, n_markets,
            volume, cancellation, score, n_pairs, n_rings, wallets[1:3] AS wallets FROM {cl}""")
    if lk and kind in (None, "linked"):
        parts.append(f"""SELECT group_id AS id, 'linked' AS kind, count(DISTINCT w)::INTEGER AS n_wallets,
            max(n_markets)::INTEGER AS n_markets, NULL::DOUBLE AS volume, NULL::DOUBLE AS cancellation,
            median(lift) AS score, NULL::INTEGER AS n_pairs, NULL::INTEGER AS n_rings,
            list(DISTINCT w)[1:3] AS wallets
            FROM (SELECT group_id, wallet_a AS w, n_markets, lift FROM {lk}
                  UNION ALL SELECT group_id, wallet_b, n_markets, lift FROM {lk})
            GROUP BY group_id""")  # noqa: E501
    if not parts:
        return ClusterPage(total=0, limit=limit, offset=offset, items=[])
    union = " UNION ALL ".join(parts)
    total = db.execute(f"SELECT count(*) FROM ({union})", params).fetchone()[0]
    found = rows(
        db,
        f"SELECT * FROM ({union}) ORDER BY (kind = 'cluster') DESC, coalesce(volume, 0) DESC, "
        f"n_wallets DESC, id LIMIT ? OFFSET ?", [*params, limit, offset])
    return ClusterPage(total=total, limit=limit, offset=offset,
                       items=[ClusterRow(**r) for r in found])


def _reasons_cluster(c: dict) -> list[str]:
    out = [f"{c['n_pairs']} wallet pair(s) passed tokens of the same outcome back and forth within "
           f"1 hour at about the same price" if c["n_pairs"] else None,
           f"{c['n_rings']} ring(s): groups of 3+ wallets that trade mostly with each other and "
           f"whose members end with no net tokens" if c["n_rings"] else None,
           f"wash-like USD {c['volume']:,.0f} in {c['n_markets']} market(s)",
           f"net/gross cancellation {c['cancellation']:.2f}, score {c['score']:.2f}",
           "wash-like means the pattern of fills, not a finding about anyone's intent"]
    return [x for x in out if x]


@router.get("/wash/clusters/{cluster_id}", response_model=ClusterDetail)
def wash_cluster(cluster_id: str, db: Db) -> ClusterDetail:
    """Members (volume, net flow), graph edges (capped), markets and reasons of one cluster
    (`c-...`) or linked group (`l-...`)."""
    if cluster_id.startswith("l-"):
        return _linked_detail(db, cluster_id)
    cl, ed = _src("wash_clusters"), _src("wash_edges")
    if cl is None or ed is None:
        raise HTTPException(status_code=404, detail="cluster not found; run detect-wash")
    found = rows(db, f"SELECT cluster_id, n_wallets, n_markets, volume, cancellation, score, "
                     f"n_pairs, n_rings FROM {cl} WHERE cluster_id = ?", [cluster_id])
    if not found:
        raise HTTPException(status_code=404, detail="cluster not found")
    c = found[0]
    ww = _src("wallet_wash")
    wash_join = (f"LEFT JOIN (SELECT wallet, wash_share FROM {ww}) ws ON ws.wallet = m.wallet"
                 if ww else "")
    wash_col = "ws.wash_share" if ww else "NULL::DOUBLE"
    members = rows(db, f"""
        WITH x AS (
          SELECT wallet_a AS wallet, market_id, usd, -net_yes_tokens_a_to_b AS ny,
                 -net_no_tokens_a_to_b AS nn, gross_shares AS g FROM {ed} WHERE cluster_id = ?
          UNION ALL
          SELECT wallet_b, market_id, usd, net_yes_tokens_a_to_b, net_no_tokens_a_to_b,
                 gross_shares FROM {ed} WHERE cluster_id = ?)
        SELECT m.wallet, m.volume, m.net_tokens, m.gross_tokens,
               CASE WHEN m.gross_tokens > 0 THEN m.net_tokens / m.gross_tokens END AS net_share,
               m.n_markets, {wash_col} AS wash_share
        FROM (SELECT wallet, sum(usd) AS volume, abs(sum(ny)) + abs(sum(nn)) AS net_tokens,
                     sum(g) AS gross_tokens, count(DISTINCT market_id)::INTEGER AS n_markets
              FROM x GROUP BY wallet) m {wash_join}
        ORDER BY m.volume DESC, m.wallet""", [cluster_id, cluster_id])
    n_edges = db.execute(
        f"SELECT count(*) FROM (SELECT 1 FROM {ed} WHERE cluster_id = ? GROUP BY wallet_a, wallet_b)",  # noqa: E501
        [cluster_id]).fetchone()[0]
    edges = rows(db, f"""SELECT wallet_a, wallet_b, sum(usd) AS usd,
                                count(DISTINCT market_id)::INTEGER AS n_markets
                         FROM {ed} WHERE cluster_id = ? GROUP BY wallet_a, wallet_b
                         ORDER BY usd DESC, wallet_a, wallet_b LIMIT {MAX_EDGES}""", [cluster_id])
    mk = rows(db, f"""SELECT e.market_id, m.question, sum(e.usd) AS usd,
                             string_agg(DISTINCT e.kind, '+') AS kind
                      FROM {ed} e LEFT JOIN markets m ON m.id = e.market_id
                      WHERE e.cluster_id = ? GROUP BY e.market_id, m.question
                      ORDER BY usd DESC LIMIT 100""", [cluster_id])
    return ClusterDetail(
        id=cluster_id, kind="cluster", n_wallets=c["n_wallets"], n_markets=c["n_markets"],
        volume=c["volume"], cancellation=c["cancellation"], score=c["score"],
        reasons=_reasons_cluster(c), members=[Member(**m) for m in members],
        edges=[Edge(**e) for e in edges], edges_total=n_edges,
        markets=[ClusterMarket(**m) for m in mk])


def _linked_detail(db, group_id: str) -> ClusterDetail:
    lk = _src("wallet_links")
    if lk is None:
        raise HTTPException(status_code=404, detail="linked group not found; run detect-wash")
    pairs = rows(db, f"SELECT wallet_a, wallet_b, n_markets, n_coincidences, expected, lift, "
                     f"p_value FROM {lk} WHERE group_id = ? ORDER BY lift DESC, wallet_a, wallet_b",
                 [group_id])
    if not pairs:
        raise HTTPException(status_code=404, detail="linked group not found")
    ww = _src("wallet_wash")
    wash = {r["wallet"]: r["wash_share"] for r in rows(
        db, f"SELECT wallet, wash_share FROM {ww} WHERE linked_group_id = ?", [group_id])} if ww \
        else {}
    stats: dict[str, dict] = {}
    for p in pairs:
        for w in (p["wallet_a"], p["wallet_b"]):
            s = stats.setdefault(w, {"n": 0, "m": 0})
            s["n"] += 1
            s["m"] = max(s["m"], p["n_markets"])
    members = [Member(wallet=w, volume=0.0, net_tokens=0.0, gross_tokens=0.0, net_share=None,
                      n_markets=s["m"], wash_share=wash.get(w))
               for w, s in sorted(stats.items(), key=lambda kv: (-kv[1]["n"], kv[0]))]
    best = max(p["n_markets"] for p in pairs)
    return ClusterDetail(
        id=group_id, kind="linked", n_wallets=len(stats), n_markets=best, volume=None,
        cancellation=None, score=sorted(p["lift"] for p in pairs)[len(pairs) // 2],
        reasons=[
            f"{len(pairs)} wallet pair(s) placed same-direction taker orders in the same or "
            f"adjacent block in {min(p['n_markets'] for p in pairs)} to {best} markets",
            "each pair coincides in more markets than the null predicts (lift = observed markets with a "  # noqa: E501
            "coincidence / expected by chance)",
            "linked means correlated trading, not proof of one owner; funding links are not in "
            "the data"],
        members=members,
        edges=[Edge(wallet_a=p["wallet_a"], wallet_b=p["wallet_b"], usd=0.0,
                    n_markets=p["n_markets"], lift=p["lift"]) for p in pairs[:MAX_EDGES]],
        edges_total=len(pairs), markets=[])


@router.get("/markets/{market_id}/wash", response_model=MarketWash)
def market_wash(market_id: str, db: Db) -> MarketWash:
    """Reported vs wash-adjusted volume of one market, by detector, and its top pairs."""
    _require_market(db, market_id)
    mw = _src("market_wash")
    empty = MarketWash(market_id=market_id, available=False, reported_usd=None, self_usd=None,
                       round_trip_usd=None, ring_usd=None, round_trip_24h_usd=None, wash_usd=None,
                       wash_share=None, adjusted_usd=None, top_pairs=[], cluster_ids=[])
    if mw is None:
        return empty
    r = rows(db, f"SELECT reported_usd, self_usd, round_trip_usd, ring_usd, round_trip_24h_usd, "
                 f"wash_usd, wash_share, adjusted_usd FROM {mw} WHERE market_id = ?", [market_id])
    if not r:
        return empty
    pp, ed = _src("wash_pairs"), _src("wash_edges")
    pairs = rows(db, f"SELECT wallet_a, wallet_b, matched_usd, n_matches, median_lag_s, "
                     f"cancellation, share, gross_usd, n_fills FROM {pp} WHERE market_id = ? "
                     f"ORDER BY matched_usd DESC, wallet_a LIMIT 10", [market_id]) if pp else []
    cids = [x[0] for x in db.execute(
        f"SELECT DISTINCT cluster_id FROM {ed} WHERE market_id = ? ORDER BY 1 LIMIT 20",
        [market_id]).fetchall()] if ed else []
    return MarketWash(market_id=market_id, available=True, **r[0],
                      top_pairs=[PairRow(**p) for p in pairs], cluster_ids=cids)


@router.get("/eval/wash")
def wash_eval() -> dict:
    """The evaluation written by `detect-wash` (derived/eval/wash_eval.json)."""
    path = config.wash_eval_path()
    if not path.exists():
        raise HTTPException(status_code=404, detail="wash evaluation not found; run detect-wash")
    return json.loads(path.read_text())
