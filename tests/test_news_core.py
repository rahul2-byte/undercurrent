"""News side of the explainer: query building, relevance scoring and the GDELT client
(throttle, 429 back-off, cache) with a fake HTTP opener. No network."""

from __future__ import annotations

import json

import pytest

from undercurrent import config
from undercurrent.news import gdelt
from undercurrent.news.queries import build_query, entity_phrases
from undercurrent.news.relevance import rank, score_article


def test_entities_split_on_punctuation_and_skip_question_words():
    assert entity_phrases("Will Donald Trump win Pennsylvania?") == ["Donald Trump", "Pennsylvania"]
    assert entity_phrases("Spread: Lakers (-5.5)") == ["Lakers"]
    assert entity_phrases("Will it snow on Monday in July?") == []


def test_query_ands_two_best_entities_and_is_deterministic():
    q = build_query("Will Donald Trump win Pennsylvania?", "Presidential Election Winner 2024")
    assert q.query == '"Donald Trump" Pennsylvania sourcelang:english'
    assert q == build_query("Will Donald Trump win Pennsylvania?",
                            "Presidential Election Winner 2024")


def test_single_entity_adds_a_content_word_and_nothing_usable_gives_none():
    q = build_query("Will Jerome Powell resign before 2027?")
    assert q.query == '"Jerome Powell" resign sourcelang:english'
    assert build_query("Will it be?") is None


def test_event_title_only_fills_gaps():
    q = build_query("Will Trump win?", "Pennsylvania Winner")
    assert "Trump" in q.query and "Pennsylvania" in q.query


def test_relevance_strong_weak_none():
    q = build_query("Will Donald Trump win Pennsylvania?")
    # 'donald' is missing from the title: half the anchors, enough for a weak match
    assert score_article("Trump leads in Pennsylvania polls", q)["match"] == "weak"
    assert score_article("Donald Trump rallies in Pennsylvania", q)["match"] == "strong"
    assert score_article("Pennsylvania weather", q)["match"] == "none"
    q2 = build_query("Will Trump win Pennsylvania?")
    assert score_article("Trump rally tonight", q2)["match"] in ("weak", "none")
    assert score_article("Trump wins Pennsylvania", q2)["match"] == "strong"


def test_rank_orders_by_relevance_then_time_and_drops_irrelevant():
    q = build_query("Will Trump win Pennsylvania?")
    arts = [{"url": "u1", "title": "Cats", "seen_ts": 100},
            {"url": "u2", "title": "Trump wins Pennsylvania", "seen_ts": 5000},
            {"url": "u3", "title": "Trump wins Pennsylvania again", "seen_ts": 150}]
    out = rank(arts, q, start_ts=100)
    assert [a["url"] for a in out] == ["u3", "u2"]


def test_parse_response_variants():
    ok = json.dumps({"articles": [{"url": "http://a", "title": "T", "seendate": "20261101T143000Z",
                                   "domain": "a.com", "language": "English",
                                   "sourcecountry": "US"},
                                  {"url": "http://b", "title": "bad date", "seendate": "x"}]})
    r = gdelt.parse_response(200, ok)
    assert [a["url"] for a in r["articles"]] == ["http://a"]
    assert r["articles"][0]["seen_ts"] == gdelt.parse_seendate("20261101T143000Z")
    assert gdelt.parse_response(200, "")["articles"] == []
    assert gdelt.parse_response(200, "The specified phrase is too short.")["error"]
    assert gdelt.parse_response(500, "oops")["error"].startswith("HTTP 500")


class FakeNet:
    """Scripted opener + clock: records request times so spacing can be asserted."""

    def __init__(self, answers):
        self.answers = list(answers)
        self.now = 0.0
        self.times: list[float] = []

    def opener(self, url):
        self.times.append(self.now)
        return self.answers.pop(0)

    def sleep(self, s):
        self.now += s

    def clock(self):
        return self.now


ART = json.dumps({"articles": [{"url": "http://a", "title": "T", "seendate": "20261101T143000Z",
                                "domain": "a.com"}]})


def make_client(net, **kw):
    return gdelt.GdeltClient(opener=net.opener, sleep=net.sleep, clock=net.clock, **kw)


def test_requests_are_spaced_backed_off_on_429_and_cached(data_dir):
    net = FakeNet([(200, ART), (429, "Please limit requests to one every 5 seconds"), (200, ART)])
    c = make_client(net)
    a = c.search("Trump", 1_000, 2_000)
    assert a["articles"] and not a["cached"]
    b = c.search("Trump", 1_000, 2_000)  # same key: from disk, no request
    assert b["cached"] and len(net.times) == 1
    c.search("Biden", 1_000, 2_000)  # 429 then success
    gaps = [y - x for x, y in zip(net.times, net.times[1:], strict=False)]
    assert all(g >= gdelt.MIN_INTERVAL_S for g in gaps)
    assert c.n_429 == 1 and gaps[1] >= gdelt.BACKOFF_START_S  # waited before retrying
    assert gdelt.cache_path("Trump", 1_000, 2_000).exists()


def test_gives_up_after_repeated_429(data_dir):
    net = FakeNet([(429, "Please limit requests")] * (gdelt.MAX_RETRIES_429 + 1))
    with pytest.raises(gdelt.RateLimited):
        make_client(net).search("x", 0, 1)
    assert not list(config.news_cache_dir().glob("*/*.json"))  # nothing cached from a failure


def test_server_errors_are_not_cached_but_message_errors_are(data_dir):
    net = FakeNet([(503, "down"), (200, "The specified phrase is too short.")])
    c = make_client(net)
    assert c.search("a", 0, 1)["error"] and not gdelt.cache_path("a", 0, 1).exists()
    assert c.search("b", 0, 1)["error"] and gdelt.cache_path("b", 0, 1).exists()


def test_single_run_lock_refuses_a_second_pass(data_dir):
    with gdelt.single_run_lock(), pytest.raises(SystemExit), gdelt.single_run_lock():
        pass


def test_pass_pauses_and_resumes_after_rate_limit_then_uses_the_cache(data_dir):
    from explain_fixtures import base_pack

    from undercurrent.news import run as nrun

    packs = [base_pack(move_id=f"mv{i:014d}") for i in range(2)]
    packs[1]["move"]["question"] = "Will Joe Biden resign?"
    net = FakeNet([(429, "Please limit requests")] * (gdelt.MAX_RETRIES_429 + 1)
                  + [(200, ART), (200, ART)])
    c = make_client(net)
    pauses = []
    stats = nrun.run_pass(5, 0, client=c, log=lambda m: None, packs=packs, sleep=pauses.append)
    assert stats["stalls"] == 1 and pauses == [nrun.COOLDOWN_S]
    assert stats["queried"] == 2 and stats["with_articles"] == 2
    stats = nrun.run_pass(5, 0, client=make_client(FakeNet([])), log=lambda m: None, packs=packs)
    assert stats["cached"] == 2 and stats["queried"] == 0  # a rerun costs nothing


def test_pass_selects_recent_information_moves_by_usd_first(data_dir):
    from explain_fixtures import base_pack

    from undercurrent.news import run as nrun

    a, b, c = (base_pack(move_id=f"mv{i:014d}", usd=u) for i, u in enumerate((10, 500, 90)))
    c["move"]["kind"] = "reverted"
    old = base_pack(move_id="mv00000000000009", usd=1e9)
    old["move"]["window"] = "election_2024"
    sel = nrun.select_moves([a, b, c, old], n_info=5, n_reverted=5)
    assert [p["move_id"] for p in sel] == [b["move_id"], a["move_id"], c["move_id"]]
    assert len(nrun.select_moves([a, b, c, old], n_info=1, n_reverted=0)) == 1
