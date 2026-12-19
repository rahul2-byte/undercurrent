"""Score GDELT articles against a market: keyword overlap in the title plus time proximity.

Why title-only: the DOC API returns the title, URL, domain and `seendate`, not the body. GDELT
matched the *body* against our query, so a relevant article can have a title that mentions
nothing we searched for; we count those as not relevant (a conservative choice: fewer false
"news-led" calls, more "unclear").

  anchor_frac   share of the query's entity phrases whose words are all in the title
  kw_overlap    share of the keywords found in the title
  score         0.6 * anchor_frac + 0.4 * kw_overlap         (0..1)
  match         strong  all anchors present
                weak    at least half of the anchors and score >= 0.45
                none    otherwise
Time proximity only orders articles of similar relevance; it never makes an article relevant.
"""

from __future__ import annotations

import re
from functools import lru_cache

from undercurrent.news.queries import NewsQuery

_TOKEN = re.compile(r"[a-z0-9]+")
WEAK_SCORE = 0.45


def title_tokens(title: str) -> set[str]:
    toks = set(_TOKEN.findall((title or "").lower().replace("'s", "")))
    return toks | {t[:-1] for t in toks if t.endswith("s") and len(t) > 4}


@lru_cache(maxsize=65536)
def words(term: str) -> tuple[str, ...]:
    """A query word split the way titles are ("saint-germain" -> saint, germain)."""
    return tuple(_TOKEN.findall(term.lower()))


def has_phrase(toks: set[str], phrase: tuple[str, ...]) -> bool:
    return all(w in toks for t in phrase for w in words(t))


def score_article(title: str, q: NewsQuery) -> dict:
    return score_tokens(title_tokens(title), q)


def score_tokens(toks: set[str], q: NewsQuery) -> dict:
    hits = [has_phrase(toks, a) for a in q.anchors]
    anchor_frac = sum(hits) / len(hits) if hits else 0.0
    kw = [k for k in q.keywords if has_phrase(toks, (k,))]
    kw_overlap = len(kw) / len(q.keywords) if q.keywords else 0.0
    score = 0.6 * anchor_frac + 0.4 * kw_overlap
    if anchor_frac == 1.0 and q.anchors:
        match = "strong"
    elif anchor_frac >= 0.5 and score >= WEAK_SCORE:
        match = "weak"
    else:
        match = "none"
    return {"score": round(score, 3), "match": match, "matched": kw}


def proximity(seen_ts: int, start_ts: int) -> float:
    """1 at the move start, falling to 0.5 at 3 hours away (either side)."""
    return 1.0 / (1.0 + abs(seen_ts - start_ts) / (3 * 3600.0))


def rank(articles: list[dict], q: NewsQuery, start_ts: int, keep: int = 8) -> list[dict]:
    """Attach score/match/proximity to each article and keep the best relevant ones."""
    out = []
    for a in articles:
        s = score_article(a["title"], q)
        if s["match"] == "none":
            continue
        out.append({**a, **s, "rank_key": round(s["score"] + 0.2 * proximity(a["seen_ts"],
                                                                              start_ts), 4)})
    out.sort(key=lambda a: (-a["rank_key"], a["seen_ts"], a["url"]))
    return out[:keep]


def lead_seconds(seen_ts: int, start_ts: int) -> int:
    return seen_ts - start_ts
