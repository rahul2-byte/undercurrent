"""Would the detectors work on live data? `undercurrent eval-live` measures it on a replay.

What: replays the warehouse through the live engine and writes `data/derived/eval/live_eval.json`
with: parity with the batch outputs (moves, order features and scores, wash-like USD), what a
live user would have seen (delays, withdrawals, alerts per day), speed and memory, a test that
later trades change no earlier alert, and a kill-and-resume test. The replay runs twice: with
`chain` metadata (market end dates unknown, as live) and with `warehouse` metadata (end dates
known, as the batch job); the alerts of the two are compared.

Why this way: the batch jobs are the reference, so every difference is measured against them and
given a cause. For each move found by one side only, the detector is run again on the market's
trades as they were at the time, which tells "only visible with later data" from a live miss.

Steps can be run one at a time (`--only parity,stats`); each adds its part to the same file.
"""

from __future__ import annotations

import json
import os
import shutil
import signal
import sqlite3
import subprocess
import sys
import time
from datetime import UTC, datetime

import duckdb
import numpy as np
import pyarrow as pa
import pyarrow.compute as pc
import pyarrow.parquet as pq

from undercurrent import config
from undercurrent.live.engine import EngineConfig
from undercurrent.live.engine_run import parse_time, run_replay
from undercurrent.live.engine_warm import order_threshold
from undercurrent.live.types import TradeBatch
from undercurrent.moves import core as moves_core
from undercurrent.moves.run import load_trades, make_chunks, open_reader
from undercurrent.trades import stages
from undercurrent.trades.core import FEATURES_B
from undercurrent.wash import core as wash_core
from undercurrent.wash import run as wash_run

STEPS = ("run", "parity", "stats", "speed", "later", "crash")
RUN = "eval-main"  # chain metadata: what the live-like numbers come from
WAREHOUSE_RUN = "eval-warehouse"
HOUR, DAY = 3600, 86_400
SAMPLE_MARKETS = 200  # markets whose order features are recomputed by the batch code
LIVE_FILLS_PER_BLOCK = 80  # upper end of the live chain samples (decision 0011)


def _log(msg: str) -> None:
    print(msg, flush=True)


def _quantiles(x) -> dict:
    x = np.asarray(x, np.float64)
    if not len(x):
        return {"n": 0}
    q = np.quantile(x, [0.5, 0.9, 0.99])
    return {"n": len(x), "median": round(float(q[0]), 1), "p90": round(float(q[1]), 1),
            "p99": round(float(q[2]), 1), "max": round(float(x.max()), 1)}


def _count(values) -> dict:
    out: dict[str, int] = {}
    for v in values:
        out[v] = out.get(v, 0) + 1
    return dict(sorted(out.items()))


def _alerts(run: str) -> list[dict]:
    con = sqlite3.connect(config.live_dir() / run / "live.db")
    cur = con.execute("SELECT * FROM alerts ORDER BY created_ts, id")
    cols = [d[0] for d in cur.description]
    rows = [dict(zip(cols, r, strict=True)) for r in cur.fetchall()]
    con.close()
    for r in rows:
        r["payload"] = json.loads(r["payload"])
    return rows


# --- moves ------------------------------------------------------------------------------------

def _overlap(a: dict, b: dict) -> bool:
    return (a["market_id"] == b["market_id"] and a["direction"] == b["direction"]
            and a["start_ts"] <= b["end_ts"] + 300 and b["start_ts"] <= a["end_ts"] + 300)


def match_moves(batch: list[dict], live: list[dict]) -> list[tuple[int, int, str]]:
    """One-to-one pairs (batch index, live index, "exact" or "overlap"): the same start trade
    first, then the longest overlap in the same market and direction."""
    pairs, used_b, used_l = [], set(), set()
    key = lambda m: (m["market_id"], m["direction"], m["start_block"], m["start_log_index"])  # noqa: E731
    by_key = {key(m): j for j, m in enumerate(live)}
    for i, b in enumerate(batch):
        j = by_key.get(key(b))
        if j is not None and j not in used_l:
            pairs.append((i, j, "exact"))
            used_b.add(i)
            used_l.add(j)
    by_market: dict[str, list[int]] = {}
    for j, m in enumerate(live):
        by_market.setdefault(m["market_id"], []).append(j)
    cands = []
    for i, b in enumerate(batch):
        if i in used_b:
            continue
        for j in by_market.get(b["market_id"], []):
            if j not in used_l and _overlap(b, live[j]):
                shared = min(b["end_ts"], live[j]["end_ts"]) - max(b["start_ts"],
                                                                   live[j]["start_ts"])
                cands.append((-shared, i, j))
    for _, i, j in sorted(cands):
        if i not in used_b and j not in used_l:
            pairs.append((i, j, "overlap"))
            used_b.add(i)
            used_l.add(j)
    return pairs


class _Series:
    """A market's trades as the batch job reads them, and the detector run on a prefix."""

    def __init__(self, con) -> None:
        self.con, self.cache = con, {}
        self.end_dates: dict[str, int | None] = {}

    def trades(self, mid: str) -> moves_core.Trades | None:
        if mid not in self.cache:
            got = load_trades(self.con, [{"market_id": mid, "win": "recent_2026"}])
            self.cache[mid] = got.get(0)
            self.end_dates[mid] = self.con.execute(
                "SELECT epoch(end_date)::BIGINT FROM markets WHERE id = ?", [mid]).fetchall()[0][0]
        return self.cache[mid]

    def detect(self, mid: str, upto: int | None = None) -> list[dict]:
        tr = self.trades(mid)
        if tr is None:
            return []
        if upto is not None:
            tr = tr.slice(0, int(np.searchsorted(tr.ts, upto)))
        out = moves_core.detect(tr, moves_core.MoveParams(), self.end_dates[mid])
        return [{**m, "market_id": mid} for m in out]

    def seen(self, mid: str, upto: int) -> tuple[int, float]:
        tr = self.trades(mid)
        n = int(np.searchsorted(tr.ts, upto))
        return n, float(tr.usd[:n].sum())

    def first_visible(self, move: dict, step: int = 120, after: int = 3 * HOUR) -> int | None:
        """The first time at which the detector, on the data until then, shows this move."""
        for t in range(move["start_ts"] // 60 * 60 + 60, move["end_ts"] + after + step, step):
            if any(_overlap(m, move) for m in self.detect(move["market_id"], t)):
                return t
        return None


def moves_parity(run: str, start: int, end: int) -> dict:
    cols = ["market_id", "direction", "kind", "start_ts", "start_block", "start_log_index",
            "end_ts", "delta_pp"]
    batch = [m for m in pq.read_table(config.moves_path(), columns=cols + ["window"]).to_pylist()
             if start <= m["start_ts"] < end]
    alerts = [a for a in _alerts(run) if a["type"] == "move"]
    every = [{**a["payload"], "status": a["status"], "created_ts": a["created_ts"]}
             for a in alerts]
    live = [m for m in every if m["status"] != "withdrawn" and start <= m["start_ts"] < end]
    pairs = match_moves(batch, live)
    got_b, got_l = {i for i, _, _ in pairs}, {j for _, j, _ in pairs}
    final = [(batch[i], live[j]) for i, j, _ in pairs if live[j]["status"] == "final"]

    con = open_reader("1GB")
    series = _Series(con)
    batch_only, missed = [], []
    for i, b in enumerate(batch):
        if i in got_b:
            continue
        mid = b["market_id"]
        near = [m for m in every if _overlap(b, m)]
        if any(m["status"] != "withdrawn" and m["start_ts"] < start for m in near):
            why = "live raised it with a start before the replayed period"
        elif any(m["status"] != "withdrawn" for m in near):
            why = "live keeps it as one move with a neighbouring one"
        elif near:
            why = "live alerted it, then withdrew it"
        else:
            n, usd = series.seen(mid, min(b["end_ts"] + 3 * HOUR, end))
            if n < 200 or usd < 10_000:
                why = "market below the trade or USD minimum at the time (batch uses totals)"
            else:
                seen_at = series.first_visible(b)
                if seen_at is None:
                    why = "not visible on the data until 3 hours after the move: needs later data"
                elif seen_at >= end:
                    why = "visible only after the replay ended"
                else:
                    why = "visible at the time but not alerted"
                    missed.append({"market_id": mid, "start_ts": b["start_ts"],
                                   "visible_at": seen_at})
        batch_only.append(why)

    live_only = []
    for j, m in enumerate(live):
        if j in got_l:
            continue
        full = [x for x in series.detect(m["market_id"]) if _overlap(x, m)]
        if any(x["start_ts"] < start for x in full):
            why = "batch starts it before the replayed period"
        elif full and any(start <= x["start_ts"] < end for x in full):
            why = "batch keeps it as one move with a neighbouring one"
        elif full:
            why = "batch starts it after the replayed period"
        elif m["end_ts"] + 6 * HOUR > end:
            why = "not in batch with later data; still pending when the replay ended"
        else:
            why = "not in batch: later data removes it (peak, pre-move level or settlement)"
        live_only.append(why)
    con.close()

    offsets = [live[j]["start_ts"] - batch[i]["start_ts"] for i, j, how in pairs
               if how == "overlap"]
    below = sum(w.startswith("market below") for w in batch_only)
    return {
        "compared": "batch moves starting in the replayed days (all of them, in any market) with "
                    "live move alerts not withdrawn by the end",
        "live_withdrawn_alerts_left_out": sum(m["status"] == "withdrawn" for m in every),
        "batch_recall_leaving_out_markets_below_minimum":
            round(len(pairs) / max(len(batch) - below, 1), 4),
        "batch_moves": len(batch), "live_moves": len(live),
        "matched": len(pairs), "matched_same_start_trade": sum(p[2] == "exact" for p in pairs),
        "batch_recall": round(len(pairs) / max(len(batch), 1), 4),
        "live_precision": round(len(pairs) / max(len(live), 1), 4),
        "start_offset_s_of_other_matches": _quantiles(np.abs(offsets)),
        "final_matched": len(final),
        "kind_agreement": round(float(np.mean([b["kind"] == m["kind"] for b, m in final])), 4)
        if final else None,
        "kind_batch_vs_live": _count(f"{b['kind']} -> {m['kind']}" for b, m in final
                                     if b["kind"] != m["kind"]),
        "abs_delta_pp_difference": _quantiles(
            [abs(batch[i]["delta_pp"] - live[j]["delta_pp"]) for i, j, _ in pairs]),
        "batch_only": _count(batch_only), "live_only": _count(live_only),
        "visible_but_missed_examples": missed[:10],
    }


# --- orders -----------------------------------------------------------------------------------

def _record_glob(run: str) -> str:
    return str(config.live_dir() / run / "record" / "orders-*.parquet")


def scores_parity(run: str, start: int, end: int) -> dict:
    con = duckdb.connect()
    con.execute("SET memory_limit = '1500MB'")
    spill = config.live_dir() / run / "eval_work" / "spill"
    spill.mkdir(parents=True, exist_ok=True)
    con.execute(f"SET temp_directory = '{spill}'")
    con.execute(f"ATTACH '{config.warehouse_path()}' AS w (READ_ONLY)")
    con.execute(f"""CREATE TEMP TABLE live AS SELECT market_id, block AS block_number, log_index,
        ts, usd, vwap, score_a, prob_b, reasons FROM read_parquet('{_record_glob(run)}')""")
    con.execute(f"""CREATE TEMP TABLE batch AS SELECT market_id, block_number, log_index, ts, usd,
        price, score_a, prob_b, reasons FROM read_parquet('{config.trade_scores_path()}')
        WHERE ts >= {start} AND ts < {end}""")
    key = "USING (market_id, block_number, log_index)"
    one = lambda sql: con.execute(sql).fetchall()[0]  # noqa: E731
    n_live, n_batch = one("SELECT count(*) FROM live")[0], one("SELECT count(*) FROM batch")[0]
    n, a_exact, a_max, b_exact, b_max, reasons, usd_max = one(f"""
        SELECT count(*), avg((abs(l.score_a - b.score_a) <= 1e-6)::INT),
               max(abs(l.score_a - b.score_a)), avg((abs(l.prob_b - b.prob_b) <= 1e-6)::INT),
               max(abs(l.prob_b - b.prob_b)), avg((l.reasons = b.reasons)::INT),
               max(abs(l.usd - b.usd) / greatest(b.usd, 1))
        FROM live l JOIN batch b {key}""")
    live_only = one(f"SELECT count(*) FROM live l ANTI JOIN batch b {key}")[0]
    # Why is a batch order not scored live? Eligibility on what had been seen at its own block.
    below = one(f"""
        WITH gone AS (SELECT market_id, block_number, log_index FROM batch ANTI JOIN live {key}),
        cum AS (
          SELECT market_id, block_number,
                 sum(count(*)) OVER w AS n, sum(sum(usd_amount)) OVER w AS usd
          FROM w.trades_by_market
          WHERE "window" = 'recent_2026' AND market_id IN (SELECT DISTINCT market_id FROM gone)
          GROUP BY market_id, block_number
          WINDOW w AS (PARTITION BY market_id ORDER BY block_number))
        SELECT count(*), count(*) FILTER (WHERE c.n < 200 OR c.usd < 10000)
        FROM gone g ASOF JOIN cum c
          ON g.market_id = c.market_id AND g.block_number >= c.block_number""")
    con.close()
    return {
        "batch_orders": n_batch, "live_scored_orders": n_live, "joined": n,
        "share_of_batch_scored_live": round(n / max(n_batch, 1), 4),
        "score_a_share_within_1e6": round(a_exact, 6), "score_a_max_abs_diff": float(a_max),
        "prob_b_share_within_1e6": round(b_exact, 6), "prob_b_max_abs_diff": float(b_max),
        "reasons_identical_share": round(reasons, 6), "usd_max_rel_diff": float(usd_max),
        "live_only": live_only, "batch_only": below[0],
        "batch_only_market_below_minimum_when_the_order_arrived": below[1],
    }


def features_parity(run: str, start: int, end: int, n_markets: int = SAMPLE_MARKETS) -> dict:
    """Recompute the batch features of a sample of markets and compare them one by one."""
    work = config.live_dir() / run / "eval_work" / "features"
    shutil.rmtree(work, ignore_errors=True)
    (work / "spill").mkdir(parents=True)
    live = duckdb.sql(f"""
        SELECT * FROM read_parquet('{_record_glob(run)}') WHERE market_id IN (
          SELECT DISTINCT market_id FROM read_parquet('{_record_glob(run)}')
          ORDER BY hash(market_id), market_id LIMIT {n_markets})""").to_arrow_table()
    ids = sorted(set(live.column("market_id").to_pylist()))
    con = open_reader("1GB")
    con.register("ids", pa.table({"id": pa.array(ids)}))
    pairs = [{"market_id": r[0], "win": "recent_2026", "n": r[1]} for r in con.execute(
        'SELECT market_id, count(*) FROM trades_by_market SEMI JOIN ids ON ids.id = market_id '
        'WHERE "window" = \'recent_2026\' GROUP BY 1 ORDER BY 1').fetchall()]
    con.close()
    n_buckets = 16
    for b in range(n_buckets):
        stages.wallet_bucket((b, n_buckets, str(work), str(work / "spill"), ids))
        if b % 4 == 3:
            _log(f"  batch wallet history {b + 1}/{n_buckets}")
    for k, chunk in enumerate(make_chunks(pairs, 2_000_000)):
        stages.market_chunk((k, chunk, str(work), str(work / "spill"), str(config.moves_path()),
                             stages.Splits()))
        stages.assemble_chunk((k, str(work), str(work / "spill")))
    ref = pq.read_table(sorted(work.glob("features-*.parquet")),
                        columns=["market_id", "block", "first_log", *FEATURES_B])
    ref = ref.rename_columns(["market_id", "block", "log_index", *[f"b_{c}" for c in FEATURES_B]])
    con = duckdb.connect()
    con.register("l", live)
    con.register("r", ref)
    t = con.sql("SELECT * FROM l JOIN r USING (market_id, block, log_index)").to_arrow_table()
    con.close()
    out = {"sample_markets": len(ids), "orders_compared": t.num_rows,
           "live_orders_of_sample": live.num_rows, "features": {}}
    for name in FEATURES_B:
        a = t.column(name).to_numpy(zero_copy_only=False).astype(np.float64)
        b = t.column(f"b_{name}").to_numpy(zero_copy_only=False).astype(np.float64)
        both = ~np.isnan(a) & ~np.isnan(b)
        diff = np.abs(a[both] - b[both])
        out["features"][name] = {
            "exact_share": round(float(np.mean((a == b) | (np.isnan(a) & np.isnan(b)))), 6),
            "max_abs_diff": float(diff.max()) if len(diff) else 0.0,
            "defined_on_one_side_only": int(np.sum(np.isnan(a) != np.isnan(b))),
        }
    shutil.rmtree(work, ignore_errors=True)
    return out


# --- wash -------------------------------------------------------------------------------------

def wash_parity(run: str, start: int, end: int) -> dict:
    live = duckdb.sql(f"""
        SELECT market_id, sum(wash_usd) AS wash, sum(usd) AS usd
        FROM read_parquet('{config.live_dir() / run / "record" / "wash_days.parquet"}')
        GROUP BY market_id""").fetchall()
    live_wash = {m: w for m, w, _ in live}
    con = open_reader("1GB", spill=config.live_dir() / run / "eval_work" / "spill")
    con.register("ids", pa.table({"id": pa.array(sorted(live_wash))}))
    pairs = [{"market_id": r[0], "n": r[1]} for r in con.execute(
        "SELECT market_id, sum(n_trades)::BIGINT FROM market_stats SEMI JOIN ids "
        "ON ids.id = market_id GROUP BY 1 ORDER BY 1").fetchall()]
    batch_days: dict[str, float] = {}
    batch_full: dict[str, float] = {}
    total_usd = 0.0
    chunks = make_chunks(pairs, 2_000_000)
    for c, chunk in enumerate(chunks):
        f = wash_run.load_fills(con, chunk)
        res = wash_core.detect(f, wash_core.WashParams())
        w = (res["self_frac"] + res["rt_frac"] + res["ring_frac"]) * f.usd
        inside = (f.ts >= start) & (f.ts < end)
        total_usd += float(f.usd[inside].sum())
        days = np.bincount(f.k, weights=np.where(inside, w, 0.0), minlength=len(chunk))
        full = np.bincount(f.k, weights=w, minlength=len(chunk))
        for i, p in enumerate(chunk):
            batch_days[p["market_id"]] = float(days[i])
            batch_full[p["market_id"]] = float(full[i])
        _log(f"  batch wash chunk {c + 1}/{len(chunks)}")
    con.close()
    written = dict(duckdb.sql(f"""
        SELECT market_id, sum(self_usd + round_trip_usd + ring_usd)
        FROM read_parquet('{config.wash_path("market_wash")}') GROUP BY 1""").fetchall())
    ids = sorted(batch_days)
    a = np.array([live_wash.get(i, 0.0) for i in ids])
    b = np.array([batch_days[i] for i in ids])
    check = np.abs(np.array([batch_full[i] - written.get(i, 0.0) for i in ids]))
    return {
        "markets": len(ids), "usd_on_replayed_days": round(total_usd),
        "batch_wash_usd": round(float(b.sum())), "live_wash_usd": round(float(a.sum())),
        "share_of_batch_wash_also_flagged_live": round(float(np.minimum(a, b).sum() / b.sum()), 4)
        if b.sum() else None,
        "live_wash_not_in_batch_usd": round(float(np.maximum(a - b, 0).sum())),
        "markets_flagged_by_batch": int((b > 0).sum()), "markets_flagged_by_live":
            int((a > 0).sum()), "markets_flagged_by_both": int(((a > 0) & (b > 0)).sum()),
        "markets_within_1_usd": round(float(np.mean(np.abs(a - b) <= 1)), 6),
        "recomputed_batch_vs_market_wash_max_abs_diff_usd": round(float(check.max()), 4),
    }


# --- what live would have seen ------------------------------------------------------------------

def alert_stats(run: str, start: int, end: int) -> dict:
    alerts = _alerts(run)
    moves = [a for a in alerts if a["type"] == "move"]
    kept = [a for a in moves if a["status"] != "withdrawn"]
    history = lambda a: [h[1] for h in a["payload"]["history"]]  # noqa: E731
    changed = [a for a in moves if len({h for h in history(a)
                                        if h.startswith("kind:") and h != "kind:pending"}) > 1]
    per_day: dict[str, dict[str, int]] = {}
    for a in alerts:
        day = datetime.fromtimestamp(a["created_ts"] - 1, UTC).strftime("%Y-%m-%d")
        d = per_day.setdefault(day, {})
        d[a["type"]] = d.get(a["type"], 0) + 1
    by_type = lambda t: [a for a in alerts if a["type"] == t]  # noqa: E731
    final = [a for a in kept if a["status"] == "final"]
    return {
        "alerts_total": {t: len(by_type(t)) for t in ("move", "order", "wash")},
        "alerts_per_day": dict(sorted(per_day.items())),
        "move_detection_delay_s": _quantiles([a["payload"]["detection_delay_s"] for a in moves]),
        "move_delay_to_the_start_shown_in_the_end_s": _quantiles(
            [a["payload"]["start_since_ts"] - a["payload"]["start_ts"] for a in kept]),
        "move_delay_s_by_final_kind": {
            k: _quantiles([a["payload"]["detection_delay_s"] for a in final
                           if a["payload"]["kind"] == k])
            for k in ("information", "reverted", "resolution")},
        "order_alert_delay_s": _quantiles(
            [a["created_ts"] - a["event_ts"] for a in by_type("order")]),
        "wash_alert_delay_s": _quantiles(
            [a["created_ts"] - a["event_ts"] for a in by_type("wash")]),
        "move_alerts_withdrawn": len(moves) - len(kept),
        "move_withdrawal_reasons": _count(
            next(h for h in reversed(history(a)) if h.startswith("withdrawn"))
            for a in moves if a["status"] == "withdrawn"),
        "wash_alerts_withdrawn": sum(a["status"] == "withdrawn" for a in by_type("wash")),
        "move_alerts_whose_kind_changed_after_being_set": len(changed),
        "move_alerts_joined_to_a_later_swing": sum(
            bool(a["payload"].get("restarted")) for a in moves),
        "move_alerts_updated_after_creation": sum(
            a["updated_ts"] > a["created_ts"] for a in moves),
        "move_alerts_final": len(final),
        "move_alerts_still_pending": sum(a["status"] == "open" for a in kept),
        "move_alerts_reopened_after_a_kind_was_set": sum(
            "kind:pending" in history(a) for a in moves),
        "alerts_held_for_a_name": sum("detected_ts" in a["payload"] for a in alerts),
        "final_kind": _count(a["payload"]["kind"] for a in final),
        "final_kind_share": {k: round(v / max(len(final), 1), 4) for k, v in _count(
            a["payload"]["kind"] for a in final).items()},
        "order_threshold": order_threshold(config.trade_scores_path(), start),
    }


def mode_difference(chain: str, warehouse: str) -> dict:
    """What knowing the end dates changes: the two runs' alerts, matched by id."""
    c, w = ({a["id"]: a for a in _alerts(run)} for run in (chain, warehouse))
    both = [i for i in c if i in w]
    final = [(w[i]["payload"]["kind"], c[i]["payload"]["kind"]) for i in both
             if c[i]["type"] == "move" and c[i]["status"] == w[i]["status"] == "final"]
    return {
        "alerts_in_both": len(both), "only_in_chain_run": len(c) - len(both),
        "only_in_warehouse_run": len(w) - len(both),
        "status_differs": sum(c[i]["status"] != w[i]["status"] for i in both),
        "final_moves_in_both": len(final),
        "kind_warehouse_vs_chain": _count(f"{a} -> {b}" for a, b in final if a != b),
    }


# --- speed --------------------------------------------------------------------------------------

def speed(run: str, start: int, end: int) -> dict:
    summary = json.loads((config.live_dir() / run / "summary.json").read_text())
    con = open_reader("1GB")
    fills, first, last, t0, t1 = con.execute(
        "SELECT count(*), min(block_number), max(block_number), min(timestamp), max(timestamp) "
        "FROM trades_by_market WHERE timestamp >= ? AND timestamp < ?", [start, end]).fetchall()[0]
    con.close()
    blocks_per_min = (last - first + 1) / ((t1 - t0) / 60)
    db = sqlite3.connect(config.live_dir() / run / "live.db")
    seconds = [r[0] for r in db.execute("SELECT processing_s FROM health")]
    db.close()
    rate = LIVE_FILLS_PER_BLOCK * blocks_per_min / 60
    scale = LIVE_FILLS_PER_BLOCK / (fills / (last - first + 1))
    days = (end - start) / DAY
    at_start, at_end = summary["sizes_at_start"], summary["sizes_at_end"]
    per_day = {k: round((at_end[k] - at_start[k]) / days)
               for k in ("wallets", "wallet_market_pairs", "markets", "skipped_markets")}
    # bytes: see engine_state (wallet row, pair), `Engine.memory` (market), a short string
    cost = {"wallets": 28, "wallet_market_pairs": 16, "markets": 600, "skipped_markets": 120}
    grown = sum(per_day[k] * cost[k] for k in per_day) / 2**20
    return {
        "fills": summary["fills"], "engine_seconds": summary["engine_s"],
        "wall_seconds": summary["wall_s"], "warm_start_seconds": summary["warm_start_s"],
        "fills_per_second": summary["fills_per_s"],
        "peak_rss_mb_warm_start": summary["peak_rss_mb_warm"],
        "peak_rss_mb_engine": summary["peak_rss_mb_engine"],
        "state_mb_at_end": summary["state_mb"], "sizes_at_start": at_start,
        "sizes_at_end": at_end, "new_per_day": per_day,
        "state_growth_mb_per_day_at_replay_rate": round(grown, 1),
        "state_growth_mb_per_day_at_live_rate_if_it_scales_with_fills": round(grown * scale, 1),
        "live_over_replay_fill_rate": round(scale, 2),
        "processing_seconds_per_event_minute": _quantiles(seconds),
        "blocks_per_minute": round(blocks_per_min, 2),
        "fills_per_block_in_dataset": round(fills / (last - first + 1), 1),
        "assumed_live_fills_per_block": LIVE_FILLS_PER_BLOCK,
        "live_fills_per_second": round(rate, 1),
        "speed_margin_over_live": round(summary["fills_per_s"] / rate, 1),
    }


# --- later trades change nothing earlier ----------------------------------------------------------

class Tamper:
    """A replay whose fills after `cut` are changed: a third dropped, the rest moved in price
    and size. Fills before `cut` are untouched."""

    def __init__(self, source, cut: int) -> None:
        self.source, self.cut, self.changed = source, cut, 0

    def batches(self, start_block=None):
        for b in self.source.batches(start_block):
            t = b.trades
            late = t.column("timestamp").to_numpy() >= self.cut
            if late.any():
                drop = late & (t.column("log_index").to_numpy() % 3 == 0)
                for name, fn in (("price", lambda v: 1 - v), ("yes_price", lambda v: 1 - v),
                                 ("usd_amount", lambda v: v * 9),
                                 ("token_amount", lambda v: v * 9)):
                    v = t.column(name).to_numpy()
                    t = t.set_column(t.schema.get_field_index(name), name,
                                     pa.array(np.where(late, fn(v), v)))
                t = t.filter(pc.invert(pa.array(drop)))
                self.changed += int(late.sum())
            yield TradeBatch(t, b.from_block, b.to_block, b.to_ts)


def later_trades(start: int, hours: int = 8, cut_hours: int = 5) -> dict:
    """Alerts raised before the cut must not depend on trades after it. This says nothing about
    hindsight in the metadata, the tuning or the choice of markets."""
    cut, end = start + cut_hours * HOUR + 420, start + hours * HOUR

    def run(name: str, tamper: bool):
        seen: dict = {}
        wrapped: list[Tamper] = []

        def snapshot(_):
            db = sqlite3.connect(config.live_dir() / name / "live.db")
            last = db.execute("SELECT last_ts FROM engine_state").fetchall()[0][0]
            if last < cut:
                seen["alerts"] = db.execute("SELECT * FROM alerts ORDER BY id").fetchall()
                seen["at"] = last
            db.close()

        def wrap(source):
            wrapped.append(Tamper(source, cut))
            return wrapped[0]

        run_replay(start, end, name, fresh=True, on_minute=snapshot,
                   wrap_source=wrap if tamper else None, log=lambda m: None)
        created = [(r["id"], r["created_ts"],  # later updates of an alert may differ
                    r["payload"].get("at_creation") or r["payload"].get("unusual_score"))
                   for r in _alerts(name) if r["created_ts"] < cut]
        return seen, created, wrapped[0].changed if wrapped else 0

    a, created_a, _ = run("eval-later-a", False)
    b, created_b, changed = run("eval-later-b", True)
    later_a = [r for r in _alerts("eval-later-a") if r["created_ts"] >= cut]
    later_b = [r for r in _alerts("eval-later-b") if r["created_ts"] >= cut]
    for name in ("eval-later-a", "eval-later-b"):
        shutil.rmtree(config.live_dir() / name, ignore_errors=True)
    return {
        "replayed_hours": hours, "cut_ts": cut, "fills_changed_after_cut": changed,
        "alerts_at_cut": len(a["alerts"]), "snapshot_ts": a["at"],
        "alerts_at_cut_identical": a["alerts"] == b["alerts"],
        "alerts_created_before_cut": len(created_a),
        "alerts_created_before_cut_identical": created_a == created_b,
        "alerts_after_cut_original_vs_tampered": [len(later_a), len(later_b)],
    }


# --- crash --------------------------------------------------------------------------------------

_CHILD = """
import sys
from undercurrent.live.engine_run import run_replay
from undercurrent.live.engine import EngineConfig
from undercurrent.live.engine_warm import order_threshold
from undercurrent import config
start, end = int(sys.argv[1]), int(sys.argv[2])
cfg = EngineConfig(checkpoint_every_s=7200)
cfg.order_threshold = order_threshold(config.trade_scores_path(), start)
run_replay(start, end, sys.argv[3], engine_config=cfg, fresh=True, log=lambda m: None)
"""


def crash(start: int, hours: int = 10, kill_after_hours: float = 6.5) -> dict:
    end = start + hours * HOUR

    def cfg() -> EngineConfig:
        c = EngineConfig(checkpoint_every_s=7200)
        c.order_threshold = order_threshold(config.trade_scores_path(), start)
        return c

    run_replay(start, end, "eval-crash-whole", engine_config=cfg(), fresh=True,
               log=lambda m: None)
    name = "eval-crash-killed"
    shutil.rmtree(config.live_dir() / name, ignore_errors=True)
    child = subprocess.Popen([sys.executable, "-c", _CHILD, str(start), str(end), name])
    killed_at = None
    db_path = config.live_dir() / name / "live.db"
    while child.poll() is None:
        time.sleep(0.5)
        try:
            db = sqlite3.connect(f"file:{db_path}?mode=ro", uri=True, timeout=5)
            last = db.execute("SELECT last_ts FROM engine_state").fetchall()
            db.close()
        except sqlite3.Error:
            continue
        if last and last[0][0] >= start + kill_after_hours * HOUR:
            os.kill(child.pid, signal.SIGKILL)
            killed_at = last[0][0]
    child.wait()
    if killed_at is None:
        raise RuntimeError("the child run ended before it could be killed")
    resumed = run_replay(start, end, name, engine_config=cfg(), log=lambda m: None)

    def rows(run: str):
        con = sqlite3.connect(config.live_dir() / run / "live.db")
        out = con.execute("SELECT * FROM alerts ORDER BY id").fetchall()
        con.close()
        trades = duckdb.sql(f"""
            SELECT count(*), count(DISTINCT (block_number, log_index)),
                   bit_xor(hash(block_number, log_index, maker, taker, usd_amount))
            FROM read_parquet('{config.live_dir() / run / "trades" / "*.parquet"}')""").fetchall()
        return out, trades[0]

    (a_alerts, a_trades), (b_alerts, b_trades) = rows("eval-crash-whole"), rows(name)
    for run in ("eval-crash-whole", name):
        shutil.rmtree(config.live_dir() / run, ignore_errors=True)
    return {
        "replayed_hours": hours, "killed_at_ts": killed_at, "resumed_from_checkpoint":
            resumed["resumed"], "alerts_uninterrupted": len(a_alerts),
        "alerts_after_kill_and_resume": len(b_alerts), "alerts_identical": a_alerts == b_alerts,
        "trades_identical": a_trades == b_trades, "trade_rows": a_trades[0],
    }


# --- all of it ------------------------------------------------------------------------------------

def eval_live(start: str, end: str, only: list[str] | None = None) -> dict:
    steps = only or list(STEPS)
    unknown = set(steps) - set(STEPS)
    if unknown:
        raise ValueError(f"unknown steps: {sorted(unknown)}")
    t_start, t_end = parse_time(start), parse_time(end)
    path = config.live_eval_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    result = json.loads(path.read_text()) if path.exists() else {}
    if result.get("period") not in (None, [start, end]):
        result = {}

    def save(**parts) -> None:
        result.update(parts, period=[start, end],
                      generated_at=datetime.now(UTC).isoformat(timespec="seconds"))
        tmp = path.with_suffix(".json.tmp")
        tmp.write_text(json.dumps(result, indent=2))
        tmp.replace(path)

    if "run" in steps:
        runs = {}
        for mode, name in (("chain", RUN), ("warehouse", WAREHOUSE_RUN)):
            _log(f"replay: {mode} metadata")
            runs[mode] = run_replay(t_start, t_end, name, fresh=True, record=True,
                                    metadata=mode, log=_log)
            save(run=runs)
    if "parity" in steps:
        parity = result.get("parity", {})
        for name, fn, run in (("moves_warehouse_mode", moves_parity, WAREHOUSE_RUN),
                              ("moves_chain_mode", moves_parity, RUN),
                              ("scores", scores_parity, RUN), ("features", features_parity, RUN),
                              ("wash", wash_parity, RUN)):
            _log(f"parity: {name}")
            parity[name] = fn(run, t_start, t_end)
            save(parity=parity)
            shutil.rmtree(config.live_dir() / run / "eval_work", ignore_errors=True)
    if "stats" in steps:
        save(alerts={"chain": alert_stats(RUN, t_start, t_end),
                     "warehouse": alert_stats(WAREHOUSE_RUN, t_start, t_end),
                     "difference": mode_difference(RUN, WAREHOUSE_RUN)})
    if "speed" in steps:
        save(speed=speed(RUN, t_start, t_end))
    if "later" in steps:
        _log("later-trades test")
        save(later_trades=later_trades(t_start))
    if "crash" in steps:
        _log("crash test")
        save(crash=crash(t_start))
    _log(f"wrote {path}")
    return result
