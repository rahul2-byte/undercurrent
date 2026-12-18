"""The rule-based explanation: a baseline, and what the website shows without an LLM.

Why a baseline first: an LLM explanation is only worth its cost if it beats something simple
and checkable. These explicit rules also fix the vocabulary (driver labels, evidence ids) that
the LLM output is then held to. The rules read the same facts the grounding checker recomputes.

Driver labels
  news     news-led: a relevant article with a strong title match was seen no later than the
           uncertainty margin after the start (so the news came first or at about the same time)
  flow     flow-led: trading started clearly before any relevant news was seen (or none was
           seen) AND there was unusual same-direction flow before the move
  unclear  anything else: no news coverage, only weak matches, or timing/flow evidence too thin

Rules, in order (first match wins):
  R1 no news coverage                          -> unclear
  R2 strong relevant article, lead <= margin   -> news
  R3 weak relevant article only, lead <= margin-> unclear (weak match is not enough)
  R4 flow signal and (no relevant news, or news clearly after the start) -> flow
  R5 otherwise                                 -> unclear
`confidence` is low for everything: there are no labels yet, so no rule is calibrated; `strength`
records how clear-cut the rule's inputs were.
"""

from __future__ import annotations

from datetime import UTC, datetime

from undercurrent.explain.facts import UNCERTAINTY_S, all_facts
from undercurrent.explain.timeline import persist_id


def _hm(ts: int, secs: bool = False) -> str:
    return datetime.fromtimestamp(ts, UTC).strftime("%H:%M:%S" if secs else "%H:%M")


def decide(facts: dict) -> tuple[str, str]:
    """(driver, rule id)."""
    if not facts["covered"]:
        return "unclear", "R1"
    strong_ok = facts["strong_lead_s"] is not None and facts["strong_lead_s"] <= UNCERTAINTY_S
    if strong_ok:
        return "news", "R2"
    if facts["has_relevant"] and not facts["trading_before_news"]:
        return "unclear", "R3"
    # no relevant article seen is only evidence of "trading first" if the search was not
    # saturated (a full 250-article page may have hidden the relevant ones)
    if facts["flow_signal"] and (facts["has_relevant"] or not facts["truncated"]):
        return "flow", "R4"
    return "unclear", "R5"


def explain(pack: dict) -> dict:
    mv, st = pack["move"], pack["start_trade"]
    f = all_facts(pack)
    driver, rule = decide(f)
    news = pack["news"]
    first = news.get("first_relevant")
    direction = "rose" if mv["direction"] == "up" else "fell"
    ids: list[str] = [mv["id"], st["id"]]
    timeline: list[dict] = [{
        "ts": st["ts"], "claim": "The move starts with this trade.", "evidence_ids": [st["id"]]}]
    s1 = (f"The YES price {direction} {abs(mv['delta_pp']):.1f} pp "
          f"({mv['p_before'] * 100:.0f}c to {mv['p_end'] * 100:.0f}c) starting with the trade at "
          f"{_hm(st['ts'], True)} UTC [{st['id']}] in move [{mv['id']}].")
    caveats = ["GDELT seen times are quantised to 15 minutes and are at or after publication.",
               "A match on article titles is a keyword match, not proof the article is about the "
               "market's question."]
    if driver == "news":
        a = next(i for i in news["items"] if i["id"] == f["strong_id"])
        rel = ("before" if a["lead_s"] < 0 else "at about the same time as")
        s2 = (f"A matching article, \"{a['title']}\" ({a['domain']}), was seen around "
              f"{_hm(a['seen_ts'])} UTC +/-15 min [{a['id']}], {rel} the start, so the move is "
              f"consistent with a reaction to news.")
        timeline.append({"ts": a["seen_ts"], "claim": "First strong-match article seen.",
                         "evidence_ids": [a["id"]]})
        ids.append(a["id"])
    elif driver == "flow":
        top = next(o for o in pack["orders"] if o["id"] == f["top_order_id"])
        if first:
            tail = (f"the first relevant article GDELT saw came {f['lead_min']:.0f} min after "
                    f"the start [{first['id']}]")
            ids.append(first["id"])
            timeline.append({"ts": first["seen_ts"], "claim": "First relevant article seen.",
                             "evidence_ids": [first["id"]]})
        else:
            tail = "GDELT saw no relevant article in the search window"
        s2 = (f"{f['n_unusual']} unusual same-direction order(s) worth ${f['unusual_usd']:,.0f} "
              f"came in the 6 hours before, the largest ${top['usd']:,.0f} at "
              f"{_hm(top['ts'], True)} UTC [{top['id']}]; {tail}. Trading preceded the news we "
              f"can see, which is consistent with flow-led price discovery but does not show "
              f"who traded or why.")
        timeline.append({"ts": top["ts"], "claim": "Largest unusual order before the move.",
                         "evidence_ids": [top["id"]]})
        ids.append(top["id"])
    else:
        why = {
            "R1": "there is no news coverage for this move "
                  f"({news.get('coverage', 'none').replace('_', ' ')})",
            "R3": "the only relevant articles are weak title matches",
            "R5": "neither a strong news match nor a clear unusual-flow signal was found",
        }[rule]
        s2 = f"No driver is claimed because {why}."
    ret = mv["retained"]
    if mv["p_6h_observed"]:
        p6 = persist_id(pack, "6h")
        s3 = (f"Six hours later the price held {max(ret, 0) * 100:.0f}% of the move "
              f"({mv['p_6h'] * 100:.0f}c) [{p6}].")
        ids.append(p6)
        timeline.append({"ts": mv["end_ts"] + 6 * 3600, "claim": "Price six hours after the end.",
                         "evidence_ids": [p6]})
    else:
        s3 = "The data ends before six hours of follow-up exist."
    strength = {"news": "strong" if f["strong_lead_s"] is not None and f["strong_lead_s"] <= 0
                else "moderate", "flow": "moderate", "unclear": "none"}[driver]
    return {
        "source": "rules", "rule": rule, "driver": driver, "confidence": "low",
        "strength": strength, "summary": " ".join([s1, s2, s3]),
        "timeline": sorted(timeline, key=lambda t: t["ts"]), "caveats": caveats,
        "cited_ids": sorted(set(ids)), "facts": f,
    }
