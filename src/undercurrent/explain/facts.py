"""The facts the rules, the checker and the website all share: lead time and flow, from a pack.

Everything here is a pure function of the evidence pack, so the grounding checker can recompute
exactly what the rule-based explainer saw and judge an LLM's driver against it.

Constants (each is a design choice; docs/methods/explainer.md says why):
  UNCERTAINTY_S   1800  GDELT `seendate` is quantised to 15 minutes and is when the crawler saw
                        the article, which is at or after publication. We allow 15 min for the
                        quantisation and 15 min for typical crawl delay. Trading "clearly" before
                        the news means the first relevant article was seen more than this after
                        the move's start trade.
  REACTION_LOOKBACK_S  3 h  Only articles seen from 3 h before the start count as a possible
                        trigger; older ones are background coverage of an ongoing story.
  FLOW_MIN_USD / FLOW_MIN_RATIO  A pre-move flow signal needs pre-move orders in the top 1%
                        unusual (score_a >= 0.99) worth at least $200 and at least 25% of the
                        USD traded in the move itself.
"""

from __future__ import annotations

UNCERTAINTY_S = 1800
REACTION_LOOKBACK_S = 3 * 3600
SEEN_GRANULARITY_S = 900
UNUSUAL_SCORE_A = 0.99
FLOW_MIN_USD = 200.0
FLOW_MIN_RATIO = 0.25


def flow_facts(pack: dict) -> dict:
    mv = pack["move"]
    unusual = [o for o in pack["orders"] if o["score_a"] >= UNUSUAL_SCORE_A]
    usd = sum(o["usd"] for o in unusual)
    ratio = usd / mv["usd_volume"] if mv["usd_volume"] else 0.0
    signal = bool(unusual) and usd >= FLOW_MIN_USD and ratio >= FLOW_MIN_RATIO
    top = max(unusual, key=lambda o: o["usd"], default=None)
    return {"n_unusual": len(unusual), "unusual_usd": round(usd, 2),
            "flow_ratio": round(ratio, 3), "flow_signal": signal,
            "top_order_id": top["id"] if top else None}


def news_facts(pack: dict) -> dict:
    """Lead time from the news block. `lead_s` = first relevant article seen minus start."""
    news = pack.get("news") or {}
    covered = news.get("coverage") == "gdelt"
    first = news.get("first_relevant")
    strong = news.get("first_strong")
    lead_s = first["lead_s"] if first else None
    loose = news.get("n_loose_around_start", 0) if covered else 0
    # headlines naming the subject around the start mean trading cannot be shown to come first
    clear = lead_s is not None and lead_s > UNCERTAINTY_S and not loose
    return {
        "covered": covered,
        "truncated": bool(news.get("truncated")),
        "n_relevant": news.get("n_relevant_in_frame", 0) if covered else 0,
        "has_relevant": first is not None,
        "n_loose": loose,
        "first_id": first["id"] if first else None,
        "lead_s": lead_s,
        "lead_min": round(lead_s / 60, 1) if lead_s is not None else None,
        "strong_id": strong["id"] if strong else None,
        "strong_lead_s": strong["lead_s"] if strong else None,
        # trading clearly before the first relevant article was seen
        "trading_before_news": bool(clear),
    }


def in_play(pack: dict) -> bool:
    """The move started after its match's scheduled start: the price follows the play, so the
    time of a headline says nothing about the cause."""
    start = pack["move"].get("match_start_ts")
    return start is not None and pack["move"]["start_ts"] >= start


def all_facts(pack: dict) -> dict:
    f = {**news_facts(pack), **flow_facts(pack), "in_play": in_play(pack)}
    if f["in_play"]:
        f["trading_before_news"] = False
    return f
