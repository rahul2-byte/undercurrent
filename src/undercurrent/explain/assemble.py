"""Attach news to a base pack: from the GKG title index, else the DOC API cache.

The news block of a pack:
  coverage  gdelt        the window was searched
            out_of_range election_2024 predates the DOC API and is not in the title index
            not_searched neither the title index nor a cached DOC search covers the move
            no_query     the question gave no usable keywords
            error        the DOC API answered with an error message
  source    gkg_raw      title-only match over GDELT's raw 15-minute files (English feed);
                         files_present/files_expected say how much of the window was there
            doc_api      GDELT DOC API search (body matched by GDELT, title scored by us)
  truncated the search may have missed articles (files missing around the move, or a full
            250-article DOC page), so "no article seen" is not evidence
  items     up to 8 relevant headlines (best by relevance, always including the first one seen)
  first_relevant / first_strong   the earliest relevant / strong-match article seen in the
            reaction frame (from 3 h before the start to the end of the search window)
  placebo   whether the rule also fires in windows unrelated to the move (news/assembly.py)
"""

from __future__ import annotations

import json

from undercurrent import config
from undercurrent.news.assembly import make_block
from undercurrent.news.gdelt import cache_path
from undercurrent.news.queries import build_query
from undercurrent.news.relevance import rank
from undercurrent.news.run import DOC_COVERAGE_START, news_window


def build_news_block(pack: dict, matches: dict[str, dict] | None = None) -> dict:
    """`matches`: news.match.read_matches(); preferred over the DOC cache when it has the move."""
    mv = pack["move"]
    start = mv["start_ts"]
    q = build_query(mv["question"], mv["event_title"])
    if matches and pack["move_id"] in matches:
        return matches[pack["move_id"]]
    in_doc_range = mv["window"] == "recent_2026" and start >= DOC_COVERAGE_START
    indexed = config.gkg_dir().exists()
    if q is None and (in_doc_range or indexed):
        return {"coverage": "no_query", "items": []}
    if not in_doc_range:
        return {"coverage": "not_searched" if indexed else "out_of_range", "items": []}
    a, b = news_window(start)
    path = cache_path(q.query, a, b)
    base = {"query": q.query, "window": [a, b], "source": "doc_api"}
    if not path.exists():
        return {**base, "coverage": "not_searched", "items": []}
    res = json.loads(path.read_text())
    if res.get("error"):
        return {**base, "coverage": "error", "error": res["error"], "items": []}
    ranked = rank(res["articles"], q, start, keep=10**9)
    return make_block(start, ranked, base, n_articles=len(res["articles"]),
                      truncated=bool(res.get("truncated")),
                      covered=lambda lo, hi: lo >= a and hi <= b)
