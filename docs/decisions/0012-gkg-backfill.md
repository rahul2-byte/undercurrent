# 0012: News backfill from GDELT's raw files, a tighter title rule, and OpenRouter for the LLM

## Context
The DOC 2.0 search API (decision 0010) answered HTTP 429 to nearly every request from this
connection: 6 of 6,855 moves were searched, so every move was labelled "unclear" for lack of
coverage. The LLM layer had never run for lack of a key.

## Decisions

**1. Read the raw 15-minute GKG files instead of searching.** `data.gdeltproject.org/gdeltv2/`
publishes one zipped table per 15 minutes for bulk use. We stream each file, keep seen time, URL,
domain and title, and write one parquet file per day (`news/gkg.py`). At most 4 connections,
back-off on server errors, and the run stops on HTTP 429 or 403 instead of working around it.
This reverses the rejection in 0010: with one index for whole windows, the cost is paid once per
day of data, not once per move, and it covers `election_2024` too, so both windows are searched
the same way. Cost: tens of GB of transfer and several hours, once.

**2. Title-only matching, and a rule chosen against chance.** The files hold no article body we
can match (only GDELT's own extracted fields), so we match the title. The DOC API had required
all query terms somewhere in the body before our title rule ran; without that filter the old
rule accepts any title naming the entities, and for a subject like Bitcoin such a title exists at
almost any hour. So the rule is chosen from five fixed candidates (`news/match.py`):
- split the moves by event (hash of the event title) into a `tune` half and a `report` half;
- on `tune` only, for each rule, measure how often a matching article is seen from 3 h before to
  30 min after the start (`real`), and how often in the same frame one week earlier (`chance`);
- take the rule with the smallest `chance / real` among those with `real` of at least 5%;
- report placebo rates on `report`.

The criterion was written before the numbers were seen. The set of moves it runs on was changed
once, after: the first run included moves during a match (point 4), where the news rule no longer
applies, and picked a two-keyword rule. On the moves the rule applies to, it picks
`three_keywords` (at least three question keywords in the headline, every entity included).
`match-news --tune` prints the table.

**Only full matches count.** `relevance.py`'s "weak" matches (some of the entities) were as
frequent a week earlier as around the move on the tuning half, so they are not relevant for the
title index. A headline that names every entity but misses the rule is `loose`: never evidence
for a news cause, but it blocks a flow-led claim, because the subject was already in the news.
The asymmetry is deliberate: each claim is held to the standard that makes it harder to make.

**Questions with fewer than three search words** cannot be matched at all and are marked
`too_general`, not "no news".

**3. OpenRouter as a second LLM provider.** The user's key is an OpenRouter key. Same model
(`anthropic/claude-haiku-5.5`), prompt, schema, own validation and grounding checker; plain HTTPS
with the standard library; `provider.require_parameters` so only endpoints that honour
`response_format` are used; at most 8 requests at once; `--max-usd` (default 5, per run) counts the cost
OpenRouter reports, holds back the maximum cost of every request in flight including its retries, counts
attempts that died without a report at their maximum, and sends `provider.max_price` so no dearer endpoint
is used. The `:batch` variant (about half price) is not used: its endpoints and result
format differ and could not be tried without a key.

**4. No driver for a move during a match.** A large share of moves are in sports and esports
markets after the match's scheduled start (`end_date`, for dated match slugs). There the price
follows the play, and the matching headlines are previews from before it. In an agent's read of
22 news-led moves under the first rule, 10 were of this kind and none of them had a headline that
could have caused the move. This is a structural exclusion, not a tuned threshold: rule R7 labels
them "unclear", and lead-time statistics leave them out. The week-earlier control cannot catch
the problem (teams do not meet weekly), so match and other markets are reported apart.

## Consequences
- "No article" now means "no headline in GDELT's English feed matched", a weaker statement than a
  body search; the page and the rule caveats say so.
- Translated (non-English) coverage is not read; a market about a non-English event is searched
  worse than an English one.
- The index is derived data under `data/derived/news/` and can be rebuilt with `fetch-gkg`.
