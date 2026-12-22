"""Match the daily GKG title index to the moves, with the same query and relevance rules.

Why an inverted index per day: there are thousands of moves and millions of titles, but a title
can only be relevant if it contains a whole anchor (entity phrase) of the move's query. For each
day we index only the words used by some query's anchors, so a (query, day) lookup is a set
intersection, computed once and shared by all moves of that market on that day. Days are read in
move-time order and dropped when no later move needs them, so memory stays at about nine days.

Which titles count: the raw files hold titles only, and a title that merely names the subject is
common in any week. So a title must name every entity of the query and at least three of its
keywords. The rule was picked on one half of the events by comparing the move window with the same
hours a week earlier, and is reported on the other half (docs/decisions/0012).

The search window is [start - 24 h, start + 6 h]. Each block also carries placebo flags: whether
the same rule fires in windows unrelated to the move.
"""

from __future__ import annotations

import hashlib
import json
from collections import defaultdict
from datetime import UTC, date, datetime, timedelta
from pathlib import Path

import pyarrow as pa
import pyarrow.parquet as pq

from undercurrent import config
from undercurrent.explain.facts import REACTION_LOOKBACK_S, UNCERTAINTY_S
from undercurrent.explain.pack import read_base_packs
from undercurrent.news.assembly import make_block
from undercurrent.news.gkg import STEP_S
from undercurrent.news.queries import (
    NewsQuery,
    build_query,
    has_phrase,
    proximity,
    score_tokens,
    title_tokens,
    words,
)

WEEK_S = 7 * 86400
MIN_FRAME_FILES = 0.9  # below this share of files around the move, the move counts as not searched
PLACEBO_SPAN = (-REACTION_LOOKBACK_S, UNCERTAINTY_S)  # where an article can make a move "news"

# A title counts when it names every entity of the query and at least this many of its keywords.
# Chosen on one half of the events and reported on the other half (docs/decisions/0012).
RULE, MIN_KEYWORDS = "three_keywords", 3
LOOKBACK_S, LOOKAHEAD_S = 24 * 3600, 6 * 3600  # the search window around the move start


def news_window(start_ts: int) -> tuple[int, int]:
    return start_ts - LOOKBACK_S, start_ts + LOOKAHEAD_S


class DayIndex:
    def __init__(self, path: Path, vocab: set[str]):
        t = pq.read_table(path)
        seen, urls = t.column("seen_ts").to_pylist(), t.column("url").to_pylist()
        domains, titles = t.column("domain").to_pylist(), t.column("title").to_pylist()
        self.rows: list[tuple[int, str, str, str, set[str]]] = []
        self.postings: dict[str, set[int]] = defaultdict(set)
        for row in zip(seen, urls, domains, titles, strict=True):
            toks = title_tokens(row[3])
            hit = toks & vocab
            if not hit:
                continue
            i = len(self.rows)
            self.rows.append((*row, toks))
            for w in hit:
                self.postings[w].add(i)

    def match(self, q: NewsQuery) -> list[tuple]:
        """(seen_ts, url, domain, title, score, matched, anchors_all) for every title
        containing at least one whole anchor."""
        cand: set[int] = set()
        for a in q.anchors:
            sets = [self.postings.get(w, set()) for t in a for w in words(t)]
            if sets:
                cand |= set.intersection(*sorted(sets, key=len))
        out = []
        for i in sorted(cand):
            seen, url, domain, title, toks = self.rows[i]
            s = score_tokens(toks, q)
            anchors_all = all(has_phrase(toks, a) for a in q.anchors)
            out.append((seen, url, domain, title, s["score"], s["matched"], anchors_all))
        return out


class TitleIndex:
    """The downloaded days, with which 15-minute files are present."""

    def __init__(self, root: Path | None = None):
        self.root = root or config.gkg_dir()
        self.ok_files: set[int] = set()
        self.done_days: set[date] = set()
        for p in sorted(self.root.glob("*.json")):
            if not p.with_suffix(".parquet").exists():
                continue
            day = datetime.strptime(p.stem, "%Y%m%d").replace(tzinfo=UTC)
            s = json.loads(p.read_text())["summary"]
            gone = set(s["missing"]) | set(s["bad"])
            self.done_days.add(day.date())
            for i in range(86400 // STEP_S):
                ts = int(day.timestamp()) + i * STEP_S
                if f"{datetime.fromtimestamp(ts, UTC):%Y%m%d%H%M%S}" not in gone:
                    self.ok_files.add(ts)

    def present(self, a: int, b: int) -> tuple[int, int]:
        """(files present, files expected) with a batch time in [a, b]."""
        first = a - a % STEP_S + (STEP_S if a % STEP_S else 0)
        expected = range(first, b + 1, STEP_S)
        return sum(ts in self.ok_files for ts in expected), len(expected)

    def enough(self, a: int, b: int) -> bool:
        have, want = self.present(a, b)
        return want > 0 and have >= MIN_FRAME_FILES * want

    def path(self, day: date) -> Path:
        return self.root / f"{day:%Y%m%d}.parquet"


def _day(ts: int) -> date:
    return datetime.fromtimestamp(ts, UTC).date()


def iter_matches(packs: list[dict], index: TitleIndex, log=lambda m: None):
    """Yield (pack, query, matches in the move window, matches in the window a week earlier) for
    every move with a usable query whose reaction frame is in the index."""
    todo = []
    for p in packs:
        mv = p["move"]
        q = build_query(mv["question"], mv["event_title"])
        start = mv["start_ts"]
        if q is None or not index.enough(start - REACTION_LOOKBACK_S, news_window(start)[1]):
            continue
        todo.append((start, p["move_id"], p, q))
    todo.sort(key=lambda t: t[:2])
    vocab = {w for *_, q in todo for a in q.anchors for t in a for w in words(t)}
    cache: dict[date, DayIndex] = {}
    memo: dict[tuple[date, str], list] = {}
    for n, (start, _, p, q) in enumerate(todo, 1):
        a, b = news_window(start)
        spans = [(a, b), (start - WEEK_S + PLACEBO_SPAN[0], start - WEEK_S + PLACEBO_SPAN[1])]
        oldest = _day(spans[1][0])
        for d in [d for d in cache if d < oldest]:
            del cache[d]
        for key in [k for k in memo if k[0] < oldest]:
            del memo[key]
        found = []
        for lo, hi in spans:
            rows = []
            d = _day(lo)
            while d <= _day(hi):
                if d in index.done_days:
                    if (d, q.query) not in memo:
                        if d not in cache:
                            cache[d] = DayIndex(index.path(d), vocab)
                        memo[d, q.query] = cache[d].match(q)
                    rows += [r for r in memo[d, q.query] if lo <= r[0] <= hi]
                d += timedelta(days=1)
            found.append(rows)
        yield p, q, found[0], found[1]
        if n % 500 == 0:
            log(f"matched {n}/{len(todo)} moves")


def articles(rows: list[tuple], start: int) -> list[dict]:
    """The rows that count as news, as article dicts for the news block, best first."""
    out = [{"url": url, "title": title, "domain": domain, "seen_ts": seen, "score": score,
            "match": "strong", "matched": matched,
            "rank_key": round(score + 0.2 * proximity(seen, start), 4)}
           for seen, url, domain, title, score, matched, anchors_all in rows
           if anchors_all and len(matched) >= MIN_KEYWORDS]
    out.sort(key=lambda a: (-a["rank_key"], a["seen_ts"], a["url"]))
    return out


def loose_articles(rows: list[tuple]) -> list[dict]:
    """Headlines that name every entity but too few keywords. Too common by chance to count as
    news about the move, but enough to say that the subject was already in the news."""
    return [{"url": url, "title": title, "domain": domain, "seen_ts": seen, "score": score,
             "match": "loose", "matched": matched}
            for seen, url, domain, title, score, matched, anchors_all in rows
            if anchors_all and len(matched) < MIN_KEYWORDS]


def block_for(pack: dict, q: NewsQuery, rows: list, earlier: list, index: TitleIndex) -> dict:
    start = pack["move"]["start_ts"]
    a, b = news_window(start)
    if len(q.keywords) < MIN_KEYWORDS:
        return {"coverage": "too_general", "source": "gkg_raw", "query": q.query, "items": []}
    have, want = index.present(a, b)
    frame = index.present(start - REACTION_LOOKBACK_S, b)
    shifted = index.enough(start - WEEK_S + PLACEBO_SPAN[0], start - WEEK_S + PLACEBO_SPAN[1])
    arts = articles(rows, start)
    extra = {"query": q.query, "window": [a, b], "source": "gkg_raw", "files_present": have,
             "files_expected": want, "rule": RULE}
    return make_block(start, arts, extra, n_articles=len(arts),
                      truncated=frame[0] < frame[1],
                      earlier=articles(earlier, start - WEEK_S) if shifted else None,
                      covered=lambda lo, hi: index.enough(lo, hi),
                      loose=loose_articles(rows))


def match_news(packs: list[dict] | None = None, index: TitleIndex | None = None,
               log=print) -> dict:
    """Write one news block per searchable move to derived/news/gkg_matches.parquet."""
    packs = packs if packs is not None else read_base_packs()
    index = index or TitleIndex()
    ids, blocks = [], []
    for p, q, rows, earlier in iter_matches(packs, index, log):
        ids.append(p["move_id"])
        blocks.append(json.dumps(block_for(p, q, rows, earlier, index), separators=(",", ":")))
    out = config.derived_dir() / "news" / "gkg_matches.parquet"
    out.parent.mkdir(parents=True, exist_ok=True)
    tmp = out.with_suffix(".tmp")
    pq.write_table(pa.table({"move_id": pa.array(ids, pa.string()),
                             "news_json": pa.array(blocks, pa.string())}),
                   tmp, compression="zstd")
    tmp.replace(out)
    log(f"wrote {len(ids)} news blocks to {out}")
    return {"n_moves": len(packs), "n_matched": len(ids), "days_indexed": len(index.done_days),
            "rule": RULE}


def read_matches() -> dict[str, dict]:
    p = config.derived_dir() / "news" / "gkg_matches.parquet"
    if not p.exists():
        return {}
    t = pq.read_table(p)
    return {m: json.loads(s) for m, s in zip(t.column("move_id").to_pylist(),
                                             t.column("news_json").to_pylist(), strict=True)}


def split_of(pack: dict) -> str:
    """'tune' or 'report'; all markets of one event go to the same side (they share queries)."""
    key = pack["move"]["event_title"] or pack["move"]["question"]
    return "tune" if hashlib.sha1(key.encode()).digest()[0] % 2 == 0 else "report"
