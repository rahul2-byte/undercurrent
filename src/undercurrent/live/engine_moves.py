"""Live price moves: run the batch move detector on each market's trailing trades.

What: once a minute, every market that traded is screened; where a new candidate appears,
`moves.core.detect` runs on the trades of the last 5 days, and its moves are matched to the
alerts already raised: a new move raises an alert, a bigger peak updates it, a move the detector
no longer supports is withdrawn. A move's kind is "pending" until 6 hours after it ends.

Why this way: there is one detector, `moves.core`, and it is not rewritten here. It is only asked
again as data arrives. The screen is the detector's own conditions, cheapest first (a price change
of 5 points with enough volume, then the candidate test), so the full detector runs only where it
can find something. 5 days covers the 3-day volatility window, its 6-hour grid and the move.
Kinds need the price 6 hours later, so claiming one earlier would be hindsight; a "resolution" is
checked again 30 hours after the end, because it depends on the market having stopped trading.
A judged (final) alert changes again only when the move goes on after the judgement, and a
withdrawn one comes back only shortly after or with a newer move: days later the detector can
show an old move differently just because its volatility history has slid out of the window.
"""

from __future__ import annotations

import heapq

import numpy as np

from undercurrent.live.engine_state import Market
from undercurrent.moves import core
from undercurrent.moves.core import MoveParams, Trades

TRAIL_S = 5 * 86_400  # trailing data given to the detector
SIGMA_REACH_S = 3 * 86_400 + 12 * 3600  # history a volatility scale needs
RECENT_S = 3 * 3600  # an unmatched move is news only if it ended this recently
KIND_AFTER_S = 6 * 3600
RECHECK_AFTER_S = 30 * 3600
CONFIRM_S = 1800  # the detector counts USD at the new level up to 30 minutes after the start
PAYLOAD_FIELDS = ("direction", "start_ts", "start_block", "start_log_index", "end_ts",
                  "p_before", "p_end", "delta_pp", "delta_logit", "z", "horizon_min",
                  "usd_volume", "n_trades", "n_wallets", "start_method")
RECORD_FIELDS = ("direction", "start_ts", "start_block", "start_log_index", "end_ts",
                 "group_start_ts", "group_end_ts")
NOTE = "A sustained price move. 'pending' means it is too early to say whether it held."


def _trades(v: np.ndarray) -> Trades:
    return Trades(v["ts"].astype(np.int64), v["block"].astype(np.int64),
                  *(np.ascontiguousarray(v[name]) for name in
                    ("log", "p", "usd", "tok", "wa", "wb")))


def _same_start(move: dict, rec: dict) -> bool:
    return (move["direction"] == rec["direction"] and move["start_block"] == rec["start_block"]
            and move["start_log_index"] == rec["start_log_index"])


def _same_move(move: dict, rec: dict, gap_s: int) -> bool:
    """The same start trade (the detector keeps one move per start), or the same direction and
    candidate windows that touch. Candidates depend on past data only, so later data can widen or
    join windows, moving the refined start and end so far that old and new [start, end] no
    longer meet."""
    return _same_start(move, rec) or (
        move["direction"] == rec["direction"]
        and move["group_start_ts"] <= rec["group_end_ts"] + gap_s
        and rec["group_start_ts"] <= move["group_end_ts"] + gap_s)


def _severity(delta_pp: float) -> int:
    return 1 if abs(delta_pp) < 10 else 2 if abs(delta_pp) < 20 else 3


class MoveTracker:
    def __init__(self, prm: MoveParams | None = None) -> None:
        self.prm = prm or MoveParams()
        self.records: dict[str, list[dict]] = {}
        self.due: list[tuple[int, int, str, str, int]] = []  # (time, seq, market, id, stage)
        self.seq = 0
        self.changed: dict[str, dict] = {}  # alerts to write, by id
        self.watch: dict[str, int] = {}  # markets with a candidate that is not a move yet
        self.detector_runs = 0

    # --- the detector -----------------------------------------------------------------------
    def eligible(self, m: Market) -> bool:
        """The batch job's universe rule, on what has been seen so far."""
        return m.n_fills >= self.prm.min_trades and m.usd >= self.prm.min_usd

    def screen(self, m: Market, cutoff: int) -> list[int]:
        """Times of the candidates at minutes not screened yet (before `cutoff`)."""
        prm = self.prm
        v = m.sorted_fills()
        hi = int(np.searchsorted(v["ts"], cutoff))
        first_min = m.screen_from // 60
        reach = (max(prm.horizons_min) + prm.max_gap_min + 1) * 60
        lo = int(np.searchsorted(v["ts"], first_min * 60 - reach))
        if hi <= lo or v["ts"][hi - 1] < m.screen_from:
            return []
        s = core.minute_series(_trades(v[lo:hi]))
        new = s.mm >= first_min
        if not any(core.horizon_changes(s, h, prm)[2][new].any() for h in prm.horizons_min):
            return []
        lo = int(np.searchsorted(v["ts"], cutoff - TRAIL_S))
        s = core.minute_series(_trades(v[lo:hi]))
        mm = s.mm[core.find_candidates(s, prm).i]
        return (mm[mm >= first_min] * 60).tolist()

    def detect(self, m: Market, cutoff: int) -> list[dict]:
        v = m.sorted_fills()
        lo, hi = np.searchsorted(v["ts"], [cutoff - TRAIL_S, cutoff])
        self.detector_runs += 1
        return core.detect(_trades(v[lo:hi]), self.prm, m.end_ts)

    # --- matching -------------------------------------------------------------------------
    def _same(self, move: dict, rec: dict) -> bool:
        return _same_move(move, rec, self.prm.merge_gap_min * 60)

    def step(self, m: Market, cutoff: int, now: int, silent: bool = False) -> None:
        """Run the detector if the market has a new candidate, or had one in the last 30 minutes
        that was no move yet: more volume at the new level can still confirm it."""
        new = [] if silent else self.screen(m, cutoff)
        watched = self.watch.get(m.mid, 0) >= cutoff
        if not (silent or new or watched):
            return
        moves = self.detect(m, cutoff)
        self.reconcile(m, moves, cutoff, now, silent)
        if any(not any(x["group_start_ts"] <= t < x["group_end_ts"] for x in moves) for t in new):
            self.watch[m.mid] = cutoff + CONFIRM_S

    def reconcile(self, m: Market, moves: list[dict], cutoff: int, now: int,
                  silent: bool = False) -> dict[str, dict]:
        """Match the detector's moves to the known ones. Returns {record id: move}."""
        recs = self.records.setdefault(m.mid, [])
        used: set[int] = set()
        matched: dict[str, dict] = {}
        live = [r for r in recs if r["status"] != "withdrawn"]
        for rec in sorted(live, key=lambda r: (r["created_ts"], r["id"])):
            cands = [i for i, mv in enumerate(moves) if i not in used and self._same(mv, rec)]
            if not cands:
                continue
            pick = max(cands, key=lambda i: (
                _same_start(moves[i], rec),
                min(moves[i]["end_ts"], rec["end_ts"])
                - max(moves[i]["start_ts"], rec["start_ts"])))
            used.add(pick)
            mv = moves[pick]
            if rec["status"] == "final" and mv["end_ts"] <= rec["final_ts"]:
                # nothing traded after the judgement: this is the same move judged again on a
                # window that has moved on (less history), not new evidence
                matched[rec["id"]] = mv
                continue
            if rec["silent"] and mv["start_ts"] > rec["end_ts"]:
                # the move in progress at the start was never announced: a later swing is news
                recs.remove(rec)
                matched[self._new(m, mv, now, silent)["id"]] = mv
                continue
            matched[rec["id"]] = mv
            self._update(m, rec, mv, now)
        floor = cutoff - TRAIL_S + SIGMA_REACH_S  # older moves lack history to be re-judged
        for rec in live:
            if rec["id"] not in matched and rec["start_ts"] >= floor:
                merged = any(self._same(moves[i], rec) for i in used)
                self._withdraw(m, rec, now, "merged into another move" if merged
                               else "no longer detected")
        for i, mv in enumerate(moves):
            if i in used or mv["end_ts"] < cutoff - RECENT_S:
                continue
            old = next((r for r in recs if r["status"] == "withdrawn" and self._same(mv, r)
                        and not (r["silent"] and mv["start_ts"] > r["end_ts"])), None)
            if old is not None:
                if now - old["updated_ts"] > CONFIRM_S and mv["end_ts"] <= old["updated_ts"]:
                    continue  # withdrawn a while ago and no move since then: it stays withdrawn
                old["status"], old["payload"]["kind"] = "open", "pending"
                old["payload"]["history"].append([now, "detected again"])
                old["due"] = None
                self._update(m, old, mv, now, force=True)
                matched[old["id"]] = mv
            else:
                matched[self._new(m, mv, now, silent)["id"]] = mv
        return matched

    def _new(self, m: Market, mv: dict, now: int, silent: bool) -> dict:
        rid = f"move:{m.mid}:{mv['direction']}:{mv['start_block']}:{mv['start_log_index']}"
        if any(r["id"] == rid for r in self.records[m.mid]):
            rid = f"{rid}:{now}"
        rec = {
            "id": rid,
            "created_ts": now, "updated_ts": now, "status": "open", "due": None,
            "silent": silent, **{k: mv[k] for k in RECORD_FIELDS},
        }
        first = {k: mv[k] for k in ("start_ts", "start_block", "start_log_index", "end_ts",
                                    "delta_pp", "p_before", "p_end")}
        rec["payload"] = {
            "market_id": m.mid, "question": m.question, **{k: mv[k] for k in PAYLOAD_FIELDS},
            "kind": "pending", "detection_delay_s": now - mv["start_ts"],
            "at_creation": first, "history": [[now, "detected"]], "note": NOTE,
            "start_since_ts": now,  # when the start shown now was first shown
        }
        self.records[m.mid].append(rec)
        if not silent:
            self.changed[rec["id"]] = rec
            self._schedule(m, rec, mv["end_ts"] + KIND_AFTER_S, 0)
        return rec

    def _update(self, m: Market, rec: dict, mv: dict, now: int, force: bool = False) -> None:
        p = rec["payload"]
        # keep every window the move has had: the detector may show an earlier one again
        rec["group_start_ts"] = min(rec["group_start_ts"], mv["group_start_ts"])
        rec["group_end_ts"] = max(rec["group_end_ts"], mv["group_end_ts"])
        same = (not force and mv["start_block"] == p["start_block"]
                and mv["start_log_index"] == p["start_log_index"]
                and mv["end_ts"] == p["end_ts"] and abs(mv["delta_pp"] - p["delta_pp"]) < 1e-6)
        if same:
            return
        later = mv["end_ts"] > rec["end_ts"]
        if mv["start_ts"] > rec["end_ts"] and not rec["silent"]:
            # the detector joined a later swing to this move; say so, it is news to a reader
            p["restarted"] = True
            p["history"].append([now, "start moved to a later swing"])
        if (mv["start_block"], mv["start_log_index"]) != (p["start_block"],
                                                          p["start_log_index"]):
            p["start_since_ts"] = now
        for k in ("direction", "start_ts", "start_block", "start_log_index", "end_ts"):
            rec[k] = mv[k]
        p.update({k: mv[k] for k in PAYLOAD_FIELDS})
        rec["updated_ts"] = now
        if rec["silent"]:
            return
        if later and rec["status"] == "final":  # the move went on: too early to judge again
            rec["status"], p["kind"] = "open", "pending"
            p["history"].append([now, "kind:pending"])
        self.changed[rec["id"]] = rec
        if rec["status"] == "open" and rec["due"] != rec["end_ts"] + KIND_AFTER_S:
            self._schedule(m, rec, rec["end_ts"] + KIND_AFTER_S, 0)

    def _withdraw(self, m: Market, rec: dict, now: int, why: str) -> None:
        rec["status"], rec["updated_ts"] = "withdrawn", now
        rec["payload"]["history"].append([now, f"withdrawn: {why}"])
        if not rec["silent"]:
            self.changed[rec["id"]] = rec

    # --- kinds ----------------------------------------------------------------------------
    def _schedule(self, m: Market, rec: dict, when: int, stage: int) -> None:
        rec["due"] = when
        self.seq += 1
        heapq.heappush(self.due, (when, self.seq, m.mid, rec["id"], stage))

    def run_due(self, markets: dict[str, Market], cutoff: int, now: int) -> None:
        while self.due and self.due[0][0] <= cutoff:
            when, _, mid, rid, stage = heapq.heappop(self.due)
            m = markets.get(mid)
            rec = next((r for r in self.records.get(mid, []) if r["id"] == rid), None)
            if m is None or rec is None or rec["due"] != when or rec["status"] == "withdrawn" \
                    or m.fills is None:
                continue
            mv = self.reconcile(m, self.detect(m, cutoff), cutoff, now).get(rid)
            if mv is None or rec["status"] == "withdrawn" or rec["due"] != when:
                continue  # withdrawn, too old to re-judge, or the end moved and was rescheduled
            p = rec["payload"]
            if p["kind"] != mv["kind"]:
                p["history"].append([now, f"kind:{mv['kind']}"])
            p.update(kind=mv["kind"], retained=mv["retained"], p_1h=mv["p_1h"], p_6h=mv["p_6h"])
            rec["status"], rec["updated_ts"], rec["final_ts"] = "final", now, now
            self.changed[rid] = rec
            if stage == 0 and mv["kind"] == "resolution":
                self._schedule(m, rec, rec["end_ts"] + RECHECK_AFTER_S, 1)

    def drain(self) -> list[dict]:
        """Alerts changed since the last call, as rows for `Store.upsert_alert`."""
        out = [{
            "id": r["id"], "type": "move", "market_id": r["payload"]["market_id"],
            "created_ts": r["created_ts"], "event_ts": r["start_ts"],
            "updated_ts": r["updated_ts"], "status": r["status"],
            "severity": _severity(r["payload"]["delta_pp"]), "payload": r["payload"],
        } for r in self.changed.values()]
        self.changed = {}
        return out

    def forget(self, mid: str) -> None:
        for r in self.records.pop(mid, []):
            self.changed.pop(r["id"], None)
        self.watch.pop(mid, None)

    def evict(self, before_ts: int) -> None:
        for mid in list(self.records):
            kept = [r for r in self.records[mid] if r["end_ts"] >= before_ts]
            if kept:
                self.records[mid] = kept
            else:
                del self.records[mid]
