# Move explainer (HUB-47)

Code: `src/undercurrent/explain/` (packs, timeline, rules, grounding, LLM, evaluation) and
`src/undercurrent/news/` (GDELT client, queries, relevance, the news pass). Outputs in `data/derived/explain/` and
`data/derived/eval/explainer_eval.json`. Choices: [decision 0010](../decisions/0010-explainer-design.md).
Wording: "unusual", "consistent with"; the explainer says what the data shows, never who traded or why.

Commands, in order: `build-evidence` (DuckDB, run under the heavy lock, 8 s), `fetch-news` (GDELT, minutes to
hours, resumable), `explain-rules` (assemble, evaluate, export the hand-label CSV, 2 s), `explain-moves`
(LLM; needs credentials), `eval-explainer` (rescore after labelling).

## 1. Evidence pack
One JSON object per move. Every fact has a stable **id** so that an explanation can cite it and a program can
check the citation: `move:<id>`, `trade:<block>:<log>` (the start trade), `order:<block>:<log>` (a pre-move
order), `wallet:<address>`, `news:<hash of URL>`, `persist:<move>:1h|6h`. Contents: market question and event,
kind, direction; the start trade (second, block, log index); p_before to p_end, delta pp, z, horizon, persistence;
a price path (1-minute VWAP, from 2 h before the start to 2 h after the end, bucketed to at most 240 points);
the top 5 wallets in the move with their trader scores (shrunk 6 h edge, q value, unusual percentile, from
HUB-46) and wash share and cluster (HUB-51); the 10 best pre-move same-direction orders in the 6 h before the
start by HUB-45 score, with its reasons; related moves in the same event within 2 h; the news block (section 2).
*Why ids:* free-text claims cannot be checked mechanically; an id either exists in the pack or it does not, and
it carries a timestamp that a claim can be compared with.

**Universe: 6,855 moves** = all 5,355 `information` moves + the 1,500 largest `reverted` ones (config
`EXPLAIN_MAX_REVERTED`). `resolution` moves are excluded (the cause is the market ending). Reverted moves are a
contrast group: spikes that vanished, where an honest explainer should often say "unclear".
Caveat: the trader scores are computed over a whole period, so they include hindsight. They describe a wallet,
not what anyone knew at the time of the move. For that reason they are kept in the pack for the website but
not sent to the LLM: its wallet evidence is limited to each wallet's share and USD volume within the move.

## 2. News from GDELT
- **Source.** GDELT DOC 2.0 `artlist`, JSON, English, `sort=dateasc`, 250 records, window [start - 24 h, start + 6 h].
  `seendate` is when GDELT's crawler saw the article, at 15-minute granularity; publication is at or before it.
- **Query.** Built by rules (`news/queries.py`): entity phrases (runs of capitalised words) from the question,
  event-title phrases only to fill gaps, the two best joined with AND (multi-word phrases quoted); one entity
  gets the longest content word; none gets two content words. Example: "Will Donald Trump win Pennsylvania?" gives
  `"Donald Trump" Pennsylvania sourcelang:english`.
- **Relevance** (`news/relevance.py`), on the title only (that is all the API returns): `anchor_frac` (entity
  phrases wholly in the title), `kw_overlap`; `strong` = all anchors present; `weak` = half the anchors and score
  >= 0.45. Ranking adds a time-proximity term; it never makes an article relevant.
- **Politeness.** One connection, one request at a time, at least 6 s apart (spacing widens after a 429, capped
  at 30 s), exponential back-off on 429 (30 s doubling, 5 tries), then a 15-minute cool-down and at most 4 of
  those before the pass stops. Every answer is cached on disk by query + window, so reruns and interrupted runs
  cost nothing; an exclusive lock stops two passes running at once.
- **Coverage.** The DOC API reaches back about 3 months: it covers `recent_2026` (from 2026-10-15) and not
  `election_2024`. Election moves get coverage `out_of_range` and the page says so. We did not use GDELT's raw
  15-minute GKG files for a few election moves: about 96 files of 6.5 MB per move window, and a method different
  from the rest, so the numbers would not be comparable.
- **Which moves.** The recent-window moves ranked by USD traded inside the move, information first, then a few
  reverted ones. At 6 s a request a full pass over ~4,000 moves is about 7 hours, so `fetch-news` takes the top N.

## 3. Timeline and lead time
Sorted events: pre-move orders (unusual ones amber), the start trade (block, log index), news (seen ~HH:MM +/-15
min), the move end, the 1 h and 6 h persistence checkpoints. **Lead time** = first relevant article seen minus
start trade (positive = the news came after the first trade). Only articles seen from 3 h before the start count
as a possible trigger; older ones are marked "background". **Uncertainty**: 30 minutes (15 for the quantisation,
15 for typical crawl delay; a judgement, not a measurement). The headline "Trading started N min before the
first news GDELT saw" appears only when the lead exceeds it; inside the margin the wording is neutral.

## 4. Rule-based baseline
Driver labels: **news** (a strong-match article seen before the start or within the margin after it), **flow**
(trading clearly before any relevant news, or none seen in a complete search, and a flow signal), **unclear**
(everything else, including no coverage and weak matches only). Flow signal: pre-move orders in the top 1% by
HUB-45's anomaly percentile worth at least $200 and 25% of the USD traded in the move. Rules R1 to R5 are listed
in `explain/rules.py`. Output: three sentences with ids in brackets, `confidence` always low (nothing is
calibrated: no labels yet) and a `strength` for how clear-cut the inputs were.

## 5. LLM layer (built and tested, not run: no credentials)
`claude-haiku-5-5`, `effort: low`, `max_tokens` 2000, no temperature/top_p/top_k, no prefill. Structured output
through `output_config.format` (JSON schema from a pydantic model: summary <= 3 sentences, driver, confidence,
timeline [{ts, claim, evidence_ids}], caveats). We call `messages.create` and validate the reply ourselves, because
`messages.parse` raises on a truncated reply before `stop_reason` can be read; `refusal` and `max_tokens` are
checked first. Citations are evidence ids in the JSON (the API's citations feature does not work with structured
outputs). The model is told to answer "unclear" when the evidence does not support a driver. Stable instructions
are the `system` block with `cache_control`; the system prompt is about 0.75k tokens, above the 512-token minimum
the docs list for this model, but a real call must show `cache_read_input_tokens > 0` to confirm. Errors:
AuthenticationError and RateLimitError stop the run with a message; other status errors and connection errors
are recorded per move. `--batch` uses the Message Batches API (50% cheaper) with `custom_id` = move id and results
matched by id; `--collect BATCH_ID` stores them. **Grounding checker** (every output, rule-based or LLM):
citation validity, timestamp grounding (within tolerance of a cited item's time), driver consistency with the
recomputed lead-time facts; ungrounded timeline entries are dropped and the rest flagged.
**Cost** (`--dry-run`, chars/4, 600 output tokens a move, $0.10 / $0.50 per million): about $0.00054 a move
synchronous and half that in a batch. See the results section for the run numbers.

## 6. Evaluation
No ground truth exists for "why did the price move", so three things are kept apart.
(a) Label-free, in `explainer_eval.json`: grounding of the rule-based output, driver distribution, lead-time
statistics, and a **placebo check**: how often a relevant article is also found in 3-hour windows unrelated to the
move; if that is common, "news exists near a move" says little.
(b) A hand-label set: 100 moves stratified by driver and kind in `docs/labeling/explainer_review.csv`, with an
evidence summary and the rule output; fill `label_driver` (news | flow | unclear) and `label_notes`.
(c) `uv run undercurrent eval-explainer` scores driver accuracy for the rules (and the LLM once it has run) against
the labels, next to the "always unclear" and majority-label baselines. **LLM numbers are pending credentials;
accuracy is pending labels.** The review sample is stratified by the rules' own output, so overall accuracy on it
is not accuracy on the universe; per-class precision is the fair number.

## Results (run of 2026-12-18; every number is in `explainer_eval.json`)
- **Universe**: 6,855 moves (recent_2026: 3,772 information + 1,226 reverted; election_2024: 1,583 + 274; only 1,226 of
  the 1,500 reverted cap are in the recent window because the cap is per kind over both windows).
- **GDELT coverage: 6 of 4,998 in-range moves searched (0.1%), so no news statistics can be quoted.** From this
  machine GDELT answered HTTP 429 to nearly every request, from the first request of the day, including a single
  isolated `curl` after 13 minutes of silence; about 8 requests succeeded in 2 hours despite one request at a time,
  6 to 30 s apart, with back-off. We did not route around it. The cause is not known (a shared or penalised IP is
  the likely one). The pass is resumable: rerun `uv run undercurrent fetch-news` (default top 700 information + 100
  reverted moves, 75 minutes per run) at another time, then `uv run undercurrent explain-rules`.
- **Driver labels now**: 6,855 unclear (6,849 by R1, no news coverage: 1,857 election moves out of range, 4,992
  in-range moves not searched; 6 by R5). The flow signal alone fires for 12.2% of moves; it only becomes the label
  "flow" once a search says news came later or not at all. This distribution is a consequence of the coverage, not a
  finding.
- **Lead time**: the share with relevant news, the median lead, the share where trading clearly led and the placebo
  rates are computed by the evaluation but rest on n = 6 searched moves (one had relevant news: first relevant
  article seen 213 min after the start trade, with background coverage of the story 20 h earlier). Not interpretable.
- **Grounding of the rule-based output (all 6,855)**: citation validity 100% (34,123 citations), timestamp grounding
  100% (13,634 timeline entries), driver consistency 100%. Expected: the text is built from the same facts the
  checker recomputes; this tests the template and the checker (the unit tests also show the checker catching an
  invented id, a shifted timestamp and a contradicting driver), not explanatory quality.
- **LLM**: pending credentials, no number. `explain-moves --dry-run --limit 20`: 20 requests, about 48k input and
  12k output tokens (assumed), about $0.011 synchronous and $0.0054 as a batch (about $0.00054 a move; the full
  6,855 moves would be about $3.7 synchronous, $1.9 in a batch, by the same assumptions).
- **Hand labels**: pending. `docs/labeling/explainer_review.csv` holds 100 moves (all rule-labelled unclear at
  this coverage, so the sample is stratified only by kind). Regenerate it with `explain-rules` after a larger news
  pass and before labelling; once any label is filled in the file is never overwritten.


## 7. Limitations
- GDELT: rolling ~3 months, English-sourced queries, a 250-article page can hide relevant ones (flagged as
  truncated), `seendate` is crawler time at 15-minute granularity, and no paywalled or non-indexed sources.
  Relevance is title keywords only; an article can match and be about something else, or be relevant with a
  title that matches nothing.
- Query building is keyword rules: a common name ("Trump") gives plenty of unrelated articles; a market worded
  without capitalised names gets weak queries.
- The 30-minute margin, 3-hour reaction frame, 6 s spacing and flow thresholds are judgements; none is tuned on
  labels. Labels are needed before any accuracy claim.
- Election 2024 moves have no news side; their driver is "unclear" by rule R1, which says nothing about causes.
- "Flow-led" means trading preceded the news we can see. It does not say who traded, why, or that anyone knew
  anything.

## 8. Next steps
Fill the review CSV and run `eval-explainer`; add credentials and run `explain-moves --limit 5`, then the batch;
compare LLM and rules on the same labels and the grounding rates; widen the pass to more moves; try body text or
GKG themes for relevance; revisit the margin and thresholds only against labels.

## Architecture notes
- Three stages with files between them, so each can be rerun alone: `packs_base.jsonl` (DuckDB, heavy, no news) ->
  GDELT cache (network, slow, resumable, one JSON per request) -> `packs.parquet` + `explanations.parquet`
  (pure Python, seconds, deterministic). The LLM stage reads the packs and appends to `llm_explanations.jsonl`
  (latest record per move wins).
- `facts.py` is the single definition of lead time and flow; the rules, the checker and the LLM prompt all read
  it, so a label disagreement is traced to one place.
- The API reads `packs.parquet` with `read_parquet` and a bound `move_id` (200-row row groups, sorted by id), the
  feed from the flat `explanations.parquet`; both are optional, and the LLM panel degrades to "not generated yet".
- The website needs nothing from the LLM: timeline and rule-based explanation come from the same file.
- Tests use fixtures and a fake client (success, refusal, max_tokens, parse error, invented id, API errors,
  shuffled batch); nothing touches the network or real data.
