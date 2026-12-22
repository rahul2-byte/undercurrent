"""Endpoints for traders: the wallet feed, a wallet profile and the evaluation file.

Data: derived/wallet_scores.parquet (one row per wallet and period) and
derived/order_markouts.parquet (one row per taker order, sorted by wallet so a profile reads only
a few row groups), plus trade_scores.parquet for the trade anomaly reasons and, when it exists,
wallet_wash.parquet. wallet_scores_adjusted.parquet (`score-wallets-adjusted`) adds the edge
with the price level taken out; without it those fields are null and nothing else changes.
Like the other derived endpoints every file is read with `read_parquet` inside the query and is
optional: before `score-wallets` has run the feed is empty and a profile is a 404. User input is
only ever a bound parameter; sort order and columns come from fixed whitelists.

Wording: "unusual" and "edge", never accusations. The verdict text states what the numbers can and
cannot show (a significant edge is a statistical statement, not proof of anything).
"""

from __future__ import annotations

import json
import re
from typing import Annotated, Literal

from fastapi import APIRouter, HTTPException, Query
from pydantic import BaseModel

from undercurrent import config
from undercurrent.api.db import rows
from undercurrent.api.routes import Db
from undercurrent.wallets.periods import PERIOD_LABELS, PERIODS

router = APIRouter()

Period = Literal["recent_2026", "election_2024", "p1", "p2"]
SORTS = {
    "unusual": "anom_pct DESC NULLS LAST, usd DESC",
    "edge": "edge_6h DESC NULLS LAST, usd DESC",
    "edge_adjusted": "edge_adj DESC NULLS LAST, usd DESC",
    "volume": "usd DESC",
}
ADDRESS = re.compile(r"^0x[0-9a-f]{1,64}$")
MAX_SERIES_POINTS = 600
TEST_MIN_ORDERS, TEST_MIN_MARKETS = 30, 20
FDR = 0.1


class WalletRow(BaseModel):
    wallet: str
    period: str
    n_orders: int
    n_markets: int
    usd: float
    edge: float | None  # shrunk 6 h markout (logit units)
    edge_lo: float | None
    edge_hi: float | None
    mean_markout: float | None  # raw USD-weighted 6 h markout
    t_stat: float | None
    p_value: float | None
    q_value: float | None
    tested: bool
    anomaly_pct: float | None
    reasons: list[str]
    # the same wallet with the price level taken out; all null without the adjusted file
    edge_adj: float | None = None  # shrunk, like `edge`
    edge_adj_lo: float | None = None
    edge_adj_hi: float | None = None
    mean_markout_adj: float | None = None
    q_adj: float | None = None
    buy_price: float | None = None  # average price of the token its orders were long


class WalletPage(BaseModel):
    total: int
    limit: int
    offset: int
    period: str
    sort: str
    adjusted_available: bool
    items: list[WalletRow]


class PeriodStats(WalletRow):
    label: str
    hit_rate: float | None
    roi_res: float | None
    n_roi: int
    hhi: float | None
    top_share: float | None
    pre_move_share: float | None
    maker_share: float | None
    age_days: float | None
    first_order_usd: float | None
    fresh_big_first: bool
    edge_1h: float | None
    edge_24h: float | None
    verdict: str
    hit_adj: float | None = None  # hit rate minus the hit rate expected at its prices
    hit_price: float | None = None  # that expected hit rate
    price_part: float | None = None  # what the average order at its prices got


class WalletMarket(BaseModel):
    market_id: str
    question: str | None
    window: str
    n_orders: int
    usd: float
    mean_markout_6h: float | None


class WalletOrder(BaseModel):
    market_id: str
    question: str | None
    ts: int
    block_number: int
    log_index: int
    direction: int
    price: float
    usd: float
    markout_5m: float | None
    markout_1h: float | None
    markout_6h: float | None
    markout_24h: float | None
    resolution_return: float | None
    label: int | None
    reasons: list[str]


class SeriesPoint(BaseModel):
    time: int
    value: float


class WashInfo(BaseModel):
    available: bool
    wash_usd: float | None = None
    wash_share: float | None = None
    cluster_id: str | None = None
    linked_group_id: str | None = None


class WalletProfile(BaseModel):
    wallet: str
    periods: list[PeriodStats]
    markets: list[WalletMarket]
    orders: list[WalletOrder]
    series: list[SeriesPoint]
    series_note: str
    wash: WashInfo


def _src(path) -> str | None:
    return None if not path.exists() else "read_parquet('" + str(path).replace("'", "''") + "')"


def verdict(r: dict) -> str:
    """Plain-words reading of one period's edge. Honest about luck, never accusatory."""
    q = r["q_value"]
    if not r["tested"]:
        return (f"Too little activity to test: a test needs at least {TEST_MIN_ORDERS} orders in "
                f"{TEST_MIN_MARKETS} markets with an observed 6 h markout.")
    if q is not None and q < FDR:
        return (f"Edge unlikely to be luck at a {FDR:.0%} false-discovery rate (q = {q:.2g}). "
                "That is a statistical statement about the past; it does not show why, "
                "and most such wallets do not keep it.")
    return (f"Edge not distinguishable from luck (q = {q:.2g}). Among wallets this active, some "
            "always look good by chance.") if q is not None else "No test result."


_ROW = ("wallet, period, n_orders, n_markets, usd, edge_6h AS edge, edge_6h_lo AS edge_lo, "
        "edge_6h_hi AS edge_hi, mo_6h AS mean_markout, t_6h AS t_stat, p_perm AS p_value, "
        "q_value, eligible AS tested, anom_pct AS anomaly_pct, reasons")


_ADJ = ("edge_adj", "edge_adj_lo", "edge_adj_hi", "mo_adj AS mean_markout_adj", "q_adj",
        "side AS buy_price")
_ADJ_PROFILE = ("hit_adj", "hit_price", "price_part")


def _with_adjusted(src: str, adj: str, columns: tuple[str, ...], where: str) -> str:
    """wallet_scores rows with the adjusted columns beside them (null when not scored)."""
    return (f"(SELECT s.*, a.* EXCLUDE (wallet, period) FROM (SELECT * FROM {src} WHERE {where}) s "
            f"LEFT JOIN (SELECT wallet, period, {', '.join(columns)} FROM {adj} WHERE {where}) a "
            "USING (wallet, period))")


def _names_of(columns: tuple[str, ...]) -> str:
    return "".join(f", {c.split(' AS ')[-1]}" for c in columns)


def _clean(r: dict) -> dict:
    return {k: (None if isinstance(v, float) and v != v else v) for k, v in r.items()}


@router.get("/wallets", response_model=WalletPage)
def wallet_feed(
    db: Db,
    sort: Literal["unusual", "edge", "edge_adjusted", "volume"] = "unusual",
    window: Period = "recent_2026",
    min_orders: Annotated[int, Query(ge=1)] = 5,
    significant_only: bool = False,
    q: str = "",
    limit: Annotated[int, Query(ge=1, le=200)] = 50,
    offset: Annotated[int, Query(ge=0)] = 0,
) -> WalletPage:
    """Wallets of one period. `unusual` ranks by the Isolation Forest percentile, `edge` by the
    shrunk 6 h markout (only wallets with a markout), `edge_adjusted` by the same with the price
    level taken out (falls back to `edge` without the adjusted file; `sort` in the answer says
    what was used), `volume` by USD traded. `significant_only` keeps wallets that pass the luck
    check; under `edge_adjusted` they must pass it both before and after the price (a pass after
    the price alone can come from orders that went nowhere, see wallets/adjusted.py)."""
    src = _src(config.wallet_scores_path())
    adj = _src(config.wallet_scores_adjusted_path())
    if sort == "edge_adjusted" and adj is None:
        sort = "edge"
    if src is None:
        return WalletPage(total=0, limit=limit, offset=offset, period=window, sort=sort,
                          adjusted_available=adj is not None, items=[])
    columns = _ROW
    if adj is not None:
        # `window` is one of the Period literals, so it is safe to write into the query
        src = _with_adjusted(src, adj, _ADJ, f"period = '{window}'")
        columns += _names_of(_ADJ)
    where, params = ["period = ?", "n_orders >= ?"], [window, min_orders]
    if significant_only:
        where.append("q_value < ?")
        params.append(FDR)
        if sort == "edge_adjusted":
            where.append("q_adj < ?")
            params.append(FDR)
    if sort == "edge_adjusted":
        where.append("edge_adj IS NOT NULL")
    if sort == "edge":
        where.append("edge_6h IS NOT NULL")
    if sort == "unusual":
        where.append("anom_pct IS NOT NULL")
    prefix = q.strip().lower()
    if prefix:
        esc = prefix.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")
        where.append("wallet LIKE ? ESCAPE '\\'")
        params.append(esc + "%")
    clause = " AND ".join(where)
    total = db.execute(f"SELECT count(*) FROM {src} WHERE {clause}", params).fetchone()[0]
    found = rows(db, f"SELECT {columns} FROM {src} WHERE {clause} "
                     f"ORDER BY {SORTS[sort]}, wallet LIMIT ? OFFSET ?", [*params, limit, offset])
    return WalletPage(total=total, limit=limit, offset=offset, period=window, sort=sort,
                      adjusted_available=adj is not None,
                      items=[WalletRow(**_clean(r)) for r in found])


def _period_rows(db, src: str, address: str) -> list[PeriodStats]:
    columns = (f"{_ROW}, hit_6h, roi_res, n_roi, hhi, top_share, pre_move_share, maker_share, "
               "age_days, first_order_usd, fresh_big_first, edge_1h, edge_24h")
    adj = _src(config.wallet_scores_adjusted_path())
    if adj is not None:
        # `address` has passed the ADDRESS pattern (0x and hex digits only)
        src = _with_adjusted(src, adj, _ADJ + _ADJ_PROFILE, f"wallet = '{address}'")
        columns += _names_of(_ADJ + _ADJ_PROFILE)
    found = rows(db, f"SELECT {columns} FROM {src} WHERE wallet = ?", [address])
    out = []
    for r in sorted(found, key=lambda r: PERIODS.index(r["period"])):
        r = _clean(r)
        out.append(PeriodStats(**r, label=PERIOD_LABELS[r["period"]], hit_rate=r.pop("hit_6h"),
                               verdict=verdict(r)))
    return out


def _names(db, ids: set[str]) -> dict[str, str]:
    if not ids:
        return {}
    marks = ", ".join("?" for _ in ids)
    return {r["id"]: r["question"] for r in rows(
        db, f"SELECT id, question FROM markets WHERE id IN ({marks})", sorted(ids))}


def _series(db, om: str, address: str) -> list[SeriesPoint]:
    """Cumulative approximate mark-to-market P&L at 6 h: each order adds
    usd * markout * (1 - price of the token it bought). (d price) = p(1-p) d logit, and an order
    holds usd/side_price shares, so dollars = usd * markout * (1 - side_price). A first-order
    approximation, labelled as such on the page. Thinned to at most MAX_SERIES_POINTS."""
    found = rows(db, f"""
        SELECT ts, sum(usd * mo_6h * (1 - CASE WHEN direction > 0 THEN price ELSE 1 - price END))
               AS gain
        FROM {om} WHERE taker = ? AND mo_6h IS NOT NULL GROUP BY ts ORDER BY ts""", [address])
    total, pts = 0.0, []
    for r in found:
        total += r["gain"]
        pts.append(SeriesPoint(time=r["ts"], value=round(total, 2)))
    if len(pts) > MAX_SERIES_POINTS:
        step = len(pts) / MAX_SERIES_POINTS
        pts = [pts[int(i * step)] for i in range(MAX_SERIES_POINTS)] + [pts[-1]]
    return pts


def _wash(db, address: str) -> WashInfo:
    src = _src(config.wallet_wash_path())
    if src is None:
        return WashInfo(available=False)
    found = rows(db, f"SELECT wash_usd, wash_share, cluster_id, linked_group_id FROM {src} "
                     f"WHERE wallet = ?", [address])
    return WashInfo(available=True, **_clean(found[0])) if found else WashInfo(available=True)


@router.get("/wallets/{address}", response_model=WalletProfile)
def wallet_profile(address: str, db: Db) -> WalletProfile:
    """Everything the wallet page shows. 404 for a wallet without any scored order."""
    address = address.lower()
    src, om = _src(config.wallet_scores_path()), _src(config.order_markouts_path())
    if not ADDRESS.match(address) or src is None or om is None:
        raise HTTPException(status_code=404, detail="wallet not found (has score-wallets run?)")
    periods = _period_rows(db, src, address)
    if not periods:
        raise HTTPException(status_code=404, detail="wallet not found")
    top = rows(db, f"""
        SELECT market_id, "window", count(*) AS n_orders, sum(usd) AS usd,
               sum(usd * mo_6h) FILTER (WHERE mo_6h IS NOT NULL)
                 / nullif(sum(usd) FILTER (WHERE mo_6h IS NOT NULL), 0) AS mean_markout_6h
        FROM {om} WHERE taker = ? GROUP BY market_id, "window" ORDER BY usd DESC LIMIT 15""",
               [address])
    recent = rows(db, f"""
        SELECT market_id, ts, block_number, log_index, direction::INTEGER AS direction,
               price, usd, mo_5m AS markout_5m, mo_1h AS markout_1h, mo_6h AS markout_6h,
               mo_24h AS markout_24h, res_ret AS resolution_return, label::INTEGER AS label
        FROM {om} WHERE taker = ? ORDER BY ts DESC, block_number DESC, log_index DESC LIMIT 25""",
                  [address])
    names = _names(db, {r["market_id"] for r in top} | {r["market_id"] for r in recent})
    reasons: dict[tuple, list[str]] = {}
    ts_src = _src(config.trade_scores_path())
    if ts_src and recent:
        ids = sorted({r["market_id"] for r in recent})
        marks = ", ".join("?" for _ in ids)
        for r in rows(db, f"SELECT market_id, block_number, log_index, reasons FROM {ts_src} "
                          f"WHERE taker = ? AND market_id IN ({marks})", [address, *ids]):
            reasons[(r["market_id"], r["block_number"], r["log_index"])] = r["reasons"] or []
    orders = [WalletOrder(**_clean(r), question=names.get(r["market_id"]),
                          reasons=reasons.get((r["market_id"], r["block_number"], r["log_index"]),
                                              [])) for r in recent]
    return WalletProfile(
        wallet=address, periods=periods,
        markets=[WalletMarket(**_clean(r), question=names.get(r["market_id"])) for r in top],
        orders=orders, series=_series(db, om, address),
        series_note=("Cumulative approximate 6 h mark-to-market gain in USD: for each order, "
                     "USD x 6 h markout x (1 - price paid for the token). Orders without an "
                     "observed 6 h markout are left out."),
        wash=_wash(db, address))


@router.get("/eval/traders")
def traders_eval() -> dict:
    """The evaluation written by `score-wallets` (derived/eval/traders_eval.json)."""
    path = config.traders_eval_path()
    if not path.exists():
        raise HTTPException(status_code=404,
                            detail="trader evaluation not found; run score-wallets")
    return json.loads(path.read_text())


def _eval_file(path, command: str) -> dict:
    if not path.exists():
        raise HTTPException(status_code=404, detail=f"not found; run {command}")
    return json.loads(path.read_text())


@router.get("/eval/traders-adjusted")
def traders_adjusted_eval() -> dict:
    """The before and after comparison written by `score-wallets-adjusted`."""
    return _eval_file(config.traders_adjusted_eval_path(), "score-wallets-adjusted")


@router.get("/eval/trader-ranking")
def trader_ranking_eval() -> dict:
    """The ranking comparison of decision 0018 ({"dev": ..., "unseen": ...})."""
    return _eval_file(config.trader_ranking_eval_path(), "scripts/eval_trader_ranking.py")
