"""Evaluation of the wash detectors. There are no labels, so three honest substitutes:

(a) Synthetic injection. Wash patterns with FRESH wallet ids are inserted into the fill streams
    of real markets (self-trades, pair round trips with price noise, rings of 3-6 wallets) and
    the full detector is run on the result. Recall is measured by pattern type and size.
    Decoys that look similar but are legitimate (two market makers trading back and forth
    while carrying net inventory, a market maker facing many customers, MM groups with lots of
    outside volume) measure the false-positive rate. Fixed seed, thousands of cases.
    Limits: the patterns are ours, so recall says "finds what we thought of", not "finds what
    exists"; fresh wallets make the in-group share easy, which is why a dilution variant exists.
(b) Null-model calibration for linked wallets: the same pipeline on block-permuted data and on
    circularly shifted data (each wallet keeps its own rhythm; the stricter null) gives the
    false-link rate (written by detect_wash, summarised here). A second injection puts coordinated
    wallet pairs into real order streams to measure recall of the link test by number of markets.
(c) A human review set (review.py): 60 flagged examples and 20 controls for the user to label.
    Precision on real data is NOT measured until those labels exist.

Everything is written to derived/eval/wash_eval.json (the website's evaluation page reads it).
"""

from __future__ import annotations

import json
import shutil
import tempfile
import time
from datetime import UTC, datetime, timedelta
from pathlib import Path

import duckdb
import numpy as np

from undercurrent import config
from undercurrent.moves.run import open_reader
from undercurrent.wash import core, links, run

SEED = 20261218
N_FOCUS, N_OTHER = 200, 200  # markets receiving injections
MIN_FILLS, MAX_FILLS = 150, 6000
HIT = 0.5  # a pattern counts as found when at least this share of its USD is flagged


# ------------------------------------------------------------------------------------------
# Synthetic pattern builders
# ------------------------------------------------------------------------------------------

class Injector:
    """Collects synthetic fills (and their pattern ids) for a set of real markets."""

    def __init__(self, f: core.Fills, rng: np.random.Generator) -> None:
        self.f, self.rng = f, rng
        self.rows: list[tuple] = []
        self.patterns: list[dict] = []
        self.ctx: dict[int, dict] = {}
        for k in np.unique(f.k):
            m = f.k == k
            ts = f.ts[m]
            self.ctx[int(k)] = {
                "t0": int(ts.min()), "t1": int(ts.max()),
                "p": float(np.clip(np.median(f.p[m]), 0.08, 0.92)),
                "pool": np.unique(np.concatenate([f.maker[m], f.taker[m]]))[:500],
            }

    def wallet(self) -> int:
        return int(self.rng.integers(1, 2**63, dtype=np.uint64) * np.uint64(2) + np.uint64(1))

    def start(self, k: int, span: int) -> int:
        c = self.ctx[k]
        lo, hi = c["t0"] + 60, max(c["t0"] + 61, c["t1"] - span)
        return int(self.rng.integers(lo, hi + 1))

    def leg(self, pid: int, k: int, ts: int, giver: int, receiver: int, side1: bool, q: float,
            p_yes: float) -> None:
        p_yes = float(np.clip(p_yes, 0.002, 0.998))
        tok = p_yes if side1 else 1.0 - p_yes
        self.rows.append((pid, k, int(ts), giver, receiver, side1, float(q), p_yes, q * tok))

    def new_pattern(self, kind: str, k: int, **info) -> int:
        self.patterns.append({"id": len(self.patterns), "kind": kind, "k": k, **info})
        return len(self.patterns) - 1

    def noise(self, k: int, sd: float) -> float:
        return self.ctx[k]["p"] + float(self.rng.normal(0, sd)) if sd else self.ctx[k]["p"]

    # --- wash patterns
    def self_trade(self, k: int) -> None:
        rng = self.rng
        pid = self.new_pattern("self", k)
        w, side1 = self.wallet(), bool(rng.random() < 0.5)
        t = self.start(k, 60)
        for i in range(int(rng.integers(1, 4))):
            self.leg(pid, k, t + 5 * i, w, w, side1, rng.uniform(60, 3000), self.noise(k, 0.003))

    def pair_round_trip(self, k: int, slow: bool = False) -> None:
        rng = self.rng
        trips = int(rng.choice([1, 2, 3, 5, 8]))
        sd = float(rng.choice([0.0, 0.003, 0.006, 0.012]))
        size = str(rng.choice(["small", "medium", "large"]))
        q0 = {"small": (60, 250), "medium": (250, 1500), "large": (1500, 8000)}[size]
        dil = float(rng.choice([0.0, 0.25, 0.5, 0.75]))
        pid = self.new_pattern("pair_rt_slow" if slow else "pair_rt", k, trips=trips, noise=sd,
                               size=size, dilution=dil)
        a, b, side1 = self.wallet(), self.wallet(), bool(rng.random() < 0.5)
        lag_lo, lag_hi = (7200, 43200) if slow else (10, 3000)
        t = self.start(k, trips * (lag_hi + 600))
        usd = 0.0
        for _ in range(trips):
            q = rng.uniform(*q0)
            p1 = self.noise(k, sd)
            self.leg(pid, k, t, a, b, side1, q, p1)
            lag = int(rng.integers(lag_lo, lag_hi))
            p2 = self.noise(k, sd) if sd == 0 else p1 + rng.normal(0, sd)
            self.leg(pid, k, t + lag, b, a, side1, q * (1 - rng.uniform(0, 0.05)), p2)
            usd += 2 * q * (p1 if side1 else 1 - p1)
            t += lag + int(rng.integers(30, 600))
        if dil > 0:  # outside volume with fresh retail wallets, one-way, on both wallets
            out = usd * dil / (1 - dil)
            for w in (a, b):
                spent = 0.0
                while spent < out / 2:
                    q = rng.uniform(*q0)
                    r = self.wallet()
                    p = self.noise(k, 0.01)
                    if rng.random() < 0.5:
                        self.leg(-1, k, int(t + rng.integers(0, 3600)), r, w, side1, q, p)
                    else:
                        self.leg(-1, k, int(t + rng.integers(0, 3600)), w, r, side1, q, p)
                    spent += q * (p if side1 else 1 - p)

    def ring(self, k: int, size: int | None = None) -> None:
        rng = self.rng
        size = size or int(rng.integers(3, 7))
        laps = int(rng.integers(1, 4))
        q0 = float(rng.choice([100.0, 500.0, 2500.0]))
        pid = self.new_pattern("ring", k, size=size, laps=laps, hop_tokens=q0)
        ws, side1 = [self.wallet() for _ in range(size)], bool(rng.random() < 0.5)
        t = self.start(k, size * laps * 600)
        for _ in range(laps):
            q = q0 * rng.uniform(0.9, 1.1)
            for i in range(size):
                self.leg(pid, k, t, ws[i], ws[(i + 1) % size], side1, q * rng.uniform(0.97, 1.03),
                         self.noise(k, 0.004))
                t += int(rng.integers(20, 600))

    # --- decoys (legitimate-looking; should NOT be flagged)
    def mm_pair_inventory(self, k: int) -> None:
        rng = self.rng
        pid = self.new_pattern("decoy_mm_pair_inventory", k)
        a, b, side1 = self.wallet(), self.wallet(), bool(rng.random() < 0.5)
        n, bias = int(rng.integers(12, 31)), float(rng.uniform(0.6, 0.85))
        t = self.start(k, 8 * 3600)
        for _ in range(n):
            g, r = (a, b) if rng.random() < bias else (b, a)
            self.leg(pid, k, t, g, r, side1, float(rng.lognormal(5.5, 0.8)), self.noise(k, 0.012))
            t += int(rng.integers(60, 1800))

    def mm_group_inventory(self, k: int) -> None:
        rng = self.rng
        pid = self.new_pattern("decoy_mm_group_inventory", k)
        m = int(rng.integers(3, 5))
        ws, side1 = [self.wallet() for _ in range(m)], bool(rng.random() < 0.5)
        t = self.start(k, 8 * 3600)
        usd = 0.0
        for _ in range(int(rng.integers(20, 41))):
            i, j = rng.choice(m, 2, replace=False)
            if i > j:
                i, j = j, i
            if rng.random() >= 0.7:  # drift: the lower-numbered member mostly keeps giving
                i, j = j, i
            q, p = float(rng.lognormal(5.5, 0.8)), self.noise(k, 0.012)
            self.leg(pid, k, t, ws[i], ws[j], side1, q, p)
            usd += q * (p if side1 else 1 - p)
            t += int(rng.integers(60, 1200))
        for w in ws:  # and a lot of ordinary business with customers
            spent = 0.0
            while spent < usd * 0.6 / m:
                q, p = float(rng.lognormal(5.5, 0.8)), self.noise(k, 0.012)
                r = self.wallet()
                g, rc = (w, r) if rng.random() < 0.5 else (r, w)
                self.leg(-1, k, int(t + rng.integers(0, 7200)), g, rc, side1, q, p)
                spent += q * (p if side1 else 1 - p)

    def mm_intermediary(self, k: int) -> None:
        rng = self.rng
        pid = self.new_pattern("decoy_mm_intermediary", k)
        mm, side1 = self.wallet(), bool(rng.random() < 0.5)
        t = self.start(k, 3 * 3600)
        for _ in range(int(rng.integers(10, 26))):
            c, q = self.wallet(), float(rng.uniform(80, 600))
            p = self.noise(k, 0.004)
            self.leg(pid, k, t, mm, c, side1, q, p)
            self.leg(pid, k, t + int(rng.integers(60, 1800)), c, mm, side1, q, p + rng.normal(0, 0.002))  # noqa: E501
            t += int(rng.integers(30, 400))

    def build(self) -> tuple[core.Fills, np.ndarray]:
        """Real fills plus the synthetic ones, in chain order per market, with the pattern id of
        every row (-1 = real or filler)."""
        f = self.f
        r = self.rows
        pid = np.array([x[0] for x in r], np.int64)
        k = np.array([x[1] for x in r], np.int64)
        ts = np.array([x[2] for x in r], np.int64)
        giver = np.array([x[3] for x in r], np.uint64)
        recv = np.array([x[4] for x in r], np.uint64)
        side1 = np.array([x[5] for x in r], bool)
        q = np.array([x[6] for x in r])
        p = np.array([x[7] for x in r])
        usd = np.array([x[8] for x in r])
        ak = np.concatenate([f.k, k])
        ats = np.concatenate([f.ts, ts])
        order = np.lexsort((np.arange(len(ak)), ats, ak))
        cat = np.concatenate
        merged = core.Fills(
            k=ak[order], ts=ats[order], maker=cat([f.maker, giver])[order],
            taker=cat([f.taker, recv])[order],
            taker_buys=cat([f.taker_buys, np.ones(len(k), bool)])[order],
            side1=cat([f.side1, side1])[order], q=cat([f.q, q])[order], p=cat([f.p, p])[order],
            usd=cat([f.usd, usd])[order],
            block=cat([f.block, ts // 2])[order] if f.block is not None else None,
        )
        return merged, cat([np.full(len(f), -1, np.int64), pid])[order]


def wilson(x: int, n: int, z: float = 1.96) -> list[float]:
    if n == 0:
        return [0.0, 1.0]
    p = x / n
    d = 1 + z * z / n
    c = (p + z * z / (2 * n)) / d
    h = z * np.sqrt(p * (1 - p) / n + z * z / (4 * n * n)) / d
    return [round(float(max(0.0, c - h)), 3), round(float(min(1.0, c + h)), 3)]


def _rate(flags: list[bool]) -> dict:
    n, x = len(flags), int(sum(flags))
    return {"n": n, "found": x, "rate": round(x / n, 3) if n else None, "ci95": wilson(x, n)}


def sample_markets(con: duckdb.DuckDBPyConnection, seed: int) -> list[dict]:
    out = []
    for focus, n in ((True, N_FOCUS), (False, N_OTHER)):
        rows = con.execute(
            """
            SELECT s.market_id, s."window" AS win, s.n_trades AS n, s.usd_volume AS usd, ? AS is_focus
            FROM market_stats s JOIN markets m ON m.id = s.market_id
            WHERE s.n_trades BETWEEN ? AND ? AND m.is_focus = ?
            ORDER BY hash(s.market_id || ?), s.market_id LIMIT ?
            """, [focus, MIN_FILLS, MAX_FILLS, focus, str(seed), n]).fetchall()  # noqa: E501
        out += [{"market_id": r[0], "win": r[1], "n": r[2], "usd": r[3], "is_focus": r[4]}
                for r in rows]
    for i, r in enumerate(out):
        r["gk"] = i
    return out


def injection_eval(con: duckdb.DuckDBPyConnection, prm: core.WashParams, log=print) -> dict:
    rng = np.random.default_rng(SEED)
    chunk = sample_markets(con, SEED)
    f = run.load_fills(con, chunk)
    base = core.detect(f, prm)
    base_share = float(((base["self_frac"] + base["rt_frac"] + base["ring_frac"]) * f.usd).sum()
                       / f.usd.sum())
    inj = Injector(f, rng)
    ks = list(inj.ctx)
    for k in ks:
        inj.self_trade(k)
        for _ in range(3):
            inj.pair_round_trip(k)
        inj.pair_round_trip(k, slow=True)
        for size in (3, 4, 5, 6):
            inj.ring(k, size)
        inj.mm_pair_inventory(k)
        inj.mm_group_inventory(k)
        inj.mm_intermediary(k)
    merged, pid = inj.build()
    t0 = time.time()
    res = core.detect(merged, prm)
    log(f"  injection: {len(inj.patterns)} patterns in {len(ks)} markets, "
        f"{len(merged):,} fills, detector {time.time() - t0:.1f} s")
    flagged = res["self_frac"] + res["rt_frac"] + res["ring_frac"]
    flagged_long = res["self_frac"] + res["rt_long_frac"] + res["ring_frac"]
    usd = merged.usd
    n_pat = len(inj.patterns)
    mine = pid >= 0
    tot = np.bincount(pid[mine], weights=usd[mine], minlength=n_pat)
    fl = np.bincount(pid[mine], weights=(flagged * usd)[mine], minlength=n_pat)
    fl_long = np.bincount(pid[mine], weights=(flagged_long * usd)[mine], minlength=n_pat)
    by_det = {n: np.bincount(pid[mine], weights=(res[n] * usd)[mine], minlength=n_pat)
              for n in ("self_frac", "rt_frac", "ring_frac")}
    for p in inj.patterns:
        i = p["id"]
        p["usd"] = float(tot[i])
        p["share"] = float(fl[i] / tot[i]) if tot[i] > 0 else 0.0
        p["share_24h"] = float(fl_long[i] / tot[i]) if tot[i] > 0 else 0.0
        p["hit"] = p["share"] >= HIT
        p["hit_24h"] = p["share_24h"] >= HIT
        p["by"] = {n[:-5]: float(by_det[n][i] / tot[i]) if tot[i] > 0 else 0.0 for n in by_det}
    pats = inj.patterns

    def sel(kind: str, **kv) -> list[dict]:
        return [p for p in pats if p["kind"] == kind and all(p.get(a) == b for a, b in kv.items())]

    def block(ps: list[dict], key: str = "hit") -> dict:
        r = _rate([p[key] for p in ps])
        r["mean_flagged_share"] = round(float(np.mean([p["share" if key == "hit" else "share_24h"]
                                                       for p in ps])), 3) if ps else None
        return r

    out: dict = {
        "n_markets": len(ks), "n_focus_markets": N_FOCUS, "n_patterns": n_pat, "seed": SEED,
        "hit_rule": f"a pattern is found when at least {int(HIT * 100)}% of its USD is flagged",
        "background_flagged_share_before_injection": round(base_share, 5),
        "recall": {
            "self_matched": block(sel("self")),
            "pair_round_trip": block(sel("pair_rt")),
            "pair_round_trip_slow_2_12h_1h_tier": block(sel("pair_rt_slow")),
            "pair_round_trip_slow_2_12h_24h_tier": block(sel("pair_rt_slow"), "hit_24h"),
            "ring": block(sel("ring")),
        },
        "pair_round_trip_by": {
            "trips": {str(t): block(sel("pair_rt", trips=t)) for t in (1, 2, 3, 5, 8)},
            "price_noise_sd": {str(s): block(sel("pair_rt", noise=s))
                               for s in (0.0, 0.003, 0.006, 0.012)},
            "size": {s: block(sel("pair_rt", size=s)) for s in ("small", "medium", "large")},
            "outside_volume_share": {str(d): block(sel("pair_rt", dilution=d))
                                     for d in (0.0, 0.25, 0.5, 0.75)},
        },
        "ring_by": {
            "members": {str(s): block(sel("ring", size=s)) for s in (3, 4, 5, 6)},
            "laps": {str(s): block(sel("ring", laps=s)) for s in (1, 2, 3)},
        },
        "decoys_false_positive": {
            kind: block(sel(kind)) for kind in (
                "decoy_mm_pair_inventory", "decoy_mm_group_inventory", "decoy_mm_intermediary")
        },
        "ring_found_by_detector": {
            "ring_detector": round(float(np.mean([p["by"]["ring"] >= HIT for p in sel("ring")])), 3),  # noqa: E501
            "round_trip_detector": round(float(np.mean([p["by"]["rt"] >= HIT for p in sel("ring")])), 3),  # noqa: E501
        },
    }
    return out


# ------------------------------------------------------------------------------------------
# Linked-wallet injection (recall of the co-trading test)
# ------------------------------------------------------------------------------------------

def link_injection_eval(con: duckdb.DuckDBPyConnection, log=print) -> dict:
    """Plant coordinated wallet pairs in the real order streams of the sample markets and measure
    how many the test (same code as the full run) links. Run at the scale of the sample, where
    the Benjamini-Hochberg cut is much less strict than on all 800k markets: read as an upper bound."""  # noqa: E501
    rng = np.random.default_rng(SEED + 1)
    chunk = sample_markets(con, SEED + 1)
    f = run.load_fills(con, chunk)
    gk = np.array([r["gk"] for r in chunk], np.int64)[f.k]
    ev = links.order_events(gk, f.block, f.taker, np.where(f.taker_gains_yes, 1, -1), f.ts)
    by_market: dict[int, np.ndarray] = {}
    for k in np.unique(ev["k"]):
        idx = np.flatnonzero(ev["k"] == k)
        # one representative order per distinct block: coordinated wallets act at arbitrary
        # times, not preferentially in the busiest blocks
        _, first = np.unique(ev["block"][idx], return_index=True)
        by_market[int(k)] = idx[first]
    mk_list = np.array(list(by_market))
    cases = []
    new = {"k": [], "block": [], "taker": [], "dbit": [], "ts": []}

    def add(k: int, i: int, w: int, dbit: int, block: int) -> None:
        new["k"].append(k)
        new["block"].append(block)
        new["taker"].append(w)
        new["dbit"].append(dbit)
        new["ts"].append(int(ev["ts"][i]))

    n_each = 40
    for n_mk in (3, 5, 8, 12):
        for hit_p in (1.0, 0.7, 0.5):
            for _ in range(n_each):
                x, y = int(rng.integers(1, 2**62)) * 2 + 1, int(rng.integers(1, 2**62)) * 2 + 1
                markets = rng.choice(mk_list, n_mk, replace=False)
                for k in markets:
                    idx = by_market[int(k)]
                    i, j = int(rng.choice(idx)), int(rng.choice(idx))
                    d = int(rng.integers(0, 2))
                    if rng.random() < hit_p:
                        b = int(ev["block"][i])
                        add(int(k), i, x, d, b)
                        add(int(k), i, y, d, b + int(rng.random() < 0.3))
                    else:  # both active in the market, but not together
                        add(int(k), i, x, d, int(ev["block"][i]))
                        add(int(k), j, y, int(rng.integers(0, 2)), int(ev["block"][j]))
                cases.append({"n_markets": n_mk, "hit_p": hit_p, "x": x, "y": y})
    cat = {k: np.concatenate([ev[k], np.array(v, ev[k].dtype)]) for k, v in new.items()
           if k != "taker"}
    cat["taker"] = np.concatenate([ev["taker"], np.array(new["taker"], np.uint64)])
    ev2 = links.order_events(cat["k"], cat["block"], cat["taker"],
                             np.where(cat["dbit"] > 0, 1, -1), cat["ts"])
    work = Path(tempfile.mkdtemp(prefix="wash-linkeval-", dir=config.derived_dir()))
    try:
        run.write_link_inputs(ev2, work, 0, SEED, 1, 1)
        c2 = duckdb.connect()
        c2.execute("SET memory_limit = '1GB'")
        real = run.link_pairs(c2, work, "real")
        null = run.link_pairs(c2, work, "null0")
        shift = run.link_pairs(c2, work, "shift0")
        c2.close()
    finally:
        shutil.rmtree(work, ignore_errors=True)
    sig = set()
    if real["n_candidates"]:
        for a, b, s in zip(real["u"].tolist(), real["v"].tolist(), real["sig"].tolist(),
                           strict=True):
            if s:
                sig.add((min(a, b), max(a, b)))
    for c in cases:
        c["found"] = (min(c["x"], c["y"]), max(c["x"], c["y"])) in {(min(a, b), max(a, b))
                                                                    for a, b in sig}
    table = {}
    for n_mk in (3, 5, 8, 12):
        table[str(n_mk)] = {str(hp): _rate([c["found"] for c in cases
                                            if c["n_markets"] == n_mk and c["hit_p"] == hp])
                            for hp in (1.0, 0.7, 0.5)}
    return {
        "n_markets_in_sample": len(mk_list), "cases_per_cell": n_each,
        "recall_by_markets_planted_then_coincidence_probability": table,
        "candidates": real["n_candidates"], "significant": real["n_significant"],
        "null_candidates": null["n_candidates"], "null_significant": null["n_significant"],
        "shift_candidates": shift["n_candidates"], "shift_significant": shift["n_significant"],
        "note": "Sample scale (400 markets): the multiple-testing cut is far milder than in the "
                "full run, so recall here is an upper bound.",
    }


# ------------------------------------------------------------------------------------------
# Real-data summary
# ------------------------------------------------------------------------------------------

def real_data_summary(out: Path) -> dict:
    con = duckdb.connect()
    mw = str(out / "market_wash.parquet")
    split = con.execute(f"""
        SELECT CASE WHEN is_focus THEN 'focus' ELSE 'non_focus' END AS grp, count(*) AS markets,
               sum(reported_usd) AS reported_usd, sum(self_usd) AS self_usd,
               sum(round_trip_usd) AS round_trip_usd, sum(ring_usd) AS ring_usd,
               sum(wash_usd) AS wash_usd, sum(round_trip_repeat_usd) AS round_trip_repeat_usd,
               sum(round_trip_24h_usd) AS round_trip_24h_usd,
               sum((wash_usd > 0)::INTEGER) AS markets_with_wash,
               sum((wash_share >= 0.1 AND reported_usd >= 1000)::INTEGER) AS markets_over_10pct
        FROM read_parquet('{mw}') GROUP BY ROLLUP(grp)
    """).fetchall()
    names = ["group", "markets", "reported_usd", "self_usd", "round_trip_usd", "ring_usd",
             "wash_usd", "round_trip_repeat_usd", "round_trip_24h_usd", "markets_with_wash",
             "markets_over_10pct"]
    groups = {}
    for r in split:
        d = dict(zip(names, r, strict=True))
        g = d.pop("group") or "all"
        d["wash_share"] = d["wash_usd"] / d["reported_usd"] if d["reported_usd"] else 0.0
        groups[g] = d
    wl = con.execute(f"""
        SELECT "window", sum(wash_usd) / sum(reported_usd) FROM read_parquet('{mw}') GROUP BY 1
    """).fetchall()
    tops = con.execute(f"""
        SELECT market_id, reported_usd, wash_usd, wash_share, is_focus
        FROM read_parquet('{mw}') WHERE reported_usd >= 10000 ORDER BY wash_usd DESC LIMIT 10
    """).fetchall()
    cl = con.execute(f"""
        SELECT cluster_id, n_wallets, n_markets, volume, n_pairs, n_rings
        FROM read_parquet('{out / "wash_clusters.parquet"}') ORDER BY volume DESC LIMIT 5
    """).fetchall()
    wl_sizes = con.execute(f"""
        SELECT n, count(*) FROM (SELECT count(DISTINCT w) n FROM (
            SELECT group_id, wallet_a AS w FROM read_parquet('{out / "wallet_links.parquet"}')
            UNION ALL SELECT group_id, wallet_b FROM read_parquet('{out / "wallet_links.parquet"}'))
            GROUP BY group_id) GROUP BY n ORDER BY n
    """).fetchall()
    con.close()
    return {
        "by_group": groups,
        "wash_share_by_window": {w: s for w, s in wl},
        "top_markets_by_wash_usd": [
            {"market_id": r[0], "reported_usd": r[1], "wash_usd": r[2], "wash_share": r[3],
             "is_focus": r[4]} for r in tops],
        "top_clusters": [{"cluster_id": r[0], "n_wallets": r[1], "n_markets": r[2], "volume": r[3],
                          "n_pairs": r[4], "n_rings": r[5]} for r in cl],
        "link_group_sizes": {str(n): c for n, c in wl_sizes},
    }


def _ist(dt: datetime) -> str:
    return (dt.astimezone(UTC) + timedelta(hours=5, minutes=30)).strftime("%Y-%m-%d %H:%M IST")


def evaluate(summary: dict | None = None, dev: bool = False, log=print) -> dict:
    """Run the injection and link evaluations, summarise the real run, export the review set and
    write wash_eval.json. `dev` writes under derived/wash_dev and does not touch docs/."""
    from undercurrent.wash import review

    t0 = time.time()
    prm = core.WashParams()
    out = config.derived_dir() / ("wash_dev" if dev else "")
    summary = summary or {}
    con = open_reader(memory="2GB")
    try:
        inj = injection_eval(con, prm, log)
        link_inj = link_injection_eval(con, log)
        review_info = review.export(con, out, dev=dev, log=log)
    finally:
        con.close()
    real = real_data_summary(out)
    now = datetime.now(UTC)
    nulls, nulls_c = summary.get("null_link_pairs", []), summary.get("null_link_candidates", [])
    shifts, shifts_c = summary.get("shift_link_pairs", []), summary.get("shift_link_candidates", [])

    def rate(sig: list, cand: list) -> float | None:
        return round(sum(sig) / sum(cand), 6) if cand and sum(cand) else None

    result = {
        "generated_at": now.isoformat(timespec="seconds"), "generated_at_ist": _ist(now),
        "params": prm.as_dict(),
        "link_params": {"min_markets": run.LINK_MIN_MARKETS, "min_lift": run.LINK_MIN_LIFT,
                        "fdr": run.LINK_FDR, "max_crowd": links.MAX_CROWD,
                        "max_group": run.LINK_MAX_GROUP, "null_reps": run.NULL_REPS,
                        "shift_reps": run.SHIFT_REPS, "window_blocks": 1},
        "run": {k: summary.get(k) for k in (
            "fills", "markets_analysed", "pairs", "rings", "clusters", "link_candidates",
            "link_pairs", "link_groups", "link_components_split", "wallets_flagged", "workers",
            "seconds", "peak_rss_mb")},
        "real_data": real,
        "injection": inj,
        "link_null": {
            "real_candidates": summary.get("link_candidates"),
            "real_significant": summary.get("link_pairs"),
            "permutation_null": {
                "candidates_per_replicate": nulls_c, "significant_per_replicate": nulls,
                "false_link_rate_per_candidate": rate(nulls, nulls_c)},
            "circular_shift_null": {
                "candidates_per_replicate": shifts_c, "significant_per_replicate": shifts,
                "false_link_rate_per_candidate": rate(shifts, shifts_c)},
            "reading": "pairs that pass the same rule on null data are false links by "
                       "construction. Permutation null: block numbers permuted within a "
                       "market-day (the null behind the expectation). Circular-shift null: each "
                       "wallet's orders shifted together within the market-day, so its own "
                       "bursts survive; this is the stricter check.",
        },
        "link_injection": link_inj,
        "review_set": review_info,
        "not_measured": [
            "Precision on real data: there are no labels. The human review set (docs/labeling/"
            "wash_review_sample.csv) is exported with an empty label column; precision is pending "
            "those labels.",
            "Funding links (USDC transfers between wallets) are not in the dataset.",
            "Injected patterns are our own, so recall is recall on what we thought of.",
        ],
        "eval_seconds": round(time.time() - t0, 1),
    }
    path = out / "eval" / "wash_eval.json" if dev else config.wash_eval_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(".json.tmp")
    tmp.write_text(json.dumps(result, indent=2, default=float))
    tmp.replace(path)
    result["path"] = str(path)
    return result
