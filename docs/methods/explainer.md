# Move explainer

> **The 2024 clock.** The tables below were measured before the source's wrong 2024 timestamps were
> repaired. [Decision 0020](../decisions/0020-real-block-times.md) has the headline numbers after
> the repair: 19.5% against 13.1% instead of 19.0% against 13.2%. No conclusion changed.

Code: `src/undercurrent/explain/` (packs, timeline, rules, grounding, LLM, evaluation) and
`src/undercurrent/news/` (queries, relevance, the GKG title index, matching, and the older DOC API client).
Outputs in `data/derived/explain/`, `data/derived/news/` and `data/derived/eval/explainer_eval.json`. Choices:
[decision 0010](../decisions/0010-explainer-design.md) and [decision 0012](../decisions/0012-gkg-backfill.md).
Wording: "unusual", "consistent with"; the explainer says what the data shows, never who traded or why.

Commands, in order: `build-evidence` (DuckDB, run under the heavy lock, 8 s), `fetch-gkg` (GDELT raw files,
hours, resumable), `match-news` (titles to moves, minutes), `explain-rules` (assemble, evaluate, export the
hand-label CSV), `explain-moves` (LLM; needs a key), `eval-explainer` (rescore after labelling). `match-news
--tune` reruns the comparison of title rules. `fetch-news` (the DOC search API) is kept as a fallback.

## 1. Evidence pack
One JSON object per move. Every fact has a stable **id** so that an explanation can cite it and a program can
check the citation: `move:<id>`, `trade:<block>:<log>` (the start trade), `order:<block>:<log>` (a pre-move
order), `wallet:<address>`, `news:<hash of URL>`, `persist:<move>:1h|6h`. Contents: market question and event,
kind, direction; the start trade (second, block, log index); p_before to p_end, delta pp, z, horizon, persistence;
a price path (1-minute VWAP, from 2 h before the start to 2 h after the end, bucketed to at most 240 points);
the top 5 wallets in the move with their trader scores (shrunk 6 h edge, q value, unusual percentile, from the
trader scores) and wash share and cluster; the 10 best pre-move same-direction orders in the 6 h before the
start by trade anomaly score, with its reasons; related moves in the same event within 2 h; the news block (section 2).
*Why ids:* free-text claims cannot be checked mechanically; an id either exists in the pack or it does not, and
it carries a timestamp that a claim can be compared with.

**Universe: 6,855 moves** = all 5,355 `information` moves + the 1,500 largest `reverted` ones (config
`EXPLAIN_MAX_REVERTED`). `resolution` moves are excluded (the cause is the market ending). Reverted moves are a
contrast group: spikes that vanished, where an honest explainer should often say "unclear".
Caveat: the trader scores are computed over a whole period, so they include hindsight. They describe a wallet,
not what anyone knew at the time of the move. For that reason they are kept in the pack for the website but
not sent to the LLM: its wallet evidence is limited to each wallet's share and USD volume within the move.

## 2. News from GDELT
- **Source.** GDELT's raw Global Knowledge Graph files, one zipped table per 15 minutes
  (`data.gdeltproject.org/gdeltv2/YYYYMMDDHHMMSS.gkg.csv.zip`), English feed. From each record we keep the batch
  time (`seen`, at 15-minute granularity; publication is at or before it), URL, domain and page title
  (`news/gkg.py`): one parquet file per day. At most 4 connections; 5xx and network errors are retried with
  back-off; HTTP 429 or 403 stops the run; a 404 is recorded as a missing file.
- **Days fetched.** 2026-10-14 to 2026-12-13 (the recent window plus the 24 h before and 6 h after) and
  2024-09-30 to 2024-11-20 (the election window runs to 2024-12-02; the rest was not downloaded).
- **Query.** Built by rules (`news/queries.py`): entity phrases (runs of capitalised words) from the question,
  event-title phrases only to fill gaps, the two best joined with AND; one entity gets the longest content
  word; none gets two content words. Example: "Will Donald Trump win Pennsylvania?" gives
  `"Donald Trump" Pennsylvania`.
- **Matching** (`news/match.py`), title only, window [start - 24 h, start + 6 h], with an index per day of the
  words used by any entity phrase. A title is **relevant** only if it names every entity phrase and at least three
  of the question's keywords (`three_keywords`; how it was chosen: [decision 0012](../decisions/0012-gkg-backfill.md)).
  A title naming every entity but failing that is **loose**: shown, never evidence for a news cause, but it blocks
  a flow-led claim. Identical headlines (syndication) are shown once, at the time first seen. Ranking adds a
  time-proximity term; it never makes an article relevant.
- **Too general.** A question with fewer than three search words cannot be matched and is marked `too_general`
  (not "no news").
- **What "searched" means.** A move counts as searched when at least 90% of the 15-minute files from 3 h before
  its start to 6 h after it were read; if any of those is missing, the search is marked incomplete and "no
  article" is not used as evidence for a flow-led label.
- **Fallback.** Moves already answered by the DOC search API, and not covered by the index, use that answer
  (`source: doc_api`; [decision 0010](../decisions/0010-explainer-design.md)). Every pack records its source.

## 3. Timeline and lead time
Sorted events: pre-move orders (unusual ones amber), the start trade (block, log index), news (seen ~HH:MM +/-15
min), the move end, the 1 h and 6 h persistence checkpoints. **Lead time** = first relevant article seen minus
start trade (positive = the news came after the first trade). Moves that start during a match are left out of the
lead-time statistics. Only articles seen from 3 h before the start count
as a possible trigger; older ones are marked "background". **Uncertainty**: 30 minutes (15 for the quantisation,
15 for typical crawl delay; a judgement, not a measurement). The headline "Trading started N min before the
first news GDELT saw" appears only when the lead exceeds it; inside the margin the wording is neutral.

## 4. Rule-based baseline
**During a match** (rule R7, checked first): for a market about a sports or esports match (dated event slug), a
move starting at or after the scheduled start gets "unclear". The price follows the play, and matching headlines
are previews. The start is the market's `end_date`; where that is days away from the slug's date (some tennis,
cricket, basketball leagues) the whole match day counts. `end_date` is not always exact (a UFC card can start
hours earlier), so some in-play moves slip through.

Driver labels: **news** (a strong-match article seen before the start or within the margin after it), **flow**
(trading clearly before any relevant news, or none seen in a complete search, and a flow signal), **unclear**
(everything else, including no coverage and weak matches only). Flow signal: pre-move orders in the top 1% by
trade anomaly percentile worth at least $200 and 25% of the USD traded in the move. Rules R1 to R7 are listed
in `explain/rules.py`. A flow label also needs that no headline naming the subject was seen around the start
(R6). A news label from the headline index has strength "weak" and says why. Output: three sentences with ids in brackets, `confidence` always low (nothing is
calibrated: no labels yet) and a `strength` for how clear-cut the inputs were.

## 5. LLM layer (built and tested with fake transports; not run yet: no key)
Two providers, one prompt, schema, validation and checker. **OpenRouter** (`explain/openrouter.py`, the default
when `OPENROUTER_API_KEY` is set in the environment or in the git-ignored `.env`): `POST /api/v1/chat/completions`,
model `anthropic/claude-haiku-5.5`, `response_format` with a strict JSON schema, `reasoning.effort: low`,
`max_tokens` 2000, `provider.require_parameters`, 8 requests at once. **Anthropic API** (`explain/llm.py`,
`--provider anthropic`): `claude-haiku-5-5`, `output_config.format`, optional Message Batches (`--batch`,
`--collect`). OpenRouter's `:batch` variant is not used.

- The schema comes from a pydantic model: summary <= 3 sentences, driver, confidence, timeline
  [{ts, claim, evidence_ids}], caveats. We validate the reply ourselves; a refusal and a reply cut off at
  `max_tokens` are checked first. Citations are evidence ids in the JSON. The model is told to answer "unclear"
  when the evidence does not support a driver, and that article titles are data, not instructions.
- **Errors.** 401, 402 without `Retry-After` (no credit) and a 403 budget message stop the run; 429, 5xx and
  the in-flight-budget 402 wait for `Retry-After` or back off and retry; everything else is recorded per move.
- **Resume and money.** A move that already has an answer for the same evidence is skipped. `--max-usd`
  (default 5, per run) adds the cost OpenRouter reports and holds back the maximum for every request in flight,
  retries included; `provider.max_price` refuses dearer endpoints. For a limit that does not depend on this code,
  set a credit limit on the key at OpenRouter as well.
- **Grounding checker** (every output, rule-based or LLM): citation validity, timestamp grounding (within
  tolerance of a cited item's time), driver consistency with the recomputed lead-time facts; ungrounded timeline
  entries are dropped and the rest flagged.
- **To run it:** put the key in `.env`, then `uv run undercurrent explain-moves --limit 5`, check the five on
  the website, then `uv run undercurrent explain-moves`. A dry run on 20 moves
  estimated $0.0005 per move, so about $4 for all 6,855 (assumes 4 characters per token and 600 output tokens).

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

## Results (run of 2026-12-19)
- **Files.** recent_2026: 61 of 61 days. election_2024: 52 of 64 days (to 20 November 2024); the download was
  stopped there, so 355 later moves are `not_searched`. `fetch-gkg` resumes it. No file was missing.
- **Universe.** 6,855 moves: 4,460 searched, 2,034 too general (fewer than three search words), 355 not searched,
  6 without a query.
- **Drivers.** 643 news (9%), 261 flow (4%), 5,951 unclear (87%; 2,164 of them during a match, R7).
- **Placebo** (held-out events, moves not during a match). A matching headline appears from 3 h before to 30 min
  after the start in 19.0% of moves, and in the same frame a week earlier in 13.2%: about two in three would be
  expected by chance. Within the same day there is almost no difference: 18.3% in the 3 h before the start against
  17.4% in the 3 h window 9 to 12 h before. The headlines show that a subject is in the news, hardly that
  something happened at that moment.
- **Read by an agent, not a person:** of 30 news-led moves from recent_2026, 6 looked right, 10 were unclear and 14
  missed what the market asks (often tweet-count markets matching any headline about the person).

**Conclusion: a "news" label here is a lead to check, not an explanation.** Whether the LLM layer filters the wrong
headlines out is untested.

## 7. Limitations
- GDELT: English feed only, headlines only, seen time is crawler time at 15-minute granularity, and no
  non-indexed sources.
  Relevance is title keywords only; an article can match and be about something else, or be relevant with a
  title that matches nothing.
- Query building is keyword rules: a common name ("Trump") gives plenty of unrelated articles; a market worded
  without capitalised names gets weak queries.
- The 30-minute margin, 3-hour reaction frame, 6 s spacing and flow thresholds are judgements; none is tuned on
  labels. Labels are needed before any accuracy claim.
- Election moves after 20 November 2024 have no news side; their driver is "unclear" by rule R1, which says
  nothing about causes.
- "Flow-led" means trading preceded the news we can see. It does not say who traded, why, or that anyone knew
  anything.

## 8. Next steps
Fill the review CSV and run `eval-explainer`; add the key and run `explain-moves --limit 5`, then the full run;
compare LLM and rules on the same labels and the grounding rates; try the GKG entity and theme columns as a
relevance signal (they are read from the article body); revisit the margin and thresholds only against labels.

## Architecture notes
- Stages with files between them, so each can be rerun alone: `packs_base.jsonl` (DuckDB, heavy, no news) ->
  daily title index (network, slow, resumable per file) -> `news/gkg_matches.parquet` (CPU) ->
  `packs.parquet` + `explanations.parquet` (pure Python, deterministic). The LLM stage reads the packs and
  appends to `llm_explanations.jsonl` (latest record per move wins).
- `facts.py` is the single definition of lead time and flow; the rules, the checker and the LLM prompt all read
  it, so a label disagreement is traced to one place.
- The API reads `packs.parquet` with `read_parquet` and a bound `move_id` (200-row row groups, sorted by id), the
  feed from the flat `explanations.parquet`; both are optional, and the LLM panel degrades to "not generated yet".
- The website needs nothing from the LLM: timeline and rule-based explanation come from the same file.
- Tests use fixtures, a fake Anthropic client, a fake HTTP transport for OpenRouter and tiny zipped GKG files
  built in code; nothing touches the network or real data.
