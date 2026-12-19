"""Grounding checker: is every claim in an explanation backed by the evidence pack?

It runs on every explanation, rule-based or LLM, and checks three things mechanically:
 1. citation validity   every evidence id cited (in `timeline[].evidence_ids` or as [id] in the
                        summary text) exists in the pack's id set;
 2. timestamp grounding every timeline `ts` is within tolerance of the timestamp of at least one
                        id it cites (trades/orders 2 s, news 15 min, persistence 60 s); a
                        timeline entry citing nothing with a timestamp is not grounded;
 3. driver consistency  the claimed driver agrees with the lead-time facts recomputed from the
                        pack (news needs relevant news not clearly after the start; flow needs
                        trading clearly before the news seen, or none seen, and some flow).
Why mechanical: a model can write a fluent, wrong sentence. These checks catch invented ids,
shifted times and a driver the facts contradict, without a second model. They do not check that a
sentence's meaning matches the evidence, so the hand-label review (evaluate.py) still matters.
Ungrounded timeline entries are dropped from `clean`; ungrounded ids in the summary are flagged.
"""

from __future__ import annotations

import re

from undercurrent.explain.facts import UNCERTAINTY_S, all_facts
from undercurrent.explain.timeline import evidence_times

_CITE = re.compile(r"\[((?:move|trade|order|wallet|news|persist):[^\]\s]+)\]")
DRIVERS = ("news", "flow", "unclear")


def check(expl: dict, pack: dict) -> dict:
    ev = evidence_times(pack)
    flags: list[str] = []
    cited: list[str] = list(_CITE.findall(expl.get("summary", "")))
    for t in expl.get("timeline", []):
        cited += list(t.get("evidence_ids", []))
    valid = [c for c in cited if c in ev]
    bad = sorted({c for c in cited if c not in ev})
    if bad:
        flags.append("unknown evidence id(s): " + ", ".join(bad))

    clean_tl, n_ts, n_ts_ok = [], 0, 0
    for t in expl.get("timeline", []):
        n_ts += 1
        ids = [i for i in t.get("evidence_ids", []) if i in ev]
        options = [o for i in ids for o in ev[i]]
        ok = bool(ids) and len(ids) == len(t.get("evidence_ids", [])) and any(
            abs(t["ts"] - ts) <= tol for ts, tol in options)
        if ok:
            n_ts_ok += 1
            clean_tl.append(t)
        else:
            flags.append(f"timeline entry at ts={t.get('ts')} is not grounded")

    f = all_facts(pack)
    d = expl.get("driver")
    if d == "news":
        # Same bar as rule R2: a STRONG title match seen no later than the timing margin after
        # the start. Weak matches alone never support "news-led" (rule R3 says unclear).
        consistent = (f["strong_lead_s"] is not None and f["strong_lead_s"] <= UNCERTAINTY_S
                      and not f["trading_before_news"] and not f["in_play"])
    elif d == "flow":
        consistent = (f["covered"] and f["flow_signal"] and not f["n_loose"] and not f["in_play"]
                      and (f["trading_before_news"] or not f["has_relevant"]))
    else:
        consistent = d == "unclear"
    if not consistent:
        flags.append(f"driver '{d}' is not consistent with the lead-time facts")
    return {
        "n_citations": len(cited), "n_valid_citations": len(valid),
        "citation_validity": (len(valid) / len(cited)) if cited else None,
        "n_timeline": n_ts, "n_timeline_grounded": n_ts_ok,
        "timestamp_grounding": (n_ts_ok / n_ts) if n_ts else None,
        "driver_consistent": bool(consistent), "ok": not flags, "flags": flags,
        "clean_timeline": clean_tl,
    }
