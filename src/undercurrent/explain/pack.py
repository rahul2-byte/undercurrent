"""Build one evidence pack per move from the derived data (no news yet).

What: a JSON-able dict per move holding the facts an explanation may use, each with a stable
`id` ("move:...", "trade:block:log", "order:block:log", "wallet:0x...", later "news:...").
Why ids: an explanation must point at the evidence for each claim, and a
checker can then verify mechanically that the id exists and that the timestamp it is attached to
matches the evidence. Free-text citations cannot be checked that way.

Why this universe: all `information` moves (they persisted, so a real reason is plausible) plus
the largest `reverted` moves (a contrast group: spikes that disappeared, where "unclear" or
"flow" is the expected answer and a good explainer should not invent a news cause). `resolution`
moves are excluded: the cause is the market ending, not news or flow. Reverted moves are capped
(MAX_REVERTED) to keep the GDELT budget and the website focused.

The heavy part is a handful of set-based DuckDB queries over a temp table of the universe, not
one query per move; run it under `flock data/.heavy.lock`.
"""

from __future__ import annotations

import json
import re
import time
from collections import defaultdict
from datetime import UTC, datetime, timedelta

import duckdb

from undercurrent import config
from undercurrent.trades.core import LOG_SHIFT

MAX_REVERTED = 1500
CONTEXT_S = 2 * 3600
PATH_POINTS = 240  # downsampled price path length (1-minute data, then bucketed)
TOP_WALLETS = 5
TOP_ORDERS = 10
TOP_RELATED = 6
PRE_WINDOW_S = 6 * 3600  # same horizon as the trade anomaly labels
SCHEMA = 1


_MATCH_SLUG = re.compile(r"^[a-z0-9]+-.+-(\d{4}-\d{2}-\d{2})(?:-|$)")


def match_start(event_slug: str | None, end_date: datetime | None) -> int | None:
    """Scheduled start of the match a market is about (unix seconds), or None for other markets.

    Match markets have a dated slug ("nba-lal-hou-2026-11-30") and, for most leagues, an
    `end_date` equal to the scheduled start. Where `end_date` is days away from the slug's date
    (some tennis, cricket and basketball leagues) the start time is unknown, so the whole match
    day counts: the earlier of the two clocks, conservative for "was this move during play?"."""
    m = _MATCH_SLUG.match(event_slug or "")
    if not m:
        return None
    day = datetime.strptime(m.group(1), "%Y-%m-%d").replace(tzinfo=UTC)
    if end_date is not None and day - timedelta(days=1) <= end_date < day + timedelta(days=2):
        return int(end_date.timestamp())
    return int(day.timestamp())


def _src(path) -> str:
    return "read_parquet('" + str(path).replace("'", "''") + "')"


def select_universe(con: duckdb.DuckDBPyConnection, max_reverted: int | None = None) -> list[dict]:
    """All information moves + the largest reverted ones, with market text. Ordered by size."""
    cap = MAX_REVERTED if max_reverted is None else max_reverted
    cur = con.execute(
        f"""WITH mv AS (
              SELECT mv.*, m.question, m.event_title, m.event_id, m.event_slug, m.end_date,
                     row_number() OVER (PARTITION BY mv.kind ORDER BY abs(mv.delta_pp) DESC,
                                        mv.move_id) AS rk
              FROM {_src(config.table_path("moves"))} mv JOIN markets m ON m.id = mv.market_id
              WHERE mv.kind IN ('information', 'reverted'))
            SELECT * EXCLUDE (rk) FROM mv WHERE kind = 'information' OR rk <= ?
            ORDER BY abs(delta_pp) DESC, move_id""",
        [cap],
    )
    names = [d[0] for d in cur.description]
    return [dict(zip(names, r, strict=True)) for r in cur.fetchall()]


def _load_universe_table(con, moves: list[dict]) -> None:
    con.execute("""CREATE OR REPLACE TEMP TABLE u (move_id VARCHAR, market_id VARCHAR,
                   win VARCHAR, dir INTEGER, start_ts BIGINT, start_block BIGINT,
                   start_log BIGINT, end_ts BIGINT, start_key HUGEINT)""")
    con.executemany(
        "INSERT INTO u VALUES (?,?,?,?,?,?,?,?,?)",
        [(m["move_id"], m["market_id"], m["window"], 1 if m["direction"] == "up" else -1,
          m["start_ts"], m["start_block"], m["start_log_index"], m["end_ts"],
          m["start_block"] * (1 << LOG_SHIFT) + m["start_log_index"]) for m in moves],
    )


def _price_paths(con) -> dict[str, list[tuple[int, float]]]:
    res = con.execute(
        """SELECT u.move_id, (t.timestamp // 60) * 60 AS minute,
                  sum(t.yes_price * t.token_amount) / nullif(sum(t.token_amount), 0) AS p
           FROM u JOIN trades_by_market t ON t.market_id = u.market_id
             AND t.timestamp BETWEEN u.start_ts - ? AND u.end_ts + ?
           GROUP BY ALL ORDER BY 1, 2""",
        [CONTEXT_S, CONTEXT_S],
    ).fetchall()
    out: dict[str, list] = defaultdict(list)
    for mid, minute, p in res:
        if p is not None:
            out[mid].append((int(minute), float(p)))
    return out


def downsample(points: list[tuple[int, float]], n: int = PATH_POINTS) -> list[list[float]]:
    """Keep at most n points: bucket the 1-minute points and keep the last price in each bucket
    (the price level at the end of the bucket; closes are what a reader compares with a time)."""
    if len(points) <= n:
        return [[t, round(p, 4)] for t, p in points]
    span = points[-1][0] - points[0][0]
    step = max(60, -(-span // n // 60) * 60)
    last: dict[int, tuple[int, float]] = {}
    for t, p in points:
        last[(t - points[0][0]) // step] = (t, p)
    return [[t, round(p, 4)] for _, (t, p) in sorted(last.items())]


def _top_wallets(con) -> dict[str, list[dict]]:
    res = con.execute(
        f"""WITH t AS (
              SELECT u.move_id, t.maker, t.taker, t.usd_amount,
                     CASE WHEN (t.taker_direction = 'BUY') = (t.nonusdc_side = 'token1')
                          THEN t.token_amount ELSE -t.token_amount END AS taker_yes
              FROM u JOIN trades_by_market t ON t.market_id = u.market_id
                AND (t.timestamp, t.block_number, t.log_index)
                    >= (u.start_ts, u.start_block, u.start_log)
                AND t.timestamp <= u.end_ts),
            tot AS (SELECT move_id, sum(usd_amount) AS total FROM t GROUP BY 1),
            sides AS (
              SELECT move_id, taker AS wallet, usd_amount, taker_yes AS yes FROM t
              UNION ALL
              SELECT move_id, maker, usd_amount, -taker_yes FROM t WHERE maker <> taker),
            agg AS (SELECT move_id, wallet, sum(usd_amount) AS usd_volume, count(*) AS n_trades,
                           sum(yes) AS net_yes_tokens FROM sides GROUP BY 1, 2),
            ranked AS (SELECT *, row_number() OVER (PARTITION BY move_id
                                 ORDER BY usd_volume DESC, wallet) AS rk FROM agg)
            SELECT r.move_id, r.wallet, r.usd_volume, r.n_trades, r.net_yes_tokens,
                   r.usd_volume / nullif(tot.total, 0) AS share
            FROM ranked r JOIN tot USING (move_id) WHERE rk <= {TOP_WALLETS}
            ORDER BY 1, rk"""
    ).fetchall()
    out: dict[str, list] = defaultdict(list)
    for mid, w, usd, n, net, share in res:
        out[mid].append({"wallet": w, "usd_volume": float(usd), "n_trades": int(n),
                         "net_yes_tokens": float(net), "share": float(share or 0)})
    return out


def _wallet_info(con, wallets_by_win: dict[str, set[str]]) -> dict[tuple[str, str], dict]:
    """Trader scores for the period that equals the move's window, plus wash share."""
    con.execute("CREATE OR REPLACE TEMP TABLE w (wallet VARCHAR, win VARCHAR)")
    con.executemany("INSERT INTO w VALUES (?,?)",
                    [(a, win) for win, s in wallets_by_win.items() for a in s])
    res = con.execute(
        f"""SELECT w.wallet, w.win, s.n_orders, s.edge_6h, s.edge_6h_lo, s.edge_6h_hi, s.q_value,
                   s.anom_pct, s.reasons, ww.wash_share, ww.cluster_id
            FROM w LEFT JOIN {_src(config.table_path("wallet_scores"))} s
                   ON s.wallet = w.wallet AND s.period = w.win
                 LEFT JOIN {_src(config.table_path("wallet_wash"))} ww ON ww.wallet = w.wallet"""
    ).fetchall()
    keys = ("n_orders", "edge", "edge_lo", "edge_hi", "q_value", "anomaly_pct", "reasons",
            "wash_share", "cluster_id")
    return {(w, win): dict(zip(keys, rest, strict=True)) for w, win, *rest in res}


def _pre_orders(con) -> dict[str, list[dict]]:
    res = con.execute(
        f"""WITH o AS (
              SELECT u.move_id, s.ts, s.block_number, s.log_index, s.taker, s.usd, s.price,
                     s.score_a, s.prob_b, s.reasons, u.start_ts,
                     row_number() OVER (PARTITION BY u.move_id
                         ORDER BY s.prob_b DESC, s.usd DESC, s.block_number, s.log_index) AS rk
              FROM u JOIN {_src(config.table_path("trade_scores"))} s
                ON s.market_id = u.market_id AND s.direction = u.dir
               AND s.ts >= u.start_ts - {PRE_WINDOW_S} AND s.ts <= u.start_ts
               AND s.block_number * {1 << LOG_SHIFT} + s.log_index < u.start_key)
            SELECT * EXCLUDE (rk) FROM o WHERE rk <= {TOP_ORDERS} ORDER BY move_id, rk"""
    ).fetchall()
    out: dict[str, list] = defaultdict(list)
    for mid, ts, blk, li, taker, usd, price, sa, pb, reasons, start_ts in res:
        out[mid].append({
            "id": f"order:{blk}:{li}", "ts": int(ts), "block": int(blk), "log_index": int(li),
            "taker": taker, "usd": round(float(usd), 2), "price": round(float(price), 4),
            "score_a": round(float(sa), 4), "prob_b": round(float(pb), 4),
            "reasons": list(reasons or []), "minutes_before": round((start_ts - ts) / 60, 2)})
    return out


def _related(con) -> dict[str, list[dict]]:
    res = con.execute(
        f"""WITH ev AS (
              SELECT mv.*, m.event_id, m.question FROM {_src(config.table_path("moves"))} mv
              JOIN markets m ON m.id = mv.market_id WHERE m.event_id IS NOT NULL)
            SELECT a.move_id, b.move_id, b.market_id, b.question, b.direction, b.kind,
                   b.start_ts, b.delta_pp, b.usd_volume,
                   row_number() OVER (PARTITION BY a.move_id
                                      ORDER BY abs(b.delta_pp) DESC, b.move_id) AS rk
            FROM ev a JOIN ev b ON a.event_id = b.event_id AND a.move_id <> b.move_id
              AND b.start_ts BETWEEN a.start_ts - {CONTEXT_S} AND a.start_ts + {CONTEXT_S}
            WHERE a.move_id IN (SELECT move_id FROM u)"""
    ).fetchall()
    out: dict[str, list] = defaultdict(list)
    for mid, bid, bmk, q, d, kind, bts, dpp, usd, rk in res:
        if rk <= TOP_RELATED:
            out[mid].append({"id": f"move:{bid}", "market_id": bmk, "question": q,
                             "direction": d, "kind": kind, "start_ts": int(bts),
                             "delta_pp": round(float(dpp), 2), "usd_volume": round(usd, 2)})
    for v in out.values():
        v.sort(key=lambda r: r["start_ts"])
    return out


def build_base_packs(max_reverted: int | None = None, limit: int | None = None,
                     log=print) -> list[dict]:
    """The evidence packs without news. `limit` keeps the N largest moves (dev runs)."""
    t0 = time.time()
    con = duckdb.connect(str(config.warehouse_path()), read_only=True)
    moves = select_universe(con, max_reverted)
    if limit:
        moves = moves[:limit]
    log(f"universe: {len(moves)} moves "
        f"({sum(m['kind'] == 'information' for m in moves)} information)")
    _load_universe_table(con, moves)
    paths = _price_paths(con)
    log(f"price paths {time.time() - t0:.0f}s")
    wallets = _top_wallets(con)
    log(f"top wallets {time.time() - t0:.0f}s")
    by_win: dict[str, set[str]] = defaultdict(set)
    win_of = {m["move_id"]: m["window"] for m in moves}
    for mid, ws in wallets.items():
        for w in ws:
            by_win[win_of[mid]].add(w["wallet"])
    info = _wallet_info(con, by_win)
    log(f"wallet scores {time.time() - t0:.0f}s")
    orders = _pre_orders(con)
    log(f"pre-move orders {time.time() - t0:.0f}s")
    related = _related(con)
    mw = {r[0]: r[1] for r in con.execute(
        f"SELECT market_id, wash_share FROM {_src(config.table_path('market_wash'))}").fetchall()}
    con.close()
    packs = []
    for m in moves:
        mid = m["move_id"]
        wl = []
        for w in wallets.get(mid, []):
            extra = info.get((w["wallet"], m["window"]), {})
            wl.append({"id": f"wallet:{w['wallet']}", "wallet": w["wallet"],
                       "usd_volume": round(w["usd_volume"], 2), "n_trades": w["n_trades"],
                       "net_yes_tokens": round(w["net_yes_tokens"], 2), "share": _num(w["share"]),
                       "n_orders": extra.get("n_orders"), "edge": _num(extra.get("edge")),
                       "edge_lo": _num(extra.get("edge_lo")), "edge_hi": _num(extra.get("edge_hi")),
                       "q_value": _num(extra.get("q_value")),
                       "anomaly_pct": _num(extra.get("anomaly_pct")),
                       "reasons": list(extra.get("reasons") or []),
                       "wash_share": _num(extra.get("wash_share")),
                       "cluster_id": extra.get("cluster_id")})
        packs.append({
            "schema": SCHEMA,
            "move_id": mid,
            "move": {
                "id": f"move:{mid}", "market_id": m["market_id"], "question": m["question"],
                "event_title": m["event_title"], "window": m["window"], "kind": m["kind"],
                "match_start_ts": match_start(m.get("event_slug"), m.get("end_date")),
                "direction": m["direction"], "start_ts": m["start_ts"], "end_ts": m["end_ts"],
                "p_before": m["p_before"], "p_end": m["p_end"],
                "delta_pp": m["delta_pp"], "z": m["z"], "horizon_min": m["horizon_min"],
                "usd_volume": m["usd_volume"], "n_trades": m["n_trades"],
                "n_wallets": m["n_wallets"], "p_1h": m["p_1h"], "p_6h": m["p_6h"],
                "p_6h_observed": bool(m["p_6h_observed"]), "retained": m["retained"],
                "market_wash_share": _num(mw.get(m["market_id"]))},
            "start_trade": {"id": f"trade:{m['start_block']}:{m['start_log_index']}",
                            "ts": m["start_ts"], "block": m["start_block"],
                            "log_index": m["start_log_index"], "method": m["start_method"]},
            "price_path": downsample(paths.get(mid, [])),
            "wallets": wl,
            "orders": orders.get(mid, []),
            "related_moves": related.get(mid, []),
        })
    log(f"packs built: {len(packs)} in {time.time() - t0:.0f}s")
    return packs


def _num(v):
    if v is None:
        return None
    try:
        f = float(v)
    except (TypeError, ValueError):
        return v
    return None if f != f else round(f, 6)


def write_base_packs(packs: list[dict], path=None) -> str:
    """One JSON object per line; moves are read back one at a time or all at once."""
    p = path or (config.explain_dir() / "packs_base.jsonl")
    p.parent.mkdir(parents=True, exist_ok=True)
    tmp = p.with_suffix(".tmp")
    with open(tmp, "w") as f:
        for pk in packs:
            f.write(json.dumps(pk, separators=(",", ":")) + "\n")
    tmp.replace(p)
    return str(p)


def read_base_packs(path=None) -> list[dict]:
    p = path or (config.explain_dir() / "packs_base.jsonl")
    with open(p) as f:
        return [json.loads(line) for line in f]
