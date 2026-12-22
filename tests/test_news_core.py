"""News queries built from market questions, and titles scored against them."""

from __future__ import annotations

from undercurrent.news.queries import build_query, entity_phrases, score_tokens, title_tokens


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


def test_a_title_is_scored_on_entities_and_keywords():
    q = build_query("Will Donald Trump win Pennsylvania?")
    full = score_tokens(title_tokens("Donald Trump rallies in Pennsylvania"), q)
    half = score_tokens(title_tokens("Trump leads in Pennsylvania polls"), q)
    assert full["score"] == 1.0 and set(full["matched"]) == {"donald", "trump", "pennsylvania"}
    assert half["score"] < full["score"] and "donald" not in half["matched"]
