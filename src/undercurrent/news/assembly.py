"""One shape for the news block of an evidence pack, whichever source found the articles.

Why a shared builder: the DOC API cache and the GKG title index must produce blocks that the
timeline, the rules and the checker read the same way, including the placebo flags that the
evaluation aggregates (does the same rule fire in windows unrelated to the move?).
"""

from __future__ import annotations

import hashlib
from collections.abc import Callable

from undercurrent.explain.facts import REACTION_LOOKBACK_S, UNCERTAINTY_S

KEEP = 8
KEEP_LOOSE = 3
WEEK_S = 7 * 86400
H = 3600
# name -> (from, to) seconds relative to the move start
FRAMES = {
    "3h_before_start": (-REACTION_LOOKBACK_S, -1),
    "placebo_9_12h_before": (-12 * H, -9 * H - 1),
    "placebo_21_24h_before": (-24 * H, -21 * H - 1),
}
NEWS_FRAME = (-REACTION_LOOKBACK_S, UNCERTAINTY_S)


def news_id(url: str) -> str:
    return "news:" + hashlib.sha1(url.encode()).hexdigest()[:10]


def _item(a: dict, start_ts: int) -> dict:
    return {"id": news_id(a["url"]), "url": a["url"], "title": a["title"], "domain": a["domain"],
            "seen_ts": a["seen_ts"], "lead_s": a["seen_ts"] - start_ts, "score": a["score"],
            "match": a["match"], "matched": a["matched"]}


def _hit(arts: list[dict], lo: int, hi: int) -> list[bool]:
    """[any relevant article seen in [lo, hi], any strong one]."""
    inside = [a for a in arts if lo <= a["seen_ts"] <= hi]
    return [bool(inside), any(a["match"] == "strong" for a in inside)]


def placebo_flags(start: int, arts: list[dict], earlier: list[dict] | None,
                  covered: Callable[[int, int], bool]) -> dict:
    """{frame: [relevant, strong]} for the frames that were searched."""
    out = {name: _hit(arts, start + a, start + b) for name, (a, b) in FRAMES.items()
           if covered(start + a, start + b)}
    lo, hi = NEWS_FRAME
    if covered(start + lo, start + hi):
        out["news_frame"] = _hit(arts, start + lo, start + hi)
        if earlier is not None:
            out["news_frame_week_earlier"] = _hit(earlier, start - WEEK_S + lo,
                                                  start - WEEK_S + hi)
    return out


def distinct_titles(arts: list[dict]) -> list[dict]:
    """Drop syndicated copies (same headline), keeping the earliest seen of each."""
    first: dict[str, dict] = {}
    for a in sorted(arts, key=lambda a: (a["seen_ts"], a["url"])):
        first.setdefault(" ".join(a["title"].lower().split()), a)
    keep = {id(a) for a in first.values()}
    return [a for a in arts if id(a) in keep]


def make_block(start: int, ranked: list[dict], extra: dict, n_articles: int, truncated: bool,
               earlier: list[dict] | None = None,
               covered: Callable[[int, int], bool] = lambda lo, hi: True,
               loose: list[dict] | None = None) -> dict:
    """`ranked`: relevant articles, best first. Items are the best KEEP distinct headlines plus
    the first relevant and first strong article of the reaction frame, and the first few `loose`
    ones seen around the start (they never count as relevant)."""
    flags = placebo_flags(start, ranked, earlier, covered)
    unique = distinct_titles(ranked)
    frame = [x for x in unique if x["seen_ts"] >= start - REACTION_LOOKBACK_S]
    by_time = sorted(frame, key=lambda x: (x["seen_ts"], x["url"]))
    first = by_time[0] if by_time else None
    strong = next((x for x in by_time if x["match"] == "strong"), None)
    items = unique[:KEEP]
    for must in (first, strong):
        if must is not None and all(i["url"] != must["url"] for i in items):
            items.append(must)
    lo, hi = start + NEWS_FRAME[0], start + NEWS_FRAME[1]
    around = sorted(distinct_titles([x for x in loose or [] if lo <= x["seen_ts"] <= hi]),
                    key=lambda x: (x["seen_ts"], x["url"]))
    shown = {" ".join(i["title"].lower().split()) for i in items}
    items += [x for x in around if " ".join(x["title"].lower().split()) not in shown][:KEEP_LOOSE]
    items = sorted((_item(i, start) for i in items), key=lambda i: (i["seen_ts"], i["id"]))
    return {**extra, "coverage": "gdelt", "n_articles": n_articles, "truncated": truncated,
            "n_relevant_in_frame": len(frame), "n_loose_around_start": len(around),
            "n_relevant_background": len(unique) - len(frame),
            "first_relevant": _item(first, start) if first else None,
            "first_strong": _item(strong, start) if strong else None,
            "items": items, "placebo": flags}
