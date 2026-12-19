"""The raw-file title index and the matcher on tiny GKG files built in code: parsing, resume,
missing files, server refusal, retries, matching windows, the title rules. No network."""

from __future__ import annotations

import io
import json
import zipfile
from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, date, datetime

import pytest
from explain_fixtures import START, base_pack

from undercurrent import config
from undercurrent.explain.run import finish_pack
from undercurrent.news import gkg, match
from undercurrent.news.queries import build_query

QUESTION = "Will Jerome Powell resign?"


@pytest.fixture(autouse=True)
def small_disk(monkeypatch):
    monkeypatch.setattr(gkg, "MIN_FREE_BYTES", 0)  # test folders may live on a small tmpfs


def record(stamp, url, title, domain="a.com"):
    cols = ["id", stamp, "1", domain, url] + [""] * 21 + [f"<PAGE_TITLE>{title}</PAGE_TITLE>"]
    return "\t".join(cols)


def zipped(lines):
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as z:
        z.writestr("x.gkg.csv", "\n".join(lines) + "\n")
    return buf.getvalue()


def stamp_of(url):
    return url.rsplit("/", 1)[1].split(".")[0]


def server(articles=None, status=None):
    """An opener serving one small file per stamp. `articles`: {seen_ts: [(url, title)]}."""
    seen_urls: list[str] = []

    def opener(url):
        stamp = stamp_of(url)
        seen_urls.append(stamp)
        s = (status or {}).get(stamp)
        if isinstance(s, list) and s:
            return s.pop(0), b""
        if isinstance(s, int):
            return s, b""
        arts = (articles or {}).get(gkg.stamp_ts(stamp), [])
        lines = [record(stamp, u, t) for u, t in arts] or [record(stamp, "http://z", "Weather")]
        return 200, zipped(lines)

    opener.calls = seen_urls
    return opener


def downloader(opener, sleeps=None):
    sleeps = [] if sleeps is None else sleeps
    d = gkg.Downloader(opener=opener, sleep=sleeps.append, log=lambda m: None)
    d.root.mkdir(parents=True, exist_ok=True)
    return d


def run_day(d, day):
    with ThreadPoolExecutor(gkg.MAX_CONNECTIONS) as pool:
        return d.run_day(day, pool)


def test_parse_unescapes_titles_and_skips_records_without_one():
    raw = zipped([record("20261101120000", "http://a", "Tom &amp;#x2013; Jerry"),
                  record("20261101120000", "http://b", ""),
                  record("20261101120000", "urn:not-a-url", "T"), "short\tline"])
    rows, total = gkg.parse_gkg(raw, "20261101120000")
    assert total == 3
    assert rows == [(gkg.stamp_ts("20261101120000"), "http://a", "a.com", "Tom \u2013 Jerry")]


def test_day_is_indexed_missing_files_recorded_and_rerun_is_free(data_dir):
    day = date(2026, 11, 1)
    first = gkg.day_stamps(day)[0]
    op = server(status={first: 404})
    d = downloader(op)
    s = run_day(d, day)
    assert s["files_ok"] == 95 and s["missing"] == [first] and len(op.calls) == 96
    assert (d.root / "20261101.parquet").exists() and not (d.root / "parts" / "20261101").exists()
    again = server()
    assert run_day(downloader(again), day)["cached"] and again.calls == []


def test_errors_are_retried_left_for_later_and_a_rerun_resumes_per_file(data_dir):
    day = date(2026, 11, 1)
    stamps = gkg.day_stamps(day)
    sleeps: list[float] = []
    op = server(status={stamps[3]: [500], stamps[5]: 503})
    s = run_day(downloader(op, sleeps), day)
    assert s["incomplete"] == 1 and op.calls.count(stamps[3]) == 2
    assert op.calls.count(stamps[5]) == gkg.MAX_ATTEMPTS and sleeps[:1] == [gkg.BACKOFF_START_S]
    again = server()
    assert run_day(downloader(again), day)["files_ok"] == 96 and again.calls == [stamps[5]]


@pytest.mark.parametrize("code", [403, 429])
def test_refusal_stops_the_whole_run(data_dir, code, monkeypatch):
    monkeypatch.setitem(gkg.RANGES, "tiny", ("2026-11-01", "2026-11-02"))
    op = server(status={gkg.day_stamps(date(2026, 11, 1))[10]: code})
    stats = downloader(op).run(["tiny"])
    assert str(code) in stats["stopped"] and len(op.calls) <= 10 + gkg.MAX_CONNECTIONS


def powell_pack(**kw):
    pack = base_pack(**kw)
    pack["move"]["event_title"] = ""  # "Fed" would become a second required entity
    return pack


def build_index(monkeypatch, articles):
    monkeypatch.setitem(gkg.RANGES, "tiny", ("2026-10-27", "2026-11-04"))
    stats = downloader(server(articles)).run(["tiny"])
    assert stats["stopped"] is None and stats["files_ok"] == 9 * 96
    return match.TitleIndex()


def slot(offset_s):
    """The batch time at or before START + offset."""
    return (START + offset_s) // 900 * 900


def test_match_windows_rules_placebo_and_pack(data_dir, monkeypatch):
    arts = {
        slot(-3600): [("http://1", "Jerome Powell will resign, sources say")],
        slot(-1800): [("http://2", "Jerome Powell speaks on rates")],  # anchor only
        slot(-20 * 3600): [("http://3", "Should Jerome Powell resign?")],
        slot(3 * 3600): [("http://4", "Jerome Powell will resign, sources say")],  # same headline
        slot(10 * 3600): [("http://5", "Jerome Powell resigns")],  # after the window
        slot(-7 * 86400): [("http://6", "Jerome Powell to resign?")],  # a week earlier
    }
    index = build_index(monkeypatch, arts)
    pack = powell_pack()
    q = build_query(QUESTION)
    assert q.terms == (("jerome", "powell"), ("resign",))
    ((_, _, rows, earlier),) = match.iter_matches([pack], index)
    assert {r[1] for r in rows} == {"http://1", "http://2", "http://3", "http://4"}
    assert [r[1] for r in earlier] == ["http://6"]
    strong = {a["url"] for a in match.articles(rows, START, "all_terms")}
    assert strong == {"http://1", "http://3", "http://4"}
    assert len(match.articles(rows, START, "anchors")) == 4
    assert [a["url"] for a in match.loose_articles(rows, "all_terms")] == ["http://2"]

    stats = match.match_news([pack], index, log=lambda m: None)
    assert stats["n_matched"] == 1
    block = match.read_matches()[pack["move_id"]]
    assert block["source"] == "gkg_raw" and block["coverage"] == "gdelt"
    assert block["files_present"] == block["files_expected"] and not block["truncated"]
    assert block["first_relevant"]["url"] == "http://1"
    # copies collapsed; the anchor-only headline is shown but does not count
    assert [(i["url"], i["match"]) for i in block["items"]] == [
        ("http://3", "strong"), ("http://1", "strong"), ("http://2", "loose")]
    assert block["n_loose_around_start"] == 1 and block["n_relevant_in_frame"] == 1
    assert block["placebo"]["news_frame"] == [True, True]
    assert block["placebo"]["news_frame_week_earlier"] == [True, True]
    assert block["placebo"]["placebo_21_24h_before"] == [False, False]
    done = finish_pack(pack, block)
    e = done["rule_explanation"]
    assert e["driver"] == "news" and e["grounding"]["ok"]
    assert any("English feed" in c for c in e["caveats"])


def test_missing_files_make_the_search_incomplete_or_not_searched(data_dir, monkeypatch):
    monkeypatch.setitem(gkg.RANGES, "tiny", ("2026-10-27", "2026-11-04"))
    one = f"{datetime.fromtimestamp(slot(-3600), UTC):%Y%m%d%H%M%S}"
    downloader(server(status={one: 404})).run(["tiny"])
    ((p, q, rows, earlier),) = match.iter_matches([powell_pack()], match.TitleIndex())
    block = match.block_for(p, q, rows, earlier, match.TitleIndex())
    assert block["truncated"] and block["files_present"] == block["files_expected"] - 1
    # nothing downloaded at all: the move is not matched
    config.gkg_dir().rename(config.gkg_dir().parent / "moved")
    assert list(match.iter_matches([powell_pack()], match.TitleIndex())) == []


def test_tune_reports_real_and_week_earlier_rates_per_split(data_dir, monkeypatch):
    index = build_index(monkeypatch, {slot(-3600): [("http://1", "Jerome Powell may resign")]})
    packs = [powell_pack(move_id=f"mv{i:014d}") for i in range(2)]
    packs[1]["move"]["event_title"] = "Jerome Powell"  # adds no new word to the query
    out = match.tune(packs, index, log=lambda m: None)
    sides = {match.split_of(p) for p in packs}
    for side in sides:
        assert out[side]["all_terms"]["real"] == 1.0
        assert out[side]["all_terms"]["week_earlier"] == 0.0
    assert set(match.RULES) <= set(out["tune"])
    assert json.dumps(out)


def test_loose_headlines_block_a_flow_claim(data_dir, monkeypatch):
    from explain_fixtures import order

    index = build_index(monkeypatch, {slot(-3600): [("http://2", "Jerome Powell speaks")],
                                      slot(3 * 3600): [("http://4", "Jerome Powell to resign")]})
    pack = powell_pack(orders=[order()])
    ((p, q, rows, earlier),) = match.iter_matches([pack], index)
    done = finish_pack(pack, match.block_for(p, q, rows, earlier, index))
    e = done["rule_explanation"]
    assert (e["driver"], e["rule"]) == ("unclear", "R6") and e["grounding"]["ok"]
    assert not done["headline"]["claim"] and "naming the subject" in done["headline"]["text"]
    assert not e["facts"]["trading_before_news"] and e["facts"]["has_relevant"]


def test_one_word_questions_are_not_searchable(data_dir, monkeypatch):
    index = build_index(monkeypatch, {})
    pack = powell_pack()
    pack["move"]["question"] = "Will Bitcoin dip to $45?"
    ((p, q, rows, earlier),) = match.iter_matches([pack], index)
    block = match.block_for(p, q, rows, earlier, index)
    assert block["coverage"] == "too_general"
    done = finish_pack(pack, block)
    assert done["rule_explanation"]["rule"] == "R1" and "single search word" in \
        done["headline"]["text"]
