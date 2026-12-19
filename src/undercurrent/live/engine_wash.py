"""Live wash-like trading: an hourly pass of the batch rules over the current day's fills.

What: at every full hour, each market that traded in that hour is run again through
`wash.core.detect` (self-matched fills, pair round trips, rings) on its fills of the current UTC
day. A flagged pair or ring above a USD floor raises one alert, which is updated by later passes,
withdrawn if a later pass no longer flags it, and made final when the day ends.

Why this way: same rules, same function, so only the window differs from the batch job. The batch
job judges a pair on its whole history in the market; live uses the UTC day, the window the ring
rule already works in. Fills of one day fit in about 100 MB, and nothing older is needed.
"""

from __future__ import annotations

import hashlib

import numpy as np

from undercurrent.live.engine_state import Buf
from undercurrent.wash import core

DAY = 86_400
WASH = np.dtype([("m", "i4"), ("ts", "i4"), ("block", "i4"), ("log", "i4"), ("wa", "u8"),
                 ("wb", "u8"), ("buys", "?"), ("side1", "?"), ("q", "f8"), ("p", "f8"),
                 ("usd", "f8")])
MIN_ALERT_USD = 500.0
CHUNK_FILLS = 200_000  # fills per detector call; markets are independent, so this is exact
NOTE = ("Wash-like pattern: tokens pass between the same wallets and come back. A rule on fill "
        "patterns; it says nothing about intent.")


class WashBook:
    def __init__(self, prm: core.WashParams | None = None,
                 min_alert_usd: float = MIN_ALERT_USD) -> None:
        self.prm = prm or core.WashParams()
        self.min_usd = min_alert_usd
        self.buf = Buf(WASH, 1024)
        self.addr: dict[int, str] = {}  # wallet id -> address, for today's fills
        self.active: dict[int, None] = {}  # markets with fills since the last pass, in order
        self.records: dict[str, dict] = {}  # today's alerts
        self.market_usd: dict[int, tuple[float, float]] = {}  # today: (wash-like, reported)
        self.changed: dict[str, dict] = {}
        self.finished_days: list[tuple[int, int, float, float]] = []  # (day, market, wash, usd)

    def add(self, rows: np.ndarray) -> None:
        self.buf.extend(rows)
        for i in np.unique(rows["m"]):
            self.active[int(i)] = None

    def run(self, upto: int, now: int, markets: list, scores=None) -> None:
        """One pass over the day that contains `upto - 1`, using fills before `upto`."""
        day = (upto - 1) // DAY
        v = self.buf.view()
        todo = np.fromiter((i for i in self.active if markets[i].focus is not False), np.int64)
        inday = (v["ts"] >= day * DAY) & (v["ts"] < upto)
        f = v[inday & np.isin(v["m"], todo)]
        self.active = dict.fromkeys(int(i) for i in np.unique(v["m"][v["ts"] >= upto]))
        if not len(f):
            return
        f = f[np.lexsort((f["log"], f["block"], f["ts"], f["m"]))]
        cuts = np.concatenate([np.flatnonzero(np.diff(f["m"])) + 1, [len(f)]])
        a = 0
        for i, b in enumerate(cuts.tolist()):
            if b - a >= CHUNK_FILLS or i == len(cuts) - 1:
                self._pass(day, f[a:b], now, markets, scores)
                a = b

    def _pass(self, day: int, f: np.ndarray, now: int, markets: list, scores) -> None:
        """The detectors over the fills of some whole markets, sorted by market and time."""
        ids, k = np.unique(f["m"], return_inverse=True)
        fills = core.Fills(
            k=k.astype(np.int64), ts=f["ts"].astype(np.int64), maker=f["wa"].copy(),
            taker=f["wb"].copy(),
            taker_buys=f["buys"].copy(), side1=f["side1"].copy(), q=f["q"].copy(),
            p=f["p"].copy(), usd=f["usd"].copy())
        res = core.detect(fills, self.prm)
        frac = res["self_frac"] + res["rt_frac"] + res["ring_frac"]
        wash = np.bincount(fills.k, weights=frac * fills.usd, minlength=len(ids))
        total = np.bincount(fills.k, weights=fills.usd, minlength=len(ids))
        for j, m in enumerate(ids.tolist()):
            self.market_usd[m] = (float(wash[j]), float(total[j]))
        found: dict[int, list[dict]] = {}
        for p in res["pairs"]:
            if p["matched_usd"] >= self.min_usd:
                found.setdefault(p["k"], []).append({
                    "kind": "pair", "wallets": sorted((p["w1"], p["w2"])),
                    "usd": p["matched_usd"], "event_ts": p["first_ts"],
                    "detail": {"n_matches": p["n_matches"], "median_lag_s": p["median_lag_s"],
                               "cancellation": p["cancellation"], "share": p["share"]}})
        for r in res["rings"]:
            if r["usd"] >= self.min_usd and r["day"] == day:
                rows = (fills.k == r["k"]) & np.isin(fills.maker, r["wallets"]) \
                    & np.isin(fills.taker, r["wallets"])
                found.setdefault(r["k"], []).append({
                    "kind": "ring", "wallets": sorted(r["wallets"]), "usd": r["usd"],
                    "event_ts": int(fills.ts[rows].min()) if rows.any() else day * DAY,
                    "detail": {"cancellation": r["cancellation"], "share": r["share"]}})
        for j, m in enumerate(ids.tolist()):
            self._reconcile(day, m, markets[m], found.get(j, []), now, scores)

    def _reconcile(self, day: int, m: int, market, found: list[dict], now: int, scores) -> None:
        mine = [r for r in self.records.values() if r["m"] == m]
        used: set[str] = set()
        for g in found:
            ws = set(g["wallets"])
            rec = next((r for r in mine if r["id"] not in used and r["kind"] == g["kind"]
                        and len(ws & set(r["wallets"])) * 2 > len(ws | set(r["wallets"]))), None)
            if rec is None:
                key = ",".join(map(str, g["wallets"])).encode()
                rid = (f"wash:{day}:{market.mid}:{g['kind']}:"
                       f"{hashlib.blake2b(key, digest_size=6).hexdigest()}")
                rec = self.records.get(rid) or {"id": rid, "m": m, "kind": g["kind"],
                                                "created_ts": now, "payload": None,
                                                "status": "open"}
                self.records[rid] = rec
            used.add(rec["id"])
            wallets = [self.addr.get(w, str(w)) for w in g["wallets"]]
            payload = {
                "market_id": market.mid, "question": market.question, "kind": g["kind"],
                "day": day * DAY, "usd": round(g["usd"], 2), "n_wallets": len(wallets),
                "wallets": wallets, "market_wash_usd_day": round(self.market_usd[m][0], 2),
                "market_usd_day": round(self.market_usd[m][1], 2), "note": NOTE,
                **{k: round(x, 4) for k, x in g["detail"].items()},
                "trader_scores": {a: s for a, w in zip(wallets, g["wallets"], strict=True)
                                  if scores and (s := scores.lookup(w, rec["created_ts"]))},
            }
            old = rec["payload"]
            if old is not None and rec["status"] == "open" and old["usd"] == payload["usd"] \
                    and old["n_wallets"] == payload["n_wallets"]:
                continue
            rec.update(payload=payload, status="open", updated_ts=now, event_ts=g["event_ts"],
                       wallets=g["wallets"])
            self.changed[rec["id"]] = rec
        for rec in mine:
            if rec["id"] not in used and rec["status"] == "open":
                rec.update(status="withdrawn", updated_ts=now)
                self.changed[rec["id"]] = rec

    def forget(self, m: int) -> None:
        """A market turned out not to be analysed: drop its alerts and totals of today."""
        for rid in [i for i, r in self.records.items() if r["m"] == m]:
            del self.records[rid]
            self.changed.pop(rid, None)
        self.market_usd.pop(m, None)

    def end_day(self, day: int, now: int) -> None:
        """Make today's alerts final, note each market's totals and forget the day's fills."""
        for rec in self.records.values():
            if rec["status"] == "open":
                rec.update(status="final", updated_ts=now)
                self.changed[rec["id"]] = rec
        self.finished_days += [(day, m, w, u) for m, (w, u) in self.market_usd.items()]
        v = self.buf.view()
        rest = v[v["ts"] >= (day + 1) * DAY].copy()
        self.buf = Buf(WASH, max(1024, len(rest)))
        self.buf.extend(rest)
        keep = set(rest["wa"].tolist()) | set(rest["wb"].tolist())
        self.addr = {w: a for w, a in self.addr.items() if w in keep}
        self.records, self.market_usd = {}, {}
        self.active = dict.fromkeys(int(i) for i in np.unique(rest["m"]))

    def drain(self) -> list[dict]:
        out = [{
            "id": r["id"], "type": "wash", "market_id": r["payload"]["market_id"],
            "created_ts": r["created_ts"], "event_ts": r["event_ts"],
            "updated_ts": r["updated_ts"], "status": r["status"],
            "severity": 1 if r["payload"]["usd"] < 5_000 else
            2 if r["payload"]["usd"] < 50_000 else 3,
            "payload": r["payload"],
        } for r in self.changed.values()]
        self.changed = {}
        return out
