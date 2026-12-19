# Running it live: runner, API, page, drift and retraining

The engine itself (what it computes and how it compares with the batch jobs) is in
[live-engine.md](live-engine.md). This file covers what is around it. Code: `live/runner.py`,
`api/live.py`, `live/drift.py`, `live/retrain.py`, `live/feature_sample.py`,
`web/src/pages/Live.tsx`.

## Commands
```bash
uv run undercurrent live [--name live] [--quick] [--fresh] [--retention-days 30]
uv run undercurrent replay --from 2026-12-08 --to 2026-12-12 --speed 60 [--record]
uv run undercurrent check-drift [--run NAME] [--days 7]
uv run undercurrent retrain-trades [--dry-run] [--live-run live]
uv run undercurrent serve          # then open http://localhost:5173/live
```

## Runner
One process: the engine plus the Polygon trade source. Ctrl-C finishes the batch and saves; the
same command resumes from the saved block. A new run first reads every block since the
warehouse ends; this takes hours, and the page shows how far it is. Why it works this way:
[decision 0013](../decisions/0013-live-runner.md). A status line shows the block, the delay behind
the chain, fills, alerts and, while catching up, the measured pace and time left. It refuses to
start under 25 GB free disk, if another follower is running, or on a replay's run folder.

`runner.json` in the run folder records the source, the start, what may be missing (late gaps,
ranges confirmed by one node only), node errors, memory and the last progress. A lock file held by the process tells the API whether it is alive; alive but silent for
3 minutes shows as **stalled**.

**First run on the real chain** (19 December 2026, stopped on purpose during the catch-up). It read
23,500 blocks, from the end of the warehouse to 13 December 09:47 UTC: 712,214 fills, 386,157 orders
of which 140,529 (36%) could be scored, and 163 alerts (100 moves, 57 unusual orders, 6 wash-like), 9
of them withdrawn since. No node errors, 1.3 GB of memory, 37 s of engine time in total. Killed with
`kill -9` and restarted, it resumed from its last checkpoint: all 53 alerts raised before the kill
were there afterwards with the same times, and the saved trade files hold no fill twice.

**Not shown by this run:** it never reached the head of the chain, so there is no measurement of the
full system at live speed, and nobody has checked these alerts by hand. The free nodes gave 5 to 10
blocks a second, so the six-day gap needs roughly 11 to 22 hours. The same command continues from the
saved block.

## API (read-only)
| Endpoint | Gives |
|---|---|
| `/api/live/runs` | runs, replay or live, engine state |
| `/api/live/status?run=` | block, data time, delay, fills per minute, counts, catch-up progress |
| `/api/live/alerts?run=&type=&status=&kind=&min_severity=&market=&hide_*=&updated_since=&cursor=` | the feed |
| `/api/live/alerts/{id}` and `/series` | one alert with its history; 1-minute prices |
| `/api/live/health?run=&minutes=` | fills, delay and processing time per minute |
| `/api/eval/live`, `/api/eval/chain`, `/api/eval/drift` | evaluation files |

A missing run is an empty answer. Market questions come from the chain, where anyone can create a
market with any text: control and direction-override characters are removed and long text is cut,
and the site renders it as text only.

## Page
`/live` polls every 5 seconds and stops while the tab is hidden. Market resolutions are hidden by
default (about half of move alerts), reversals can be hidden too. Withdrawn, restarted, limited
history and caught-up alerts are labelled rather than removed. The detail view separates what was
known when the alert was raised from what is known now. Numbers about reliability are read from
`live_eval.json`. The price chart uses the run's own trade files, which are written hourly, so a
very recent alert has no chart yet.

## Drift check
**Question:** do recent orders still look like the ones the trade models were fitted on?

**Method.** For every model feature, both scores and the market category mix: the population
stability index (PSI) between the run's recorded orders and the training period (before 8
November 2026 18:00 UTC). Plus two alert rates (unusual orders per scored order, move alerts per
day). The same is computed for every window of the same length after the training period and
before the recent one. A measure is flagged above the largest of those values, never below PSI
0.1 (rates: never within 25% of normal). **Drifted** means more measures flagged than any normal
window had when judged against the others.

**Result** (replay of 8 to 11 December, 76,339 orders, 7 normal windows of 4 days):
1 of 25 measures flagged (`share_24h`, an order's share of the market's day volume: PSI 0.30
against a threshold of 0.30), where normal windows had 0 to 9. Verdict: **within normal
variation**.

**Read this with care.** The check is weak. Several features move a lot in *every* week because
they grow with the length of the data: wallet age (PSI 2.3 against training) and prior orders,
markets and volume are larger later simply because more history exists. That lifts their
thresholds so far that only a very large change would show. The market mix also moved (politics
39% of training orders, 5% recently: the training data holds the 2024 election), which normal
windows share. The latest normal window (4 to 8 December) had 9 measures above everything
before it, which sets the bar for the verdict.

## Retraining
`retrain-trades` builds features with the batch code, trains a challenger with the batch recipe
on everything before a cut, picks trees and calibrates on the next 10 days, and compares with the
current model on the 7 days after that (6-hour gaps at both cuts). The bootstrap resamples
markets, the same draws for both models. It promotes only if the whole 95% interval of the PR-AUC
difference is above zero, the gain is at least 5% and the test has at least 200 positive orders.
Model A (the unusual score) is never refitted: it has no target, so nothing could show a new one
is better, and the alert threshold depends on it. Each run is a line in
`data/derived/models/retrain_log.jsonl`; a real run saves the challenger under
`models/versions/`, and a promotion keeps the replaced file there. A running engine picks up a new
model at its next start.

**Result** (dry run of 19 December 2026; no model was written):

| | Current model | Challenger |
|---|---|---|
| Test PR-AUC (95% interval) | 0.0435 (0.0327 to 0.0598) | 0.0485 (0.0357 to 0.0698) |
| ROC-AUC | 0.717 | 0.726 |
| Brier score | 0.01898 | 0.01894 |

Trained on 2,223,782 orders before 25 November, tested on 119,655 orders (2,342 positive, 4,465
markets) from 5 to 12 December. The difference in PR-AUC is +0.0050 (95% +0.0002 to +0.0109),
11.5% relative, so the rule says promote. **Read this with care:** the lower end is barely above
zero, one test week is one draw, and a baseline that uses only the market's state scores 0.0433,
about the same as the current model. Nothing was promoted.

With `--live-run`, the run's trade files after the warehouse ends are added (and moves detected
again in the markets they touch). This path is covered by a parity test on synthetic data, not yet
by real live data. `score-trades` still overwrites the model file, as before.
