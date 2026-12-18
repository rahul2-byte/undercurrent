# 0010: Move explainer: news source, rules before LLM, citation by evidence id

## Context
The move explainer explains each detected price move: what happened, when, and whether trading came before the
news. The method is in [methods/explainer.md](../methods/explainer.md); this file keeps the decisions
and the reasons. Wording everywhere: "unusual", "consistent with"; nothing here says who traded or why.

## Decisions

**1. News comes from GDELT DOC 2.0, queried by keywords built from the market question.** It is free,
needs no key, returns a timestamp per article and is reachable from here (Polymarket hosts are blocked in
India; GDELT is not, and we never call polymarket.com). The costs we accept: it only reaches back about 3
months (so `election_2024` has no news, stated on the page), it returns titles and not text (relevance is
judged on titles, conservatively), `seendate` is when GDELT's crawler saw an article at 15-minute
granularity, and the API allows about one request per 5 s, so a pass over ~700 moves takes more than an
hour. Alternatives rejected: a paid news API (cost, key), scraping news sites (fragile, terms of use),
GDELT raw 15-minute GKG files for election moves (96 files of ~6.5 MB per move for a window, which is
~600 MB streamed per move for a few moves of a method we could not compare with the rest).

**2. Rules first, LLM second.** A rule-based explainer (explicit thresholds on lead time, flow and match
quality) is the baseline and what the website shows by default. The LLM is only worth its cost if it
beats a baseline that is cheap, deterministic and inspectable, and the rules fix the vocabulary (three
driver labels, evidence ids) the LLM is then held to. The LLM layer is complete and tested but not run:
there are no credentials yet, so no LLM number is reported anywhere.

**3. Every claim cites an evidence id; a checker verifies mechanically.** Each fact in the pack has a
stable id (`move:`, `trade:`, `order:`, `wallet:`, `news:`, `persist:`). Citations are ids inside the JSON,
not the API's citations feature (which cannot be combined with structured outputs). A checker tests that
the id exists, that a timeline timestamp matches a cited item within tolerance, and that the driver agrees
with the lead-time facts. This catches invented ids and shifted times without a second model; it cannot
check that a sentence's meaning is right, which is what the hand-label set is for.

**4. Lead time is stated only when it clearly exceeds the timestamp uncertainty.** Trades are exact;
news is quantised to 15 minutes and at or after publication. We allow 30 minutes (15 for the
quantisation, 15 for typical crawl delay). "Trading started N min before the first news GDELT saw" is
shown only when the first relevant article was seen more than 30 minutes after the start trade; inside
that margin the wording is neutral. The margin is a judgement, not a measurement: nothing in the data
gives the real publication time.

**5. Universe: all `information` moves plus the largest 1,500 `reverted` ones.** `resolution` moves are
caused by the market ending. `reverted` moves are a contrast group (spikes that disappeared), where
"unclear" is the expected answer and an explainer that finds a news cause for all of them is suspect.

**6. `claude-haiku-5-5`, effort `low`, structured outputs, batch for the full run.** The model receives
pre-computed lead-time and flow facts and writes 2-3 grounded sentences; it does not need deep reasoning,
and the checker, not the model's care, is the guard. Our own call path uses `messages.create` with
`output_config.format` and validates the reply itself, because `messages.parse` validates inside the call
and a reply cut off at `max_tokens` would raise before `stop_reason` could be read. The full run uses
the Message Batches API (50% cheaper; results keyed by `custom_id` = move id because they arrive in any
order); `--limit` trials use synchronous calls.

## Consequences
- Without credentials the site is complete: timeline, rule-based explanation, a plain "not generated
  yet" note for the LLM panel.
- All thresholds live in `explain/facts.py` and are documented there; changing one changes the labels, so
  the evaluation file records the run date and the review CSV is regenerated only if it has no labels.
- If hand labels show the rules disagree with a careful reader, the first things to revisit are the
  30-minute margin and the "strong title match" requirement, not the LLM.
