"""Extra "context" inputs for the pre-move model: what the market and its relatives were doing.

What: the 20 original features describe one order, its wallet and the market's last hour. They do
not say how the market behaved over a day, whether money is leaning to one side, whether *related*
markets (the same match, the same election) are already moving, what kind of event it is, or when
the event takes place. This module adds those, for a given list of orders.

Why this method: everything is read from one-minute totals, so 50 million trades shrink to a table
that cumulative sums can answer quickly. An order in minute M only sees minutes before M, so the
order itself and everything after it can never enter (tests change later trades and check this).

The schedule needs care. `end_date` comes from a later snapshot of the market list, so it could
contain hindsight. It is used only when the market's web name carries a date (fixed at creation),
the end date fits that date and it is a planned-looking time (a multiple of five minutes).
Otherwise the feature is blank. docs/methods/trade-anomaly.md says how much depends on it.
"""

from __future__ import annotations

import multiprocessing as mp
import re
from concurrent.futures import ProcessPoolExecutor
from datetime import UTC, datetime
from pathlib import Path

import duckdb
import numpy as np
import pandas as pd

from undercurrent import config
from undercurrent.trades.core import HORIZON_S, SQL_YES_DIR, logit
from undercurrent.trades.evaluate import categorize

SETTLE_S = HORIZON_S  # a move's kind is known 6 h after it ends, so earlier moves count from then
WINDOWS_MIN = {"10m": 10, "1h": 60, "6h": 360, "24h": 1440}

MARKET_CONTEXT = [
    "vol_10m", "vol_6h", "vol_24h", "chg_10m", "chg_6h", "chg_24h", "abs_chg_10m", "abs_chg_24h",
    "log_n_10m", "log_n_6h", "log_n_24h", "burst_10m", "burst_1h", "log_usd_1h",
    "room_z", "log_age_market", "log_prior_moves", "log_h_since_move",
]
FLOW_CONTEXT = ["flow_10m", "flow_1h", "flow_24h"]
EVENT_CONTEXT = [
    "ev_log_markets", "ev_vol_10m", "ev_vol_1h", "ev_log_n_10m", "ev_log_n_1h", "ev_log_moves_24h",
]
# Which way the related markets went, seen from this order's side: when only one outcome can win,
# the others falling is a push up for this one.
PUSH_CONTEXT = ["ev_push_10m", "ev_push_1h", "ev_push_6h", "ev_flow_1h", "neg_risk"]
SCHEDULE_CONTEXT = ["h_to_end"]
TYPE_CONTEXT = ["category", "league", "hour", "weekday"]
CONTEXT = (MARKET_CONTEXT + FLOW_CONTEXT + EVENT_CONTEXT + SCHEDULE_CONTEXT + TYPE_CONTEXT
           + PUSH_CONTEXT)

LEAGUES = [
    "cs2", "dota2", "lol", "val", "nba", "nfl", "nhl", "mlb", "cbb", "cfb", "atp", "wta", "itf",
    "epl", "ucl", "uel", "lal", "sea", "bun", "fl1", "mls", "bra", "unl", "ufc",
]
CATEGORY_NAMES = ["sports", "crypto", "politics", "geopolitics", "economy", "other"]


def market_type(slug: str, question: str) -> tuple[int, int]:
    """(category code, league code) from the market's name; league -1 when it has none."""
    head = (slug or "").split("-", 1)[0]
    if head in LEAGUES:
        return 0, LEAGUES.index(head)
    return CATEGORY_NAMES.index(categorize(question or "")), -1


def planned_end(slug: str, end_ts: float) -> float:
    """The scheduled time (unix seconds), or NaN when it might have been filled in afterwards."""
    m = re.search(r"20\d\d-\d\d-\d\d", slug or "")
    if not m or not np.isfinite(end_ts) or end_ts % 300:
        return np.nan
    try:
        named = datetime.fromisoformat(m.group()).replace(tzinfo=UTC).timestamp()
    except ValueError:  # digits that only look like a date
        return np.nan
    return float(end_ts) if -36 * 3600 <= end_ts - named <= 9 * 86_400 else np.nan


def _sums(minute: np.ndarray, at: np.ndarray, columns: dict[str, np.ndarray]):
    """A function giving, for each order, the total of a column over its last h full minutes."""
    cum = {k: np.concatenate([[0.0], np.cumsum(v, dtype=np.float64)]) for k, v in columns.items()}
    hi = np.searchsorted(minute, at, side="left")  # minutes strictly before the order's minute

    def over(name: str, h: int) -> np.ndarray:
        return cum[name][hi] - cum[name][np.searchsorted(minute, at - h, side="left")]
    return over, hi


def market_context(
    at_ts: np.ndarray, direction: np.ndarray, minute: np.ndarray, price: np.ndarray,
    usd: np.ndarray, n: np.ndarray, signed_usd: np.ndarray, move_end_ts: np.ndarray,
    created_ts: float,
) -> dict[str, np.ndarray]:
    """Context of one market's orders from its own minute table (one row per traded minute,
    sorted; price = last YES price of the minute). Uses only minutes before the order's minute."""
    at, d = at_ts // 60, direction.astype(np.float64)
    lp = logit(price)
    step = np.diff(lp, prepend=lp[:1])
    over, hi = _sums(minute, at, {"d2": step * step, "usd": usd, "n": n, "s": signed_usd})
    seen = hi > 0
    now = np.where(seen, lp[np.maximum(hi - 1, 0)], np.nan)
    f: dict[str, np.ndarray] = {}
    for name in ("10m", "6h", "24h"):
        h = WINDOWS_MIN[name]
        f[f"vol_{name}"] = np.sqrt(np.maximum(over("d2", h), 0))
        j = np.searchsorted(minute, at - h, side="left") - 1  # last price before the window
        f[f"chg_{name}"] = d * np.where(j >= 0, now - lp[np.maximum(j, 0)], np.nan)
        f[f"log_n_{name}"] = np.log1p(over("n", h))
    f["abs_chg_10m"], f["abs_chg_24h"] = np.abs(f["chg_10m"]), np.abs(f["chg_24h"])
    day = over("n", 1440) + 1
    f["burst_10m"], f["burst_1h"] = over("n", 10) * 144 / day, over("n", 60) * 24 / day
    f["log_usd_1h"] = np.log1p(over("usd", 60))
    for name in ("10m", "1h", "24h"):
        total = over("usd", WINDOWS_MIN[name])
        f[f"flow_{name}"] = np.where(
            total > 0, d * over("s", WINDOWS_MIN[name]) / np.maximum(total, 1e-9), np.nan)
    # A detected move needs 5 points and 6 times the market's usual change: how far away is that?
    p = 1 / (1 + np.exp(-now))
    need = np.abs(logit(np.clip(p + 0.05 * d, 0.01, 0.99)) - now)
    f["room_z"] = need / np.maximum(f["vol_24h"], 0.04)
    f["log_age_market"] = np.log1p(np.maximum(at_ts - created_ts, 0) / 3600)
    ends = np.sort(move_end_ts) + SETTLE_S
    k = np.searchsorted(ends, at_ts, side="left")
    f["log_prior_moves"] = np.log1p(k)
    last = ends[np.maximum(k - 1, 0)] if len(ends) else np.zeros(len(at_ts))
    f["log_h_since_move"] = np.where(k > 0, np.log1p(np.maximum(at_ts - last, 0) / 3600), np.nan)
    return f


def event_context(
    at_ts: np.ndarray, direction: np.ndarray, event: pd.DataFrame, own_rows: pd.DataFrame,
    created_ts: np.ndarray, move_end_ts: np.ndarray,
) -> dict[str, np.ndarray]:
    """What the *other* markets of the same event did (event totals minus the market's own).

    `event` and `own_rows` are minute tables with d2 (squared change), n, dp (change in points),
    signed (dollars pushing YES up minus down) and usd."""
    at, d = at_ts // 60, direction.astype(np.float64)
    names = ["d2", "n", "dp", "signed", "usd"]
    ev, _ = _sums(event.minute.to_numpy(), at, {c: event[c].to_numpy() for c in names})
    own, _ = _sums(own_rows.minute.to_numpy(), at, {c: own_rows[c].to_numpy() for c in names})
    f = {"ev_log_markets": np.log1p(np.searchsorted(np.sort(created_ts), at_ts, side="left"))}
    for name in ("10m", "1h"):
        h = WINDOWS_MIN[name]
        f[f"ev_vol_{name}"] = np.sqrt(np.maximum(ev("d2", h) - own("d2", h), 0))
        f[f"ev_log_n_{name}"] = np.log1p(np.maximum(ev("n", h) - own("n", h), 0))
    for name in ("10m", "1h", "6h"):
        f[f"ev_push_{name}"] = -d * (ev("dp", WINDOWS_MIN[name]) - own("dp", WINDOWS_MIN[name]))
    other = ev("usd", 60) - own("usd", 60)
    f["ev_flow_1h"] = np.where(
        other > 0.01, -d * (ev("signed", 60) - own("signed", 60)) / np.maximum(other, 0.01), np.nan)
    ends = np.sort(move_end_ts) + SETTLE_S
    f["ev_log_moves_24h"] = np.log1p(np.searchsorted(ends, at_ts, side="left")
                                     - np.searchsorted(ends, at_ts - 86_400, side="left"))
    return f


MINUTES_SQL = f"""
    SELECT t.market_id, t."window" AS win, t.timestamp // 60 AS minute,
           arg_max(t.yes_price, (t.block_number, t.log_index)) AS price,
           sum(t.usd_amount) AS usd, count(*) AS n,
           sum(t.usd_amount * ({SQL_YES_DIR})) AS signed
    FROM {{trades}} t JOIN ids USING (market_id)
    GROUP BY ALL ORDER BY 1, 2, 3"""


def bucket_context(
    con: duckdb.DuckDBPyConnection, orders: pd.DataFrame, markets: pd.DataFrame,
    moves: pd.DataFrame, trades: str = "trades_by_market",
) -> pd.DataFrame:
    """Context rows for `orders` (market_id, window, ts, direction), in the same order.

    `markets` must hold every market of the events involved: id, event_id, slug, question,
    created_ts, end_ts, neg_risk. `moves` is the detector's list (market_id, window, end_ts).
    """
    con.register("ids", pd.DataFrame({"market_id": markets.id}))
    m = con.execute(MINUTES_SQL.format(trades=trades)).df()
    con.unregister("ids")
    m["minute"] = m.minute.astype(np.int64)
    info = markets.set_index("id")
    m["event_id"] = m.market_id.map(info.event_id)
    lp = logit(m.price.to_numpy())
    step = np.diff(lp, prepend=lp[:1]) if len(m) else lp
    new = (m.market_id != m.market_id.shift()) | (m.win != m.win.shift())
    m["d2"] = np.where(new, 0.0, step * step)
    m["dp"] = np.where(new, 0.0, m.price.diff().fillna(0.0))
    own = {k: g for k, g in m.groupby(["market_id", "win"], sort=False)}
    ev = m.groupby(["event_id", "win", "minute"], sort=True)[
        ["d2", "n", "dp", "signed", "usd"]].sum().reset_index()
    ev = {k: g for k, g in ev.groupby(["event_id", "win"], sort=False)}
    mv = moves.assign(event_id=moves.market_id.map(info.event_id))
    mv_own = {k: g.end_ts.to_numpy() for k, g in mv.groupby(["market_id", "window"])}
    mv_ev = {k: g.end_ts.to_numpy() for k, g in mv.groupby(["event_id", "window"])}
    made = {k: g.created_ts.to_numpy() for k, g in markets.groupby("event_id")}
    none = np.zeros(0, np.int64)
    out = np.full((len(orders), len(CONTEXT)), np.nan, np.float32)
    column = {c: i for i, c in enumerate(CONTEXT)}
    ts_all, dir_all = orders.ts.to_numpy(np.int64), orders.direction.to_numpy()
    for (mid, win), rows in orders.groupby(["market_id", "window"], sort=False).indices.items():
        g, r, t = own[mid, win], info.loc[mid], ts_all[rows]
        minute = g.minute.to_numpy()
        f = market_context(
            t, dir_all[rows], minute, g.price.to_numpy(), g.usd.to_numpy(), g.n.to_numpy(),
            g.signed.to_numpy(), mv_own.get((mid, win), none), r.created_ts)
        e = ev[r.event_id, win]
        f |= event_context(
            t, dir_all[rows], e, g, made[r.event_id], mv_ev.get((r.event_id, win), none))
        f["neg_risk"] = float(r.neg_risk)
        f["h_to_end"] = np.clip((planned_end(r.slug, r.end_ts) - t) / 3600, -48, 240)
        f["category"], f["league"] = market_type(r.slug, r.question)
        f["hour"], f["weekday"] = (t % 86_400) / 3600, (t // 86_400 + 3) % 7
        for name, v in f.items():
            out[rows, column[name]] = v
    return pd.DataFrame(out, columns=CONTEXT, index=orders.index)


def _job(args: tuple) -> str:
    """One bucket of events: read its orders, compute, write one parquet file."""
    sample, work, b, n_buckets = args
    con = duckdb.connect(config={"memory_limit": "1GB", "threads": 3, "temp_directory": str(work)})
    con.execute("SET TimeZone = 'UTC'")
    con.execute("SET enable_progress_bar = false")
    con.execute(f"ATTACH '{config.warehouse_path()}' AS w (READ_ONLY)")
    con.execute("USE w")
    markets = con.execute(f"""
        SELECT id, coalesce(event_id, id) AS event_id, slug, question,
               epoch(created_at)::DOUBLE AS created_ts, epoch(end_date)::DOUBLE AS end_ts,
               coalesce(neg_risk, 0)::DOUBLE AS neg_risk
        FROM markets WHERE is_focus AND hash(coalesce(event_id, id)) % {n_buckets} = {b}
          AND coalesce(event_id, id) IN (SELECT coalesce(event_id, id) FROM markets
                                         WHERE id IN (SELECT market_id FROM '{sample}'))""").df()
    con.register("mk", markets)
    orders = con.execute(f"""
        SELECT s.market_id, t."window", s.ts, s.block, s.first_log, {SQL_YES_DIR} AS direction
        FROM '{sample}' s JOIN mk ON mk.id = s.market_id
        JOIN trades_by_market t ON t.market_id = s.market_id
             AND t.block_number = s.block AND t.log_index = s.first_log
        ORDER BY s.market_id, s.ts""").df()
    moves = con.execute(f"""SELECT market_id, "window", end_ts FROM '{config.table_path("moves")}'
                            WHERE market_id IN (SELECT id FROM mk)""").df()
    table = pd.concat([orders[["block", "first_log", "window", "direction"]],
                       bucket_context(con, orders, markets, moves)], axis=1)
    path = Path(work) / f"part-{b:02d}.parquet"
    con.register("result", table)
    con.execute(f"COPY result TO '{path}' (FORMAT parquet)")
    con.close()
    return str(path)


def build(sample: Path, n_buckets: int = 24, workers: int = 4) -> Path:
    """Context features for every order of a feature sample; cached next to it."""
    out = sample.with_name(sample.name.replace("sample-", "context2-"))
    if out.exists():
        return out
    work = out.with_suffix(".work")
    work.mkdir(exist_ok=True)
    jobs = [(str(sample), str(work), b, n_buckets) for b in range(n_buckets)]
    with ProcessPoolExecutor(workers, mp_context=mp.get_context("spawn")) as pool:
        files = list(pool.map(_job, jobs))
    tmp = out.with_suffix(".tmp")
    with duckdb.connect() as con:
        con.execute(f"COPY (SELECT * FROM read_parquet({files})) TO '{tmp}' (FORMAT parquet)")
        want, got = (con.execute(f"SELECT count(*) FROM read_parquet('{p}')").fetchone()[0]
                     for p in (sample, tmp))
    if want != got:
        raise RuntimeError(f"context has {got} rows for {want} orders")
    tmp.replace(out)
    for f in files:
        Path(f).unlink()
    work.rmdir()
    return out
