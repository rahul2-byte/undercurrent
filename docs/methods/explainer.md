# Move explainer

## What it answers
What happened around a price move: was there a matching headline, or did unusual trading come first? It reports what the data shows, never who traded or why.

## How it works
1. **Which moves:** all `information` moves plus the 1,500 largest `reverted` ones (6,836 in total).
2. **Evidence pack** per move: the start trade, price path, top wallets, unusual orders in the 6 hours before, related moves. Every fact has an id, such as `trade:<block>:<log>`.
3. **News:** page titles from GDELT's raw 15-minute files, from 24 hours before to 6 hours after the start.
4. A title is relevant only if it names every entity in the market question and at least 3 of its keywords ([decision 0012](../decisions/0012-gkg-backfill.md)).
5. **Rules** pick a driver:
   - a match already under way: `unclear`, because the price follows the play;
   - a relevant article no more than 30 minutes after the start: `news`;
   - trading clearly before any news, with unusual orders (top 1%, at least $200 and 25% of the move's USD): `flow`;
   - anything else, including no coverage: `unclear`.
6. A checker verifies every cited id exists, every timestamp matches it, and the driver fits the lead time.

## Why this way
- **Rules, not a language model.** Cheap, repeatable and traceable. A language-model layer was built, never run and removed ([decision 0010](../decisions/0010-explainer-design.md); code in tag `full-research`).
- **Ids.** A program can check a citation; it cannot check free text.
- **30-minute margin.** GDELT's time is 15-minute granularity and marks when its crawler saw the article. The margin is a judgement.

## Results
| | |
|---|---|
| Moves searched / too general / not searched / no query | 4,466 / 2,028 / 338 / 4 |
| Driver: news / flow / unclear | 646 (9%) / 250 (4%) / 5,940 (87%) |
| Matching headline near the move, against a week earlier | 19.5% vs 13.1% |
| Within the same day: 3 hours before, against 9 to 12 hours before | 18.6% vs 17.1% |

The headline rates are on held-out events, excluding moves during a match. About two matches in three would be expected by chance. An agent, not a person, read 30 news-led moves (an earlier run): 6 looked right, 10 were unclear, 14 missed what the market asks.

**So a `news` label is a lead to check, not an explanation.**

## What it cannot show
- No ground truth exists and nothing was hand-labelled, so accuracy is unknown. Confidence is always low.
- The checker proves the citations are real, not that the explanation is right.
- English headlines only, no article text. A common name matches unrelated articles.
- The 2024 news download stops at 20 November, so later election moves have no news side.
- "Flow" means trading preceded the news we can see. It does not say that anyone knew anything.
- Trader scores in the pack use a whole period, so they include hindsight.

## Run it
```bash
uv run undercurrent fetch-gkg   # download GDELT titles; hours, resumable
uv run undercurrent explain     # packs, matching, rules, checks, evaluation
```
Code in `src/undercurrent/explain/` (`pack.py`, `rules.py`, `facts.py`, `grounding.py`, `evaluate.py`, `run.py`) and `src/undercurrent/news/` (`gkg.py`, `queries.py`, `match.py`).
Output: `data/derived/explain/` and `eval/explainer_eval.json`. Shown on each move page.
