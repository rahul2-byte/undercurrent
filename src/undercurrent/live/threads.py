"""Prediction threads: what the live engine said would happen, and what then did.

What: a thread is one event, told like an e-mail conversation. It opens with a post ("a price move
is likely here within 6 hours", with the chance, the price and the reasons), gets a post when
something changes, and closes with the result. Four kinds:
* `forecast`: opened when the live forecast reaches 80%. True when a move starts before the time is
  up, false when it does not.
* `order`: an unusual order was seen. It is not a prediction; 6 hours later the thread says where
  the price went, because readers want to know.
* `surprise`: a move that started with no forecast open. The board counts its misses like its hits.
* `control`: for every forecast, one other active market drawn at random at the same moment and
  judged by the same rules. "87% came true" means little until a random market is known to do so
  in, say, 15% of cases.

Why this way:
* **Nothing can be polished afterwards.** Posts are only ever added (`Store.add_post`), each with
  the fingerprint of the one before it, so changing an old post breaks every later one.
  `store.verify` checks.
* **Strict rules, fixed in advance.** A move that had begun before the forecast was published does
  not count for it: the thread becomes `void`. If the detector takes a move back, so does the
  thread.
* One open forecast per market, and an hour of silence after one closes: a busy match is one
  event, not fifty correct predictions.
* Decided at the engine's minute boundaries from its state only, so a restart from a checkpoint
  writes the same posts again, and the store ignores what it already has.
"""

from __future__ import annotations

import hashlib

import numpy as np

from undercurrent.live import forecast as fc
from undercurrent.live.engine_state import Market
from undercurrent.trades.core import HORIZON_S

HOLD_S = 600  # the detector often takes a fresh move back within minutes: wait before posting
GRACE_S = 50 * 60  # a move is sometimes seen up to 30 minutes after it started, and then held
QUIET_S = 3600  # after a thread closes, before the same market gets a new forecast
POST_EVERY_S = 1800  # at most one update per half hour
CHANGE_P, CHANGE_PRICE = 0.10, 0.03  # what is worth an update
FLAT = 0.01  # a price change of up to one cent is "went nowhere"
WATCHED_S = 3600
CHART_BEFORE_S = 3 * 3600


def _price_at(m: Market, ts: int) -> float | None:
    """The last YES price at or before `ts`."""
    if m.fills is None or not len(m.fills):
        return None
    v = m.sorted_fills()
    i = int(np.searchsorted(v["ts"], ts, side="right")) - 1
    return float(v["p"][i]) if i >= 0 else None


class ThreadBook:
    """Open threads and what the engine must remember about closed ones. Part of the engine's
    state; the forecaster and the store are handed in at every call."""

    def __init__(self) -> None:
        self.open: dict[str, dict] = {}  # thread id -> thread
        self.by_market: dict[str, str] = {}  # market -> its open forecast
        self.quiet_until: dict[str, int] = {}
        self.heard: dict[str, list] = {}  # move alert -> [when first heard of, its newest row]
        self.by_move: dict[str, str] = {}  # move alert -> the thread it settled
        self.settled: dict[str, dict] = {}  # closed threads that later news can still change
        self.watched: dict[str, int] = {}  # market -> when it was last looked at
        # market -> [keep its price from, until]: 3 hours before a thread to an hour after its time
        self.charted: dict[str, list[int]] = {}
        self.controls: dict[str, dict] = {}  # market -> its control thread, open or just closed

    # --- writing --------------------------------------------------------------------------
    @staticmethod
    def _save(store, t: dict) -> None:
        store.upsert_thread(t)

    @staticmethod
    def _post(store, t: dict, ts: int, what: str, /, **body) -> None:
        store.add_post(t["id"], ts, what, body)

    def _chart_from(self, mid: str, now: int) -> None:
        since = min(now - CHART_BEFORE_S, self.charted.get(mid, [now])[0])
        self.charted[mid] = [since, now + HORIZON_S + 3600]

    @staticmethod
    def _chart(store, m: Market | None, since: int) -> None:
        """Keep the market's price by minute from `since` on."""
        if m is None or m.fills is None or m.last_fill_ts < since:
            return
        v = m.sorted_fills()
        table = fc.minute_table(v[int(np.searchsorted(v["ts"], since)):])
        store.add_ticks(m.mid, list(zip((table["minute"] * 60).tolist(),
                                        table["price"].tolist(), strict=True)))

    def _close(self, store, t: dict, now: int, status: str) -> None:
        t["status"], t["closed_ts"] = status, now
        self.open.pop(t["id"], None)
        self.settled[t["id"]] = t
        if self.by_market.get(t["market_id"]) == t["id"]:
            del self.by_market[t["market_id"]]
            self.quiet_until[t["market_id"]] = now + QUIET_S
        self._save(store, t)

    # --- forecasts ------------------------------------------------------------------------
    def look(self, res: dict, moves, forecaster, store, now: int) -> None:
        """Ask the forecast about every market with newly scored orders."""
        c, rows, picked = res["cols"], [], []
        newest: dict[str, int] = {}
        for i, m in enumerate(res["markets"]):
            newest[m.mid] = i  # rows of one market are in chain order
        for mid, i in newest.items():
            m = res["markets"][i]
            if not m.focus or m.fills is None or not len(m.fills):
                continue
            recs = [r for r in moves.records.get(mid, []) if r["status"] != "withdrawn"]
            ends = np.array([r["end_ts"] for r in recs], np.int64)
            order = {k: float(c[k][i]) for k in (*fc.ORDER_INPUTS, "side_price_logit")}
            rows.append(fc.live_row(order, int(c["ts"][i]), m.sorted_fills(), ends, m.question))
            picked.append((m, bool(len(ends)) and int(ends.max()) > now - fc.MOVING_S))
            self.watched[mid] = now
        if not rows:
            return
        spoken = []
        for (m, moving), row, p in zip(picked, rows, forecaster.probability(rows), strict=True):
            price, p = float(m.sorted_fills()["p"][-1]), round(float(p), 4)
            facts = fc.facts(row)
            store.set_pulse(m.mid, m.question, now, p, price, facts["usd_1h"], moving)
            tid = self.by_market.get(m.mid)
            if tid and moving:
                continue  # the result is on its way
            if tid:
                self._follow(store, self.open[tid], now, p, price)
            elif p >= fc.SPEAK_AT and not moving and now >= self.quiet_until.get(m.mid, 0):
                self._speak(store, m, now, p, price, forecaster.why(row), facts)
                spoken.append(m.mid)
        for mid in spoken:
            self._draw_control(store, moves, mid, now)

    def _speak(self, store, m: Market, now, p, price, why, facts) -> None:
        t = {"id": f"forecast:{m.mid}:{now}", "type": "forecast", "market_id": m.mid,
             "question": m.question, "opened_ts": now, "due_ts": now + HORIZON_S,
             "closed_ts": None, "status": "open", "p": p, "price": price, "result": {}}
        t["last"] = [now, p, price]
        self.open[t["id"]], self.by_market[m.mid] = t, t["id"]
        self._save(store, t)
        self._chart_from(m.mid, now)
        self._post(store, t, now, "opened", p=p, price=price, due_ts=t["due_ts"], why=why,
                   facts=facts)

    def _draw_control(self, store, moves, spoken: str, now: int) -> None:
        """One market of the last hour for which a forecast could have been written but was not.
        The draw is by hash, so a restart draws the same one."""
        def free(mid: str) -> bool:
            busy = any(r["status"] != "withdrawn" and r["end_ts"] > now - fc.MOVING_S
                       for r in moves.records.get(mid, []))
            quiet = now < self.quiet_until.get(mid, 0)
            return not (busy or quiet or mid in self.by_market or mid in self.controls)

        rank = lambda mid: hashlib.sha256(f"{spoken}:{now}:{mid}".encode()).digest()  # noqa: E731
        mid = next(filter(free, sorted(self.watched, key=rank)), None)
        if mid is None:
            return
        t = {"id": f"control:{mid}:{now}", "type": "control", "market_id": mid, "question": None,
             "opened_ts": now, "due_ts": now + HORIZON_S, "closed_ts": None, "status": "open",
             "p": None, "price": None, "result": {"for": spoken}}
        self.controls[mid] = t
        self._save(store, t)
        self._post(store, t, now, "control", drawn_for=spoken)

    def _control_move(self, store, row: dict, now: int) -> None:
        """Judge the control in this market by the rules of a forecast."""
        t = self.controls.get(row["market_id"])
        if t is None:
            return
        start = row["event_ts"]
        if row["status"] == "withdrawn":
            if t["result"].get("move") != row["id"]:
                return
            t["status"], t["closed_ts"] = "open", None
            t["result"] = {"for": t["result"]["for"]}
        elif t["status"] != "open" or start > t["due_ts"]:
            return
        else:
            t["status"], t["closed_ts"] = "true" if start > t["opened_ts"] else "void", now
            t["result"] = {**t["result"], "move": row["id"]}
        self._save(store, t)

    def _follow(self, store, t: dict, now: int, p: float, price: float) -> None:
        then, p0, price0 = t["last"]
        if now - then < POST_EVERY_S or now >= t["due_ts"]:
            return
        if abs(p - p0) >= CHANGE_P or abs(price - price0) >= CHANGE_PRICE:
            t["last"] = [now, p, price]
            self._post(store, t, now, "update", p=p, price=price, p_was=p0, price_was=price0)

    # --- what happened ----------------------------------------------------------------------
    def on_move(self, row: dict, store, now: int) -> None:
        """A move alert was raised or changed (a row of `MoveTracker.drain`). A new one is only
        remembered here; `tick` posts it once it has stood for ten minutes."""
        rid = row["id"]
        if rid in self.by_move:
            self._control_move(store, row, now)
            self._again(store, self.settled.get(self.by_move[rid]), row, self._facts(row), now)
        elif row["status"] == "withdrawn":
            self.heard.pop(rid, None)
        else:
            self.heard.setdefault(rid, [now, row])[1] = row

    @staticmethod
    def _facts(row: dict) -> dict:
        pay = row["payload"]
        return {"direction": pay["direction"], "delta_pp": pay["delta_pp"],
                "start_ts": row["event_ts"], "p_before": pay["p_before"], "p_end": pay["p_end"],
                "kind": pay["kind"], "usd": pay["usd_volume"]}

    def _stands(self, row: dict, store, now: int) -> None:
        """A move has stood long enough: it settles the forecast in its market, or was missed."""
        rid, mid, start = row["id"], row["market_id"], row["event_ts"]
        facts = self._facts(row)
        self._control_move(store, row, now)
        t = self.open.get(self.by_market.get(mid, ""))
        if t is None:
            closed = [x for x in self.settled.values() if x["market_id"] == mid
                      and x["type"] == "forecast" and x["status"] in ("true", "false")
                      and x["opened_ts"] < start <= x["due_ts"]]
            if closed:  # a second move inside a forecast that is already settled
                self.by_move[rid] = ""
                return
            t = {"id": f"surprise:{rid}", "type": "surprise", "market_id": mid,
                 "question": row["payload"]["question"], "opened_ts": now, "due_ts": None,
                 "closed_ts": now,
                 "status": "missed", "p": None, "price": facts["p_end"], "result": facts}
            self.by_move[rid], self.settled[t["id"]] = t["id"], t
            self._save(store, t)
            self._chart_from(mid, now)
            self._post(store, t, now, "surprise", **facts)
            return
        self.by_move[rid] = t["id"]
        lead = start - t["opened_ts"]
        t["result"] = {**facts, "lead_s": lead}
        if lead <= 0:
            self._post(store, t, now, "void", why="began_before", **facts)
            self._close(store, t, now, "void")
        elif start > t["due_ts"]:
            self._post(store, t, now, "miss")
            self._close(store, t, now, "false")
        else:
            self._post(store, t, now, "hit", lead_s=lead, **facts)
            self._close(store, t, now, "true")

    def _again(self, store, t: dict | None, row: dict, facts: dict, now: int) -> None:
        """News about a move that already settled a thread: its kind, or that it was taken back."""
        if t is None:
            return
        if row["status"] == "withdrawn":
            self._post(store, t, now, "taken_back")
            t["result"] = {}
            if t["type"] == "surprise":
                t["status"] = "void"
            elif t["due_ts"] + GRACE_S > now and t["market_id"] not in self.by_market:
                t["status"], t["closed_ts"] = "open", None  # there is still time
                self.settled.pop(t["id"])
                self.open[t["id"]], self.by_market[t["market_id"]] = t, t["id"]
            else:
                t["status"] = "false"
            self.by_move.pop(row["id"], None)
            self._save(store, t)
        elif facts["kind"] != "pending" and t["result"].get("kind") != facts["kind"]:
            t["result"] = {**t["result"], **facts}
            self._post(store, t, now, "settled", **facts)
            self._save(store, t)

    def on_order(self, row: dict, store, now: int) -> None:
        pay = row["payload"]
        t = {"id": f"order:{row['id']}", "type": "order", "market_id": row["market_id"],
             "question": pay["question"], "opened_ts": now, "due_ts": row["event_ts"] + HORIZON_S,
             "closed_ts": None, "status": "open", "p": None, "price": pay["yes_price"],
             "result": {}, "sign": 1 if pay["direction"] == "yes_up" else -1}
        self.open[t["id"]] = t
        self._save(store, t)
        self._chart_from(t["market_id"], now)
        self._post(store, t, now, "seen", usd=pay["usd"], direction=pay["direction"],
                   price=pay["yes_price"], reasons=pay["reasons"], order_ts=row["event_ts"])

    def tick(self, markets: dict[str, Market], store, now: int) -> None:
        """Post the moves that have stood for ten minutes, close what has run out of time, and
        forget what can no longer change."""
        for rid, (since, row) in list(self.heard.items()):
            if now >= since + HOLD_S:
                del self.heard[rid]
                self._stands(row, store, now)
        for mid, span in self.charted.items():
            self._chart(store, markets.get(mid), span[0])
            span[0] = now // 60 * 60 - 120  # a minute can still get trades after it was kept
        self.charted = {k: v for k, v in self.charted.items() if v[1] > now}
        for t in list(self.open.values()):
            m = markets.get(t["market_id"])
            if m is None:
                self._post(store, t, now, "void", why="market_dropped")
                self._close(store, t, now, "void")
            elif t["type"] == "order" and now >= t["due_ts"]:
                price = _price_at(m, t["due_ts"])
                change = 0.0 if price is None else (price - t["price"]) * t["sign"]
                status = "flat" if abs(change) <= FLAT else "with" if change > 0 else "against"
                t["result"] = {"price": price, "change_pp": round(change * 100, 2)}
                self._post(store, t, now, "checked", outcome=status, price=price,
                           change_pp=round(change * 100, 2))
                self._close(store, t, now, status)
            elif t["type"] == "forecast" and now >= t["due_ts"] + GRACE_S:
                price = _price_at(m, t["due_ts"])
                t["result"] = {"price": price}
                self._post(store, t, now, "miss", price=price)
                self._close(store, t, now, "false")
        for mid, t in list(self.controls.items()):
            if now >= t["due_ts"] + GRACE_S:  # its time is up: what it says now is final
                if t["status"] == "open":
                    t["status"], t["closed_ts"] = "false", now
                    self._save(store, t)
                del self.controls[mid]
        old = now - 3 * 86_400  # a move's kind is final 30 hours after it ends
        self.settled = {k: t for k, t in self.settled.items() if t["closed_ts"] >= old}
        self.by_move = {k: v for k, v in self.by_move.items() if v in self.settled or not v}
        self.quiet_until = {k: v for k, v in self.quiet_until.items() if v > now}
        self.watched = {k: v for k, v in self.watched.items() if v > now - WATCHED_S}
