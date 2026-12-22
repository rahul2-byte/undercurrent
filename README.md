# Undercurrent

**It watches every Polymarket trade as it reaches the blockchain, says when a market is about to jump, and then checks itself.**

![The live board](docs/img/board.png)

Every prediction is a thread, like an e-mail conversation: what was noticed and why, what changed, and how it ended. *Came true*, *did not happen* and *we missed this* are shown alike, next to the score of markets drawn at random.

![One prediction from first post to result](docs/img/thread.png)

## Highlights

- **Predictions that hold up.** In a five-day replay of all trades (8 to 12 December 2026), 229 of 327 predictions came true: **70%, against 3.4% for markets drawn at random** at the same moments. Half of the hits were posted at least 49 minutes before the move. "Come true" is strict: the move has to be large, sudden and still standing ten minutes later.
- **Better than the obvious rule.** On weeks the model had not seen, its first warning in a market was right 83% of the time. "Most money in the last hour", speaking as often, was right 43% of the time.
- **Real time on free infrastructure.** One laptop process reads new Polygon blocks a median of 23 seconds after they are made, scores each order in memory and survives a `kill -9` without losing or repeating a trade.
- **A wrong clock found in a public dataset.** The archive's 2024 timestamps ran up to 11.6 hours slow. Undercurrent traced it to an assumed 2 seconds per block, repaired 14.6 million trades from the chain's own block times (typical error: 25 minutes before, 1 second after) and computed every result it touches again ([decision 0020](docs/decisions/0020-real-block-times.md)).
- **Negative results left in.** Two better-looking models were turned down because the test said so, and most "skilled traders" turned out to have a price habit.

The project has two halves, and so does the site.

| | What it is | Where |
|---|---|---|
| **Live** | The running system: predictions, their results, and the feed of every alert | `/`, `/live` |
| **Research** | Why to trust it: detectors, tests, baselines and failures on 147.7M past trades | `/research`, `/evaluation`, [the notebook](notebooks/undercurrent_models.ipynb) |

## Live: how a prediction is made

```
Polygon block -> trades -> 21 facts about the market's last day -> chance of a sudden move
   -> 80% or more: a thread opens, and a random market is drawn as its control
   -> the move detector says what happened -> the thread closes, right or wrong
```

- It says **that** the price will jump within 6 hours, **not which way**. The research found almost nothing in the direction.
- Short-lived crypto "Up or Down" markets are read but get no predictions: they jump by design.
- The 80% threshold was fixed before any result was read. Two posting rules changed after a first look at one replayed day, 8 December 2026, and the note says which.
- Each post carries the fingerprint of the post before it, so an edited post would show.

The rules and what the first run taught are in [decision 0021](docs/decisions/0021-live-predictions.md); how the system runs is in [docs/methods/live.md](docs/methods/live.md).

## Research: what it does

Everything runs offline on one laptop: a DuckDB warehouse, model outputs as parquet files, a FastAPI API and a React site. There is no list of truly "informed" or "wash" trades, so the work is mostly about *how to evaluate detectors without labels*: planted patterns of known size, time splits with gaps, null models, intervals that treat markets as units, and simple baselines.

1. **Price moves.** Finds jumps in a market's YES price on a logit scale with a robust, market-specific volatility, and dates each to an exact trade.
2. **Orders.** Scores every taker order for how unusual it is (Isolation Forest) and how much it resembles flow that precedes a move (boosted trees on a weak label).
3. **Traders.** Order markouts and a luck-adjusted edge per wallet (cluster-robust t, shrinkage, permutation test, FDR), tested for whether skill persists into a later period.
4. **Wash-like volume.** Pair round trips, rings and co-trading wallet links, with injected patterns, decoys and null models to measure recall and false positives.
5. **Move explainer.** An evidence pack and a block-exact timeline for each move, timestamped news from GDELT, and a rule-based explanation. **Weak so far:** most moves stay "unclear". A Claude Haiku layer is built and tested; it runs once an API key is set. See [docs/methods/explainer.md](docs/methods/explainer.md).

![Results page](docs/img/evaluation.png)

The [Results page](docs/img/evaluation.png) reads every number from the evaluation files. In its charts blue is our method, grey the simple alternative, and a paper boat shows how well each finding held up ([decision 0015](docs/decisions/0015-paper-water-and-a-boat.md)). [docs/WRITEUP.md](docs/WRITEUP.md) tells the story in about ten minutes, and [the notebook](notebooks/undercurrent_models.ipynb) goes from raw data to evaluation, retrains the models and compares alternatives (`uv sync --group notebook`, then `uv run --group notebook jupyter lab notebooks/`).

## Headline results

Numbers are copied from `data/derived/eval/*.json` (the same files the Results page reads). Intervals are 95%.

| Piece | Result | Against |
|---|---|---|
| Move detector | 0.014 vs 1.13 false "information" moves per market-day on a no-jump null; recall of injected jumps 61.1% vs 59.0% | Fixed rule: 10 points in 30 minutes |
| Move direction check | 65.6% of information moves point toward the eventual winner; +13.6 pp (11.4 to 15.8) over random windows | Placebo windows in the same market |
| Pre-move classifier | PR-AUC 0.0398 (0.0347 to 0.0475), 2.5x the base rate 0.0162 | A market-state-only model: 0.0385, 2.4x. **Matches it: the signal is the market, not the order** |
| Pre-move classifier, rebuilt | On six weeks nobody had looked at: PR-AUC 0.066 (0.057 to 0.074), 5.2x the base rate | The first model: 0.038. Trained only on earlier weeks: 0.064 against 0.029. Without order and wallet inputs: 0.066, **still the market, not the order** |
| Move forecast: does any move start within 6 hours? | Same weeks: precision 84%, recall 82%, PR-AUC 0.92 | Guessing 0.28, timetable only 0.62. Without market endings: 0.54 against 0.13. **It says when, not which way** |
| "Unusual order" score | ROC-AUC 0.41 for predicting moves | Below chance: unusual is a description, not a predictor |
| Trader skill persistence | Top decile of part-1 shrunk edge beats the rest by +0.263 log-odds (0.234 to 0.294) in part 2 | Hit rate +0.335, volume +0.037, random -0.001. **Hit rate ranks as well or better, and so does ranking by nothing but the prices a wallet buys at (+0.354)**: most of this is a price habit, not skill |
| Significant wallets | 414 of 26,218 tested wallets at 10% FDR in part 1; 76% of the 334 still positive in part 2 vs 36% of all evaluated. **With the buying price taken out: 65% vs 45%, and 168 of the 414 still pass** | 3 of 24,841 in the 2024 window. Made-up wallets with the same prices and no skill: about 228 pass |
| Wash-like volume | 5.66% of $7.31B reported volume; 17.5% in the 2024 election window vs 0.08% in recent 2026 | Precision on real data is **unmeasured** |
| Wash detector, injected | 95.7% of rings, 68.5% of pair round trips found; **8.7%** of two-market-maker decoys flagged | Linked-wallet null: 20 to 24 false links vs 69,521 found |

Regenerate with `uv run undercurrent detect-moves`, `score-trades`, `score-wallets` and `detect-wash` (see Quick start). Each command rewrites its JSON in `data/derived/eval/`.

## Architecture

```mermaid
flowchart LR
  HF[("Hugging Face dataset<br/>SII-WANGZJ/Polymarket_data")] -->|download_data.py<br/>row-group range requests| RAW[data/raw parquet]
  RAW -->|build-warehouse| WH[(warehouse.duckdb<br/>trades, markets, bars)]
  WH --> M[detect-moves] --> D[(data/derived<br/>parquet + eval JSON)]
  WH --> T[score-trades] --> D
  D --> W[score-wallets] --> D
  WH --> X[detect-wash] --> D
  WH --> API[FastAPI :8000]
  D --> API
  API -->|JSON| WEB[React + TypeScript :5173]
```

The warehouse holds facts and is rebuilt from scratch; model outputs live in `data/derived/` so a model can be rerun without touching facts ([decision 0005](docs/decisions/0005-derived-outputs.md)). More in [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md).

## Data

- **Source:** the public Hugging Face dataset [`SII-WANGZJ/Polymarket_data`](https://huggingface.co/datasets/SII-WANGZJ/Polymarket_data), MIT licence, release tag `v2026-12-14` (pinned).
- **Slice:** two windows, 1 Oct to 1 Dec 2024 (US election) and 15 Oct to 12 Dec 2026, about 5 GB out of 51 GB. 147,743,930 trades, 800,097 markets, 740,794 wallets, $7.31B volume.
- **Why not Polymarket's own API:** it is not reachable from the author's location, so the build uses a public archive and, later, on-chain data. See [decision 0001](docs/decisions/0001-data-slice.md).
- Data is never committed; tests use tiny fixtures built in code.

## Quick start

Requires Python 3.12+ with [uv](https://docs.astral.sh/uv/), and Node for the site. Data goes to `data/` (set `UNDERCURRENT_DATA` to move it).

```bash
uv run scripts/download_data.py            # about 5 GB, resumable
uv run undercurrent fix-block-times         # real block times for the 2024 part, from public Polygon nodes
uv run undercurrent build-warehouse        # a minute or two; refuses to start with under 25 GB free disk
uv run undercurrent detect-moves           # about half a minute
uv run undercurrent score-trades           # about 13 minutes, about 5.5 GB peak memory, needs detect-moves
uv run undercurrent score-wallets          # about 6 minutes, needs score-trades
uv run undercurrent score-wallets-adjusted # about 20 minutes, the same scores with the buying price taken out
uv run undercurrent detect-wash            # about 6 minutes
uv run undercurrent forecast-moves         # the move forecast; needs the model saved by scripts/unseen_test.py
uv run undercurrent fit-live-forecast      # the model behind the live predictions, about a minute
uv run undercurrent serve                  # API on http://localhost:8000 (docs at /docs)
uv run undercurrent replay --from 2026-12-08 --to 2026-12-09 --speed 60   # watch the board on past trades
uv run undercurrent live --quick --history-hours 24   # the same on the Polygon chain; catches up one day first
cd web && npm ci && npm run dev      # site on http://localhost:5173
```

Run times are from the author's laptop on the full data; the commands print progress and write nothing half-finished (temp file, then rename).

## What didn't work

Left in on purpose; details in [docs/methods](docs/methods/) and the Results page.

- **The pre-move classifier is weak and memorises markets.** It scores about 0.4 PR-AUC on its training orders and 0.04 on later ones, and a model that sees only market activity nearly matches it. The rebuilt model is clearly better on clean data, but only because of what it sees of the market; the site's order list still uses the original. This is why traders are scored by markouts instead.
- **The unusual-order score is worse than chance** at predicting moves: the most unusual orders are large one-offs in quiet markets.
- **The move detector is not better at finding jumps** than a 10-point rule (61.1% vs 59.0% recall); it is better on small jumps and exact start dating, and has far fewer false alarms.
- **The trader edge score is not a better ranking than the hit rate.** It is the better estimate, not the better ranker.
- **Most of the "lasting skill" was a price habit.** Wallets that always buy favourites look good in every period, because favourites drift up in log-odds. With the price level removed, the lead of the best tenth shrinks to about a third, and copying the best wallets five minutes later loses money ([decision 0018](docs/decisions/0018-trader-ranking.md)).
- **A learned trader ranking and a more sensitive move detector were built, tested and turned down** ([0018](docs/decisions/0018-trader-ranking.md), [0017](docs/decisions/0017-second-trigger-for-moves.md)).
- **Hold-to-resolution ROI and volume do not predict skill.** The strongest "edge" wallets trade tiny dollar amounts.
- **The move explainer's news labels are mostly coincidence.** A matching headline appears near 19.5% of moves and near 13.1% of the same times a week earlier, so about two in three could be chance. The LLM layer has not been run on real data.
- **Most sudden moves still come without a prediction.** The board speaks only from 80%; in the replay it announced 21% of the moves and missed 981. It also promised more than it kept there: 83% on average, 70% came true. In 71 of the 229 hits the price later came back. Many of its hits are matches being decided, where jumps are common.
- **The wash detector flags 8.7% of market-maker look-alikes**, and its real-data precision is unmeasured (`detect-wash` exports a human review set, which is unlabelled and kept out of the repo because it lists real wallets).

## Limitations

- Short windows: one election, one calm period, and six earlier weeks used once as a clean test. The next clean test needs newer data.
- Labels are weak or synthetic. Injected patterns measure recall on what we thought of, not on what exists.
- Wallets are separate addresses; there are no funding links, so one owner's wallets are not joined.
- Wallet history is truncated by the data windows.
- Results describe this archive, not Polymarket as it is today.

**No accusations.** Scores flag statistical patterns in public trade data. "Unusual", "wash-like" and "linked" describe fills, not intent; legitimate market makers, funds and hedgers can look the same. Nothing here says anything about any person.

## Tech stack and checks

Python 3.12, DuckDB, FastAPI, scikit-learn, NumPy, SciPy, PyArrow; React, TypeScript, Vite, lightweight-charts for time series, small hand-written SVG charts for the evaluation. Python is managed with `uv`.

```bash
uv run ruff check . && uv run pytest -q && (cd web && npm run build)
```

## About how it was built

Built with AI coding agents. The design, evaluation and review decisions are documented in [docs/decisions](docs/decisions/) (one short file per choice), and each model has a methods note in [docs/methods](docs/methods/). A cross-model review reads every change before it is merged.

`Refs: HUB-n` lines in commit messages point to the author's private task tracker.

More: [docs/WRITEUP.md](docs/WRITEUP.md) (article), [docs/DEMO.md](docs/DEMO.md) (3-minute walkthrough), [docs/ROADMAP.md](docs/ROADMAP.md).

## Licence

Code: [MIT](LICENSE). The trade data is not included; it comes from the Hugging Face dataset above under its own MIT licence. This project is not affiliated with Polymarket.
