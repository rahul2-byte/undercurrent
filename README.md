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
| **Live** | The running system: predictions and their results | `/` |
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
5. **Move explainer.** An evidence pack and a block-exact timeline for each move, timestamped news from GDELT, and a rule-based explanation. **Weak so far:** most moves stay "unclear". See [docs/methods/explainer.md](docs/methods/explainer.md).

![Results page](docs/img/evaluation.png)

The [Results page](docs/img/evaluation.png) reads every number from the evaluation files. In its charts blue is our method, grey the simple alternative, and a paper boat shows how well each finding held up ([decision 0015](docs/decisions/0015-paper-water-and-a-boat.md)). [docs/WRITEUP.md](docs/WRITEUP.md) tells the story in about ten minutes, and [the notebook](notebooks/undercurrent_models.ipynb) goes from raw data to evaluation, retrains the models and compares alternatives (`uv sync --group notebook`, then `uv run --group notebook jupyter lab notebooks/`).

## Headline results

Numbers are copied from `data/derived/eval/*.json`, the files the Results page reads. Intervals are 95%.

| Piece | Result | Against |
|---|---|---|
| Move detector | 0.23 false alarms per market-day where nothing happened (0.014 that look lasting); finds 61.1% of planted jumps | A 10-points-in-30-minutes rule: 1.13 and 59.0% |
| Which way a move points | 65.6% of information moves point toward the eventual winner | +13.6 pp (11.4 to 15.8) over random windows in the same market |
| Will a move start within 6 hours? | Six weeks nobody had looked at: precision 84%, recall 82%, PR-AUC 0.92 | Guessing 0.28, timetable only 0.62. Without market endings: 0.54 against 0.13 |
| Does this order come before a move? | Same weeks: PR-AUC 0.066 (0.057 to 0.074), 5.2x the base rate | The first model: 0.038. Without order and wallet inputs: 0.066, so **the signal is the market, not the order** |
| Do good traders stay good? | 65% of the significant wallets stay positive in part 2, with the buying price taken out | 45% of all wallets. 168 of 414 still pass; about 228 made-up wallets with no skill pass too |
| Wash-like volume | 5.66% of $7.31B; 17.5% in the 2024 election window, 0.08% in recent 2026 | Precision on real data is **unmeasured** |
| Wash detector, planted patterns | Finds 95.7% of rings and 68.5% of round trips | Flags **8.7%** of market-maker look-alikes; 20 to 24 false links against 69,521 found |

## Architecture

```mermaid
flowchart LR
  HF[("Hugging Face dataset<br/>SII-WANGZJ/Polymarket_data")] -->|download_data.py<br/>row-group range requests| RAW[data/raw parquet]
  RAW -->|build-warehouse| WH[(warehouse.duckdb<br/>trades, markets, bars)]
  WH --> M[detect-moves] --> D[(data/derived<br/>parquet + eval JSON)]
  WH --> T[score-trades] --> D
  D --> W[score-wallets] --> D
  WH --> X[detect-wash] --> D
  CHAIN[(Polygon blocks)] --> LIVE[live] --> L[(data/live)] --> API[FastAPI :8000]
  WH --> API
  D --> API
  API -->|JSON| WEB[React + TypeScript :5173]
```

The warehouse holds facts and is rebuilt from scratch; model outputs live in `data/derived/` so a model can be rerun without touching facts ([decision 0005](docs/decisions/0005-derived-outputs.md)). More in [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md).

## Data

- **Source:** the public Hugging Face dataset [`SII-WANGZJ/Polymarket_data`](https://huggingface.co/datasets/SII-WANGZJ/Polymarket_data), MIT licence, release tag `v2026-12-14` (pinned).
- **Slice:** two windows, 1 Oct to 1 Dec 2024 (US election) and 15 Oct to 12 Dec 2026, about 5 GB out of 51 GB. 147,743,930 trades, 800,097 markets, 740,794 wallets, $7.31B volume.
- **Why not Polymarket's own API:** it is not reachable from the author's location, so the build uses a public archive and the public blockchain. See [decision 0001](docs/decisions/0001-data-slice.md).
- Data is never committed; tests use tiny fixtures built in code.

## Quick start

Requires Python 3.12+ with [uv](https://docs.astral.sh/uv/), and Node for the site. Data goes to `data/` (set `UNDERCURRENT_DATA` to move it).

```bash
uv run scripts/download_data.py          # about 5 GB, resumable
uv run undercurrent fix-block-times      # real block times for the 2024 part, from public Polygon nodes
uv run undercurrent build-warehouse      # a minute or two; needs 25 GB of free disk
uv run undercurrent detect-moves         # under a minute, then its evaluation
uv run undercurrent score-trades         # about 13 minutes, 5.5 GB of memory at its peak
uv run undercurrent score-wallets        # about 26 minutes
uv run undercurrent detect-wash          # about 6 minutes
uv run undercurrent fit-live-forecast    # the model behind the live predictions, about a minute

uv run undercurrent serve                # API on http://localhost:8000
cd web && npm ci && npm run dev          # site on http://localhost:5173
uv run python scripts/build_demo.py      # optional: a copy that needs no database, in web/dist-demo

uv run undercurrent replay --from 2026-12-08 --to 2026-12-09 --speed 60   # watch the board on past trades
uv run undercurrent live --quick --history-hours 24                       # or on the chain, now
```

The move explainer is `uv run undercurrent fetch-gkg` (hours, resumable), then `explain`. The clean test on six unseen weeks, and the rebuilt order model and move forecast that come out of it, need those weeks first (about 8 GB more):

```bash
uv run scripts/download_data.py --data-dir data/unseen --window autumn_2026 2026-09-01 2026-10-15
UNDERCURRENT_DATA=data/unseen uv run undercurrent build-warehouse
UNDERCURRENT_DATA=data/unseen uv run undercurrent detect-moves
uv run scripts/unseen_test.py inputs && uv run scripts/unseen_test.py run
uv run undercurrent score-premove && uv run undercurrent forecast-moves
```

Run times are from the author's laptop on the full data; the commands print progress and write nothing half-finished (temp file, then rename).

## What didn't work

Left in on purpose; details in [docs/methods](docs/methods/) and on the Results page.

- **The order itself says almost nothing about a coming move.** A model that sees only market activity does as well as one that also sees the order and the wallet. The "unusual order" score is worse than chance at it (ROC-AUC 0.41): unusual is a description, not a prediction.
- **Most of the "lasting skill" of traders was a price habit.** Wallets that always buy favourites look good in every period. With the price taken out, the lead of the best tenth shrinks to about a third, and copying the best wallets five minutes later loses money ([decision 0018](docs/decisions/0018-trader-ranking.md)).
- **The move detector is barely better at finding jumps** than a 10-point rule. It is better at small jumps and exact starts, and raises far fewer false alarms.
- **Two better-looking models were turned down by their tests:** a learned trader ranking ([0018](docs/decisions/0018-trader-ranking.md)) and a more sensitive move detector ([0017](docs/decisions/0017-second-trigger-for-moves.md)).
- **News labels are mostly coincidence.** A matching headline appears near 19.5% of moves and near 13.1% of the same times a week earlier.
- **Most sudden moves still come without a prediction.** In the replay the board announced 21% of them and missed 981. It also promised more than it kept: 83% on average, 70% came true, and in 71 of the 229 hits the price later came back. Many hits are matches being decided, where jumps are common.

The code of what was turned down is kept under the git tag `full-research`; the main branch holds only what the site and the results use ([decision 0022](docs/decisions/0022-one-of-everything.md)).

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

More: [docs/WRITEUP.md](docs/WRITEUP.md) (article), [docs/DEMO.md](docs/DEMO.md) (3-minute walkthrough).

Next: let the live board run for weeks and compare its record with the replay, and publish the newest log fingerprint somewhere public.

## Licence

Code: [MIT](LICENSE). The trade data is not included; it comes from the Hugging Face dataset above under its own MIT licence. This project is not affiliated with Polymarket.
