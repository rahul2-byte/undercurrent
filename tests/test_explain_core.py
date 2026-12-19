"""Rules, timeline and grounding checker on synthetic packs (no data files needed)."""

from __future__ import annotations

from datetime import UTC, datetime

from explain_fixtures import START, article, base_pack, news, order, pack

from undercurrent.explain import grounding
from undercurrent.explain.facts import UNCERTAINTY_S
from undercurrent.explain.pack import match_start
from undercurrent.explain.run import finish_pack
from undercurrent.explain.timeline import evidence_times


def test_news_led_when_strong_article_seen_before_the_start():
    p = pack(items=[article(1, -3600)])
    e = p["rule_explanation"]
    assert (e["driver"], e["rule"]) == ("news", "R2")
    assert "news:0000000001" in e["cited_ids"]
    assert not p["headline"]["claim"]
    assert e["grounding"]["ok"]


def test_news_within_the_uncertainty_margin_after_start_is_still_news_led():
    p = pack(items=[article(1, UNCERTAINTY_S - 60)])
    assert p["rule_explanation"]["driver"] == "news"
    assert not p["headline"]["claim"] and "uncertainty" in p["headline"]["text"]


def test_flow_led_when_unusual_orders_precede_clearly_later_news():
    p = pack(orders=[order()], items=[article(1, 45 * 60)])
    e = p["rule_explanation"]
    assert (e["driver"], e["rule"]) == ("flow", "R4")
    assert p["headline"]["claim"] and "45 min before the first news" in p["headline"]["text"]
    assert e["grounding"]["ok"] and e["facts"]["lead_min"] == 45.0
    assert "insider" not in e["summary"].lower()


def test_flow_without_any_news_needs_a_complete_search():
    assert pack(orders=[order()])["rule_explanation"]["driver"] == "flow"
    p = pack(orders=[order()], truncated=True)
    assert p["rule_explanation"]["driver"] == "unclear"  # a full page may hide the news


def test_unclear_cases():
    assert pack(items=[article(1, 7200)])["rule_explanation"]["rule"] == "R5"  # no flow signal
    assert pack(coverage="out_of_range", orders=[order()])["rule_explanation"]["rule"] == "R1"
    weak = pack(items=[article(1, -600, match="weak")])
    assert weak["rule_explanation"]["rule"] == "R3"
    small = pack(orders=[order(usd=50.0)], items=[article(1, 7200)])  # flow below the minimum
    assert small["rule_explanation"]["driver"] == "unclear"
    ordinary = pack(orders=[order(score_a=0.9)], items=[article(1, 7200)])
    assert ordinary["rule_explanation"]["driver"] == "unclear"


def test_timeline_is_sorted_and_marks_unusual_orders():
    p = pack(orders=[order(1), order(2, score_a=0.5, minutes_before=60)],
             items=[article(1, 45 * 60)])
    tl = p["timeline"]
    assert [e["ts"] for e in tl] == sorted(e["ts"] for e in tl)
    kinds = [e["kind"] for e in tl]
    assert kinds.index("move_start") < kinds.index("move_end") < kinds.index("news")
    assert {e["id"]: e["unusual"] for e in tl if e["kind"] == "order"} == {
        "order:880:1": True, "order:880:2": False}
    assert next(e for e in tl if e["kind"] == "news")["uncertainty_s"] == 900
    assert next(e for e in tl if e["kind"] == "move_start")["block"] == 900


def test_headline_neutral_without_news_coverage():
    h = pack(coverage="out_of_range")["headline"]
    assert not h["claim"] and "3 months" in h["text"]


def _expl(**kw):
    base = {"summary": "x [move:mv0000000000001]", "driver": "unclear", "confidence": "low",
            "timeline": [], "caveats": []}
    return {**base, **kw}


def test_checker_catches_invented_ids_and_shifted_timestamps():
    p = pack(orders=[order()], items=[article(1, 45 * 60)])
    ok = _expl(driver="flow", timeline=[
        {"ts": START, "claim": "start", "evidence_ids": ["trade:900:5"]},
        {"ts": START + 45 * 60 + 400, "claim": "news (within 15 min)",
         "evidence_ids": ["news:0000000001"]}])
    g = grounding.check(ok, p)
    assert g["ok"] and g["timestamp_grounding"] == 1.0 and g["citation_validity"] == 1.0

    bad = _expl(driver="flow", summary="see [news:9999999999] and [move:mv0000000000001]",
                timeline=[{"ts": START + 5, "claim": "start", "evidence_ids": ["trade:900:5"]},
                          {"ts": START, "claim": "ghost", "evidence_ids": ["order:1:1"]},
                          {"ts": START, "claim": "wallet only", "evidence_ids": ["wallet:0xaaa"]}])
    g = grounding.check(bad, p)
    assert not g["ok"]
    assert g["n_valid_citations"] < g["n_citations"]
    assert g["n_timeline_grounded"] == 0 and g["clean_timeline"] == []
    assert any("unknown evidence id" in f for f in g["flags"])


def test_checker_driver_consistency():
    news_first = pack(items=[article(1, -600)])
    assert not grounding.check(_expl(driver="flow"), news_first)["driver_consistent"]
    late = pack(orders=[order()], items=[article(1, 7200)])
    assert not grounding.check(_expl(driver="news"), late)["driver_consistent"]
    assert grounding.check(_expl(driver="flow"), late)["driver_consistent"]
    assert grounding.check(_expl(driver="unclear"), late)["driver_consistent"]
    no_cov = pack(coverage="out_of_range", orders=[order()])
    assert not grounding.check(_expl(driver="flow"), no_cov)["driver_consistent"]
    weak_only = pack(items=[article(1, -600, match="weak")])
    assert not grounding.check(_expl(driver="news"), weak_only)["driver_consistent"]
    strong_first = pack(items=[article(1, -600)])
    assert grounding.check(_expl(driver="news"), strong_first)["driver_consistent"]


def test_evidence_times_cover_every_cited_kind():
    p = pack(orders=[order()], items=[article(1, 600)])
    ev = evidence_times(p)
    assert ev["wallet:0xaaa"] == [] and ev["trade:900:5"] == [(START, 2)]
    assert {"move:mv0000000000001", "order:880:1", "news:0000000001"} <= set(ev)


def test_match_start_comes_from_a_dated_slug_and_its_end_date():
    at = datetime(2026, 11, 30, 0, 30, tzinfo=UTC)
    assert match_start("nba-lal-hou-2026-11-30", at.replace(day=30)) == int(at.timestamp())
    day = int(datetime(2026, 11, 10, tzinfo=UTC).timestamp())
    assert match_start("bkjpn-chi-osa-2026-11-10", datetime(2026, 11, 17, tzinfo=UTC)) == day
    assert match_start("sea-a-b-2026-11-10-more-markets", None) == day
    assert match_start("bitcoin-above-on-november-30", at) is None
    assert match_start(None, at) is None


def test_a_move_during_a_match_claims_no_driver():
    base = base_pack(orders=[order()])
    base["move"]["match_start_ts"] = START - 1800
    done = finish_pack(base, news([article(1, -600)]))
    e = done["rule_explanation"]
    assert (e["driver"], e["rule"]) == ("unclear", "R7") and e["grounding"]["ok"]
    assert "during a match" in done["headline"]["text"] and not done["headline"]["claim"]
    assert not grounding.check(_expl(driver="news"), done)["driver_consistent"]
    base["move"]["match_start_ts"] = START + 3600  # the move came before the match
    assert finish_pack(base, news([article(1, -600)]))["rule_explanation"]["driver"] == "news"
