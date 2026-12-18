"""Attach news to a base pack: read the GDELT cache, score articles, find the lead time.

The news block of a pack:
  coverage  gdelt        the window was searched (cache hit, or answered without error)
            out_of_range election_2024 predates the DOC API's ~3 month reach
            not_searched in range but outside the top-N pass
            no_query     the question gave no usable keywords
            error        GDELT answered with an error message
  items     up to 8 relevant articles (best by relevance, always including the first one seen)
  first_relevant / first_strong   the earliest relevant / strong-match article seen in the
            reaction frame (from 3 h before the start to the end of the search window)
"""

from __future__ import annotations

import hashlib
import json

from undercurrent.explain.facts import REACTION_LOOKBACK_S
from undercurrent.news.gdelt import cache_path
from undercurrent.news.queries import build_query
from undercurrent.news.relevance import rank
from undercurrent.news.run import DOC_COVERAGE_START, news_window

KEEP = 8


def news_id(url: str) -> str:
    return "news:" + hashlib.sha1(url.encode()).hexdigest()[:10]


def _item(a: dict, start_ts: int) -> dict:
    return {"id": news_id(a["url"]), "url": a["url"], "title": a["title"], "domain": a["domain"],
            "seen_ts": a["seen_ts"], "lead_s": a["seen_ts"] - start_ts, "score": a["score"],
            "match": a["match"], "matched": a["matched"]}


def build_news_block(pack: dict) -> dict:
    mv = pack["move"]
    start = mv["start_ts"]
    if mv["window"] != "recent_2026" or start < DOC_COVERAGE_START:
        return {"coverage": "out_of_range", "items": []}
    q = build_query(mv["question"], mv["event_title"])
    if q is None:
        return {"coverage": "no_query", "items": []}
    a, b = news_window(start)
    path = cache_path(q.query, a, b)
    base = {"query": q.query, "window": [a, b]}
    if not path.exists():
        return {**base, "coverage": "not_searched", "items": []}
    res = json.loads(path.read_text())
    if res.get("error"):
        return {**base, "coverage": "error", "error": res["error"], "items": []}
    ranked_all = rank(res["articles"], q, start, keep=10**9)
    frame = [x for x in ranked_all if x["seen_ts"] >= start - REACTION_LOOKBACK_S]
    frame_by_time = sorted(frame, key=lambda x: (x["seen_ts"], x["url"]))
    first = frame_by_time[0] if frame_by_time else None
    strong = next((x for x in frame_by_time if x["match"] == "strong"), None)
    items = ranked_all[:KEEP]
    for must in (first, strong):
        if must is not None and all(i["url"] != must["url"] for i in items):
            items.append(must)
    items = sorted((_item(i, start) for i in items), key=lambda i: (i["seen_ts"], i["id"]))
    return {
        **base, "coverage": "gdelt", "n_articles": len(res["articles"]),
        "truncated": bool(res.get("truncated")), "n_relevant_in_frame": len(frame),
        "n_relevant_background": len(ranked_all) - len(frame),
        "first_relevant": _item(first, start) if first else None,
        "first_strong": _item(strong, start) if strong else None,
        "items": items,
    }
