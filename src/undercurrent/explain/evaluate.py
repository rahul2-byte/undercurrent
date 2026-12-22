"""Evaluation of the explainer: automatic checks that need no labels.

There are no ground-truth causes for market moves, so this reports what can be checked: grounding
of the text (citations, timestamps, driver consistency), how often each driver is given, lead
times, and a placebo check on news: how often a relevant article is also found in windows that
have nothing to do with the move. If that is almost as common, finding news near a move says
little.
"""

from __future__ import annotations

import statistics
from collections import Counter, defaultdict
from datetime import UTC, datetime

from undercurrent.explain.facts import in_play
from undercurrent.news import gkg
from undercurrent.news.assembly import FRAMES
from undercurrent.news.match import RULE, split_of


def _share(n: int, d: int) -> float | None:
    return round(n / d, 4) if d else None


def _quantiles(xs: list[float]) -> dict:
    if not xs:
        return {"n": 0}
    s = sorted(xs)
    q = lambda p: round(s[min(len(s) - 1, int(p * len(s)))], 1)  # noqa: E731
    return {"n": len(s), "median": round(statistics.median(s), 1), "p25": q(0.25), "p75": q(0.75)}


def _placebo_rates(packs: list[dict]) -> dict:
    flags = [p["news"]["placebo"] for p in packs]
    out: dict = {"n_moves": len(flags)}
    for name in [*FRAMES, "news_frame"]:
        have = [f[name] for f in flags if name in f]
        out[name] = {"n": len(have), "relevant": _share(sum(h[0] for h in have), len(have)),
                     "strong": _share(sum(h[1] for h in have), len(have))}
    pair = [(f["news_frame"], f["news_frame_week_earlier"]) for f in flags
            if "news_frame_week_earlier" in f]
    out["same_frame_week_earlier"] = {
        "n": len(pair),
        "real_strong": _share(sum(r[1] for r, _ in pair), len(pair)),
        "week_earlier_strong": _share(sum(e[1] for _, e in pair), len(pair)),
        "real_relevant": _share(sum(r[0] for r, _ in pair), len(pair)),
        "week_earlier_relevant": _share(sum(e[0] for _, e in pair), len(pair)),
    }
    return out


def placebo(packs: list[dict]) -> dict:
    """How often a relevant (or strong) article is found in the 3 h before the start, against
    windows that have nothing to do with the move: 9-12 h and 21-24 h before it, and the news
    frame (-3 h to +30 min) a week earlier. `report_split` is the half of events that was not
    used to choose the title rule (news/match.py). Moves during a match are left out: the news
    rule is not applied to them."""
    have = [p for p in packs if p["news"]["coverage"] == "gdelt" and "placebo" in p["news"]
            and not in_play(p)]
    report = [p for p in have if split_of(p) == "report"]
    out = {"all": _placebo_rates(have), "report_split": _placebo_rates(report),
           # match markets get previews only around their own match day, so a week earlier is
           # an easy control for them: the two kinds are shown apart
           "report_split_match": _placebo_rates(
               [p for p in report if p["move"].get("match_start_ts") is not None]),
           "report_split_other": _placebo_rates(
               [p for p in report if p["move"].get("match_start_ts") is None])}
    for w in sorted({p["move"]["window"] for p in have}):
        out[w] = _placebo_rates([p for p in have if p["move"]["window"] == w])
    return out


def evaluate(rows: list[dict], packs: list[dict]) -> dict:
    n = len(rows)
    searched = [r for r in rows if r["coverage"] == "gdelt"]
    # lead times only where headline timing can mean something: not during a match
    timed = [r for r in searched if not r.get("in_play")]
    with_news = [r for r in timed if r["has_news"]]
    clear = [r for r in with_news if r["trading_before_news"]]
    before = [r for r in with_news if r["lead_min"] is not None and r["lead_min"] <= 0]
    by_kind = defaultdict(Counter)
    for r in rows:
        by_kind[f"{r['window']}/{r['kind']}"][r["driver"]] += 1
    cit = sum(r["n_citations"] for r in rows)
    tl = sum(r["n_timeline"] for r in rows)
    res = {
        "generated_at": datetime.now(UTC).isoformat(timespec="seconds"),
        "universe": {"n_moves": n, "by_window_kind": dict(Counter(
            f"{r['window']}/{r['kind']}" for r in rows))},
        "news_coverage": {
            "by_status": dict(Counter(r["coverage"] for r in rows)),
            "by_source": dict(Counter(r.get("news_source") or "none" for r in searched)),
            "by_window_status": dict(Counter(f"{r['window']}/{r['coverage']}" for r in rows)),
            "title_rule": RULE,
            "title_index": gkg.coverage(),
            "share_with_relevant_news_by_window": {
                w: _share(sum(1 for r in searched if r["window"] == w and r["has_news"]),
                          sum(1 for r in searched if r["window"] == w))
                for w in sorted({r["window"] for r in searched})},
            "n_searched": len(searched),
            "share_with_relevant_news": _share(sum(r["has_news"] for r in searched),
                                               len(searched)),
            "n_searched_in_play": len(searched) - len(timed),
            "searched_by_kind": dict(Counter(r["kind"] for r in searched)),
            "share_with_relevant_news_by_kind": {
                k: _share(sum(1 for r in searched if r["kind"] == k and r["has_news"]),
                          sum(1 for r in searched if r["kind"] == k))
                for k in sorted({r["kind"] for r in searched})},
            "share_truncated_search": _share(sum(r["truncated"] for r in searched), len(searched)),
        },
        "lead_time": {
            "definition": "first relevant article seen minus move start; positive = news after "
                          "the first trade",
            "minutes_all_with_news": _quantiles([r["lead_min"] for r in with_news]),
            "n_moves": len(timed),
            "share_trading_clearly_before_news": _share(len(clear), len(timed)),
            "share_trading_clearly_before_news_among_with_news": _share(len(clear),
                                                                        len(with_news)),
            "share_news_seen_before_start": _share(len(before), len(timed)),
            "minutes_when_trading_first": _quantiles([r["lead_min"] for r in clear]),
            "by_window": {w: _quantiles([r["lead_min"] for r in with_news if r["window"] == w])
                          for w in sorted({r["window"] for r in with_news})},
        },
        "driver_distribution": {
            "all": dict(Counter(r["driver"] for r in rows)),
            "searched": dict(Counter(r["driver"] for r in searched)),
            "by_window_kind": {k: dict(v) for k, v in sorted(by_kind.items())},
            "rule_ids": dict(Counter(r["rule"] for r in rows)),
            "flow_signal_share": _share(sum(r["flow_signal"] for r in rows), n),
            "in_play_share": _share(sum(bool(r.get("in_play")) for r in rows), n),
        },
        "placebo_news_rate": placebo(packs),
        "grounding_rule_based": {
            "n_citations": cit, "citation_validity": _share(
                sum(round((r["citation_validity"] or 0) * r["n_citations"]) for r in rows), cit),
            "n_timeline_entries": tl, "timestamp_grounding": _share(
                sum(r["n_timeline_grounded"] for r in rows), tl),
            "driver_consistent": _share(sum(r["driver_consistent"] for r in rows), n),
            "note": "Rule-based text is generated from the same facts the checker recomputes, "
                    "so ~100% is expected: this is a regression test of the template and checker, "
                    "not evidence of explanatory quality.",
        },
    }
    return res
