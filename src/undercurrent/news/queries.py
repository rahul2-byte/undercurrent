"""Build a GDELT query and a keyword set from a market question, deterministically.

Why rules and not an LLM: the query must be reproducible and cheap (thousands of moves), and a
reviewer can read exactly why an article was or was not fetched. Why entities first: prediction
market questions are about named things (people, teams, places, coins). In a news search the
named things carry the signal, and generic words ("win", "above", "before") only add noise.

Method:
1. Entity phrases = runs of capitalised words (max 3 words) in the question, then in the event
   title, minus question words, months and weekdays. A multi-word phrase beats a single word.
2. The GDELT query ANDs the two best entity phrases (quoted if multi-word). With one entity it
   adds the longest content word; with none it uses the two longest content words.
3. Relevance is checked locally later (relevance.py), because GDELT matches the whole article
   body while we only get the title back.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field

STOPWORDS = frozenset("""
a about above after again against all also am an and any are as at be because been before being
below between both but by can could did do does doing down during each few for from further had
has have having he her here hers him his how i if in into is it its itself just me more most my
no nor not now of off on once only or other our out over own same she should so some such than
that the their them then there these they this those through to too under until up very was we
were what when where which while who whom why will with would you your
yes versus vs over under
""".split())
QUESTION_WORDS = frozenset(
    "will would who what when where which how does did is are can could should "
    "win wins won lose beat reach hit get gets make price close above below between "
    "spread total points handicap moneyline "
    "than more less least most higher lower end ends".split()
)
CALENDAR = frozenset("""
january february march april may june july august september october november december
jan feb mar apr jun jul aug sep sept oct nov dec monday tuesday wednesday thursday friday
saturday sunday am pm et utc edt est pst
""".split())
_SEGMENT = re.compile(r"[:;,()?!\[\]\"“”]")
_WORD = re.compile(r"[A-Za-z][A-Za-z0-9'.\-]*|\d+")
MAX_ANCHORS = 2


@dataclass(frozen=True)
class NewsQuery:
    query: str  # the GDELT query string
    anchors: tuple[tuple[str, ...], ...]  # entity phrases as lowercase token tuples
    keywords: tuple[str, ...]  # lowercase keywords used for local overlap scoring
    entities: tuple[str, ...] = field(default=())  # display form of the anchors
    terms: tuple[tuple[str, ...], ...] = field(default=())  # every ANDed part of `query`


def _clean(word: str) -> str:
    return word.strip(".-'").removesuffix("'s").removesuffix("’s")


def entity_phrases(text: str) -> list[str]:
    """Runs of capitalised words (and all-caps acronyms), in order of appearance."""
    phrases: list[list[str]] = []
    for segment in _SEGMENT.split(text or ""):  # punctuation ends a phrase
        run: list[str] = []
        for raw in _WORD.findall(segment):
            w = _clean(raw)
            low = w.lower()
            cap = bool(w) and (w[0].isupper() or w.isupper()) and not w.isdigit()
            skip = low in QUESTION_WORDS or low in CALENDAR or low in STOPWORDS
            if cap and not skip and len(w) >= 2:
                run.append(w)
            else:
                if run:
                    phrases.append(run)
                run = []
        if run:
            phrases.append(run)
    return [" ".join(p[:3]) for p in phrases]


def content_words(text: str) -> list[str]:
    seen: list[str] = []
    for raw in _WORD.findall((text or "").lower()):
        w = _clean(raw)
        if (len(w) >= 4 and not w.isdigit() and w not in STOPWORDS and w not in QUESTION_WORDS
                and w not in CALENDAR and w not in seen):
            seen.append(w)
    return seen


def _quote(phrase: str) -> str:
    return f'"{phrase}"' if " " in phrase else phrase


def build_query(question: str, event_title: str | None = None) -> NewsQuery | None:
    """Deterministic query for one market. None when nothing usable can be extracted."""
    ents: list[str] = []

    def add(p: str) -> None:
        toks = set(p.lower().split())
        if not any(toks <= set(e.lower().split()) for e in ents):
            ents.append(p)

    for p in entity_phrases(question):
        add(p)
    if len(ents) < MAX_ANCHORS:  # event titles are often generic Title Case: only fill gaps
        for p in entity_phrases(event_title or ""):
            if len(p.split()) <= 2:
                add(p)
    # multi-word first, then order of appearance (question before event title)
    ents_sorted = sorted(enumerate(ents), key=lambda ie: (-(" " in ie[1]), ie[0]))
    anchors = [e for _, e in ents_sorted][:MAX_ANCHORS]
    words = sorted(content_words(question), key=lambda w: (-len(w), w))
    ent_tokens = {t.lower() for e in ents for t in e.split()}
    words = [w for w in words if w not in ent_tokens]
    if len(anchors) == 1 and words:
        parts = [_quote(anchors[0]), words[0]]
    elif not anchors:
        parts = words[:2]
        if len(parts) < 2:
            return None
    else:
        parts = [_quote(a) for a in anchors]
    keywords: list[str] = []
    for a in anchors:
        keywords += [t.lower() for t in a.split()]
    keywords += [w for w in words[:6] if w not in keywords]
    anchor_tuples = tuple(tuple(t.lower() for t in a.split()) for a in anchors)
    if not anchors:
        anchor_tuples = tuple((w,) for w in parts)
    query = " ".join(parts) + " sourcelang:english"
    return NewsQuery(query=query, anchors=anchor_tuples, keywords=tuple(keywords),
                     entities=tuple(anchors),
                     terms=tuple(tuple(p.strip('"').lower().split()) for p in parts))
