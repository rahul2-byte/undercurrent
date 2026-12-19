"""The deterministic timeline: everything dated in the pack, sorted, with its uncertainty.

Why deterministic: "trading came N minutes before the news" is a statement about two clocks. The
trade side is exact (block, log index, second). The news side is a GDELT `seendate`, quantised to
15 minutes. Each event therefore carries `uncertainty_s` (0 for trades), and the headline is
only written when the gap clearly exceeds it (facts.UNCERTAINTY_S). Ordering is by time, then by
kind, so the same inputs always give the same page.

`evidence_times(pack)` is the id -> (timestamp, tolerance) map the grounding checker uses.
"""

from __future__ import annotations

from undercurrent.explain.facts import (
    REACTION_LOOKBACK_S,
    SEEN_GRANULARITY_S,
    UNCERTAINTY_S,
    UNUSUAL_SCORE_A,
    in_play,
    news_facts,
)

KIND_ORDER = {"order": 0, "move_start": 1, "news": 2, "move_end": 3, "persist": 4}
MAX_ORDERS = 6
MAX_NEWS = 6
PERSIST_TOL_S = 60


def _before(minutes: float) -> str:
    return f"{minutes * 60:.0f} s" if minutes < 2 else f"{minutes:.0f} min"


def persist_id(pack: dict, label: str) -> str:
    return f"persist:{pack['move_id']}:{label}"


def build_timeline(pack: dict) -> list[dict]:
    mv, st = pack["move"], pack["start_trade"]
    ev: list[dict] = []
    # unusual orders always; ordinary ones only when big enough to matter (tiny orders are noise)
    shown = [o for o in pack["orders"] if o["score_a"] >= UNUSUAL_SCORE_A or o["usd"] >= 100]
    orders = sorted(shown, key=lambda o: (-(o["score_a"] >= UNUSUAL_SCORE_A),
                                          -o["prob_b"], o["ts"]))[:MAX_ORDERS]
    for o in orders:
        unusual = o["score_a"] >= UNUSUAL_SCORE_A
        ev.append({"ts": o["ts"], "kind": "order", "id": o["id"], "unusual": unusual,
                   "uncertainty_s": 0, "block": o["block"], "log_index": o["log_index"],
                   "label": (f"{'Unusual' if unusual else 'Same-direction'} order ${o['usd']:,.0f}"
                             f" at {o['price'] * 100:.0f}c, {_before(o['minutes_before'])} "
                             f"before the start")})
    ev.append({"ts": st["ts"], "kind": "move_start", "id": st["id"], "unusual": False,
               "uncertainty_s": 0, "block": st["block"], "log_index": st["log_index"],
               "label": f"Move starts: YES {mv['p_before'] * 100:.0f}c, first trade of the move"})
    for it in pack["news"]["items"][:MAX_NEWS * 2]:
        if it["seen_ts"] >= mv["start_ts"] - 24 * 3600:
            ev.append({"ts": it["seen_ts"], "kind": "news", "id": it["id"], "unusual": False,
                       "uncertainty_s": SEEN_GRANULARITY_S, "url": it["url"],
                       "domain": it["domain"], "match": it["match"], "label": it["title"],
                       "background": it["seen_ts"] < mv["start_ts"] - REACTION_LOOKBACK_S})
    ev.append({"ts": mv["end_ts"], "kind": "move_end", "id": mv["id"], "unusual": False,
               "uncertainty_s": 0,
               "label": f"Move ends: YES {mv['p_end'] * 100:.0f}c "
                        f"({mv['delta_pp']:+.1f} pp)"})
    for lab, secs, key in (("1h", 3600, "p_1h"), ("6h", 6 * 3600, "p_6h")):
        ev.append({"ts": mv["end_ts"] + secs, "kind": "persist", "id": persist_id(pack, lab),
                   "unusual": False, "uncertainty_s": 0,
                   "label": f"{lab} after the end: YES {mv[key] * 100:.0f}c"
                            + ("" if lab == "1h" or mv["p_6h_observed"]
                               else " (data ends sooner)")})
    ev.sort(key=lambda e: (e["ts"], KIND_ORDER[e["kind"]], e["id"]))
    return ev


def headline(pack: dict) -> dict:
    """The one-line statement above the timeline; `claim` is true only when the rule allows it."""
    f = news_facts(pack)
    if in_play(pack):
        return {"claim": False,
                "text": "This move happened during a match: prices follow the play, so headline "
                        "timing says nothing about its cause"}
    if not f["covered"]:
        why = {"out_of_range": "news search not available for this period (GDELT reaches back "
                               "about 3 months)",
               "not_searched": "no news search was run for this move",
               "no_query": "no usable search keywords in the market question",
               "too_general": "the market question gives a single search word, which headlines "
                              "carry at any hour, so none could be tied to this move",
               "error": "the news search returned an error"}
        return {"claim": False, "text": "No news timing: "
                + why.get(pack["news"]["coverage"], "news not searched")}
    if f["n_loose"] and (not f["has_relevant"] or f["lead_s"] > UNCERTAINTY_S):
        return {"claim": False,
                "text": "Headlines naming the subject were seen around the start, none of them "
                        "a close enough match to count as news about this move"}
    if not f["has_relevant"]:
        return {"claim": False,
                "text": "GDELT saw no relevant article from 3 hours before the start onward "
                        "(older coverage, if any, is marked background)"}
    mins = abs(f["lead_s"]) / 60
    if f["trading_before_news"]:
        return {"claim": True,
                "text": f"Trading started {mins:.0f} min before the first news GDELT saw "
                        f"(uncertainty about {UNCERTAINTY_S / 60:.0f} min)"}
    if f["lead_s"] <= 0:
        return {"claim": False,
                "text": f"The first relevant article GDELT saw is {mins:.0f} min before the "
                        f"move started"}
    return {"claim": False,
            "text": f"The first relevant article GDELT saw is {mins:.0f} min after the start, "
                    f"within the timing uncertainty ({UNCERTAINTY_S / 60:.0f} min)"}


def evidence_times(pack: dict) -> dict[str, list[tuple[int, int]]]:
    """Every citable id -> its (timestamp, tolerance in seconds) options; [] if it has no time.
    The move itself has two: its start (the start trade) and its end."""
    mv, st = pack["move"], pack["start_trade"]
    out: dict[str, list[tuple[int, int]]] = {
        mv["id"]: [(mv["start_ts"], 2), (mv["end_ts"], 60)],
        st["id"]: [(st["ts"], 2)],
        persist_id(pack, "1h"): [(mv["end_ts"] + 3600, PERSIST_TOL_S)],
        persist_id(pack, "6h"): [(mv["end_ts"] + 6 * 3600, PERSIST_TOL_S)],
    }
    for o in pack["orders"]:
        out[o["id"]] = [(o["ts"], 2)]
    for w in pack["wallets"]:
        out[w["id"]] = []
    for r in pack["related_moves"]:
        out[r["id"]] = [(r["start_ts"], 60)]
    for it in pack["news"]["items"]:
        out[it["id"]] = [(it["seen_ts"], SEEN_GRANULARITY_S)]
    return out
