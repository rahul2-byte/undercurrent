"""Evaluation of the explainer: automatic checks now, hand-label accuracy when labels exist.

There are no ground-truth causes for market moves, so three kinds of evidence are reported and
kept apart:
 (a) automatic, label-free: grounding of the rule-based output (citation validity, timestamp
     grounding, driver consistency), the driver-label distribution, lead-time statistics, and a
     placebo check on news: how often a relevant article is also found in 3-hour windows that
     have nothing to do with the move. If "relevant news exists" is almost as common in the
     placebo window, finding news near a move says little;
 (b) a hand-label set: 100 moves stratified by driver label and kind, exported to
     docs/labeling/explainer_review.csv with empty `label_driver` / `label_notes`;
 (c) `score_labels`: once the CSV is filled, driver accuracy of the rules (and of the LLM when
     its outputs exist) next to two trivial baselines (majority label, always "unclear").
LLM numbers are pending credentials; accuracy numbers are pending labels. Nothing here invents
either.
"""

from __future__ import annotations

import csv
import hashlib
import json
import statistics
from collections import Counter, defaultdict
from datetime import UTC, datetime
from pathlib import Path

from undercurrent import config
from undercurrent.explain.facts import in_play
from undercurrent.news import gkg
from undercurrent.news.assembly import FRAMES
from undercurrent.news.match import GKG_RULE, split_of

DRIVERS = ("news", "flow", "unclear")
REVIEW_N = 100
REVIEW_FIELDS = ["move_id", "window", "kind", "question", "event_title", "start_utc", "delta_pp",
                 "usd_volume", "news_coverage", "evidence_summary", "rule_driver", "rule_id",
                 "rule_summary", "page", "label_driver", "label_notes"]


def _pct(x: float | None) -> float | None:
    return None if x is None else round(100 * x, 1)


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


def llm_summary(outputs: list[dict]) -> dict:
    if not outputs:
        return {"status": "pending credentials: no LLM run yet", "n": 0}
    ok = [o for o in outputs if o.get("status") == "ok"]
    g = [o["grounding"] for o in ok]
    cit = sum(x["n_citations"] for x in g)
    tl = sum(x["n_timeline"] for x in g)
    return {"status": "run", "n": len(outputs), "n_ok": len(ok),
            "driver_distribution": dict(Counter(o["output"]["driver"] for o in ok)),
            "citation_validity": _share(sum(x["n_valid_citations"] for x in g), cit),
            "timestamp_grounding": _share(sum(x["n_timeline_grounded"] for x in g), tl),
            "driver_consistent": _share(sum(x["driver_consistent"] for x in g), len(g))}


def evaluate(rows: list[dict], packs: list[dict], llm_outputs: list[dict] | None = None) -> dict:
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
            "title_rule": GKG_RULE,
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
        "llm": llm_summary(llm_outputs or []),
        "hand_labels": labels_status(),
    }
    return res


def labels_status() -> dict:
    path = config_review_csv()
    if not path.exists():
        return {"status": "pending: review CSV not exported", "n_labeled": 0}
    scored = score_labels(path)
    return scored


def config_review_csv() -> Path:
    here = Path(__file__).resolve()
    for parent in here.parents:
        if (parent / "docs" / "labeling").is_dir():
            return parent / "docs" / "labeling" / "explainer_review.csv"
    return Path("docs/labeling/explainer_review.csv")


def _evidence_summary(p: dict) -> str:
    f = p["rule_explanation"]["facts"]
    parts = []
    if f.get("in_play"):
        parts.append("move during the match")
    if f["covered"]:
        first = p["news"]["first_relevant"]
        parts.append(f"news: {f['n_relevant']} relevant, first lead "
                     f"{f['lead_min']} min" if first else "news: none relevant")
        if first:
            parts.append(f"first: {first['domain']} '{first['title'][:80]}'")
    else:
        parts.append(f"news: {p['news']['coverage']}")
    parts.append(f"flow: {f['n_unusual']} unusual pre-move orders, ${f['unusual_usd']:,.0f} "
                 f"({f['flow_ratio'] * 100:.0f}% of move USD)")
    mv = p["move"]
    parts.append(f"kept {mv['retained'] * 100:.0f}% after 6h" if mv["p_6h_observed"] else "")
    return " | ".join(x for x in parts if x)


def export_review(packs: list[dict], path: Path | None = None, n: int = REVIEW_N) -> dict:
    """Stratified sample (driver x kind). Moves with a GDELT search are preferred, because only
    those give the labeller news evidence to compare against; deterministic by hash."""
    strata: dict[tuple, list[dict]] = defaultdict(list)
    for p in packs:
        e = p["rule_explanation"]
        strata[(e["driver"], p["move"]["kind"])].append(p)
    for v in strata.values():
        v.sort(key=lambda p: (p["news"]["coverage"] != "gdelt",
                              hashlib.sha1(p["move_id"].encode()).hexdigest()))
    keys = sorted(strata)
    take = {k: 0 for k in keys}
    left = n
    while left > 0 and any(take[k] < len(strata[k]) for k in keys):
        for k in keys:
            if left > 0 and take[k] < len(strata[k]):
                take[k] += 1
                left -= 1
    chosen = [p for k in keys for p in strata[k][: take[k]]]
    path = path or config_review_csv()
    path.parent.mkdir(parents=True, exist_ok=True)
    with open(path, "w", newline="") as f:
        w = csv.DictWriter(f, REVIEW_FIELDS)
        w.writeheader()
        for p in sorted(chosen, key=lambda p: p["move_id"]):
            mv, e = p["move"], p["rule_explanation"]
            w.writerow({
                "move_id": p["move_id"], "window": mv["window"], "kind": mv["kind"],
                "question": mv["question"], "event_title": mv["event_title"],
                "start_utc": datetime.fromtimestamp(mv["start_ts"], UTC).strftime(
                    "%Y-%m-%d %H:%M:%S"),
                "delta_pp": round(mv["delta_pp"], 1), "usd_volume": round(mv["usd_volume"]),
                "news_coverage": p["news"]["coverage"], "evidence_summary": _evidence_summary(p),
                "rule_driver": e["driver"], "rule_id": e["rule"], "rule_summary": e["summary"],
                "page": f"http://localhost:5176/moves/{p['move_id']}",
                "label_driver": "", "label_notes": ""})
    return {"path": str(path), "n": len(chosen),
            "per_stratum": {f"{d}/{k}": v for (d, k), v in take.items()}}


def score_labels(path: Path, llm_outputs: list[dict] | None = None) -> dict:
    """Accuracy of the rule-based driver (and the LLM's) against the hand labels in the CSV."""
    with open(path, newline="") as f:
        rows = list(csv.DictReader(f))
    lab = [r for r in rows if r["label_driver"].strip().lower() in DRIVERS]
    if not lab:
        return {"status": "pending labels: fill label_driver (news|flow|unclear) in "
                          "docs/labeling/explainer_review.csv", "n_labeled": 0,
                "n_rows": len(rows)}
    y = [r["label_driver"].strip().lower() for r in lab]
    pred = [r["rule_driver"] for r in lab]
    acc = sum(a == b for a, b in zip(y, pred, strict=True)) / len(y)
    majority = Counter(y).most_common(1)[0]
    conf = Counter(zip(y, pred, strict=True))
    out = {
        "status": "scored", "n_labeled": len(lab), "label_distribution": dict(Counter(y)),
        "rules_accuracy": round(acc, 4),
        "baseline_always_unclear": round(y.count("unclear") / len(y), 4),
        "baseline_majority_label": {"label": majority[0], "accuracy": round(majority[1] / len(y),
                                                                          4)},
        "confusion_label_vs_rules": {f"{a}->{b}": c for (a, b), c in sorted(conf.items())},
        "note": "The review sample is stratified by the rules' own output, so accuracy here is "
                "not accuracy on the whole universe; per-class precision is the fair number.",
        "rules_precision_by_class": {
            d: _share(sum(1 for a, b in zip(y, pred, strict=True) if a == d and b == d),
                      sum(1 for b in pred if b == d)) for d in DRIVERS},
    }
    if llm_outputs:
        by_id = {o["move_id"]: o["output"]["driver"] for o in llm_outputs
                 if o.get("status") == "ok"}
        pairs = [(r["label_driver"].strip().lower(), by_id[r["move_id"]]) for r in lab
                 if r["move_id"] in by_id]
        out["llm_accuracy"] = (round(sum(a == b for a, b in pairs) / len(pairs), 4)
                               if pairs else None)
        out["llm_n_scored"] = len(pairs)
    else:
        out["llm_accuracy"] = "pending credentials"
    return out


def write_eval(res: dict) -> Path:
    p = config.explainer_eval_path()
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(json.dumps(res, indent=1))
    return p
