# Undercurrent

**A local lab that looks for unusual price moves, orders, traders and wash-like volume in 147.7M Polymarket trades, and evaluates every detector against baselines, negative results included.**

![Undercurrent overview page](docs/img/overview.png)

Everything runs offline on one laptop: a DuckDB warehouse, model outputs as parquet files, a FastAPI API and a React site. There is no ground truth for "informed" or "wash" trading, so the project is mostly about *how to evaluate detectors without labels*: injected patterns of known size, time splits with embargoes, null models, market-level bootstrap intervals and honest baselines.

Read [docs/WRITEUP.md](docs/WRITEUP.md) for the story (about ten minutes), or open the site: the overview gives the findings, and the Guide page explains the method and every term.

## What it does

```
detect moves  ->  score orders  ->  score traders  ->  detect wash  ->  explain moves
```

1. **Price moves.** Finds jumps in a market's YES price on a logit scale with a robust, market-specific volatility, and dates each to an exact trade.
2. **Trade anomaly.** Scores every taker order for how unusual it is (Isolation Forest) and how much it resembles flow that precedes a move (boosted trees on a weak label).
3. **Trader scores.** Order markouts and a luck-adjusted edge per wallet (cluster-robust t, shrinkage, permutation test, FDR), tested for whether skill persists into a later period.
4. **Wash-like volume.** Pair round trips, rings and co-trading wallet links, with injected patterns, decoys and null models to measure recall and false positives.
5. **Move explainer.** An evidence pack and a block-exact timeline for each move, timestamped news from GDELT, and a rule-based explanation shown on the move page. A Claude Haiku layer (structured output, citations by evidence id, grounding checker) is built and tested; it runs once an API key is set. **Current state: weak.** The rules name news for 9% of moves and order flow for 4%; the rest say "unclear". See [docs/methods/explainer.md](docs/methods/explainer.md).

**Live.** The same detectors run on a stream of trades (a replay of past data, or the Polygon chain) with a `/live` page, a drift check and retraining that keeps the old model unless a new one is clearly better. A new live run first reads the blocks since the archive ends, which takes hours. See [docs/methods/live.md](docs/methods/live.md).

![The live page](docs/img/live.png)

**See every step and model in one place:** [notebooks/undercurrent_models.ipynb](notebooks/undercurrent_models.ipynb) goes from the raw data to the evaluation, retrains the models and compares alternatives. Run it with `uv sync --group notebook` and `uv run --group notebook jupyter lab notebooks/`.

The website has a page for each of these, and a [Results page](docs/img/evaluation.png) that reads every number live from the evaluation files. It borrows the layout of a prediction market and draws every market as a small picture of its own history: water for the price of Yes, ground for the money traded. In the results charts blue is our method, grey the simple alternative, light blue a variant of ours and amber a look-alike or wash-like volume. A paper boat shows how well each finding held up ([decision 0015](docs/decisions/0015-paper-water-and-a-boat.md)).

![Results page](docs/img/evaluation.png)

Market pages show the move forecast next to what then happened: the chance the model gave at the time, and an arrow where a move started ([decision 0019](docs/decisions/0019-move-forecast-on-the-market-page.md)).

![A market with its forecast](docs/img/forecast.png)

## Headline results

Numbers are copied from `data/derived/eval/*.json` (the same files the Results page reads). Intervals are 95%.

| Piece | Result | Against |
|---|---|---|
| Move detector | 0.015 vs 1.14 false "information" moves per market-day on a no-jump null; recall of injected jumps 61.2% vs 59.2% | Fixed rule: 10 points in 30 minutes |
| Move direction check | 65.7% of information moves point toward the eventual winner; +13.1 pp (10.9 to 15.3) over random windows | Placebo windows in the same market |
| Pre-move classifier | PR-AUC 0.0387 (0.0341 to 0.0452), 2.4x the base rate 0.0162 | A market-state-only model: 0.0397, 2.5x. **Matches it: the signal is the market, not the order** |
| Pre-move classifier, rebuilt | On six weeks nobody had looked at: PR-AUC 0.068 (0.059 to 0.077), 5.3x the base rate | The first model: 0.039. Trained only on earlier weeks: 0.066 against 0.031. Without order and wallet inputs: 0.068, **still the market, not the order** |
| Move forecast: does any move start within 6 hours? | Same weeks: precision 84%, recall 82%, PR-AUC 0.92 | Guessing 0.28, timetable only 0.61. Without market endings: 0.55 against 0.13. **It says when, not which way** |
| "Unusual order" score | ROC-AUC 0.40 for predicting moves | Below chance: unusual is a description, not a predictor |
| Trader skill persistence | Top decile of part-1 shrunk edge beats the rest by +0.263 log-odds (0.232 to 0.297) in part 2 | Hit rate +0.335, volume +0.037, random -0.008. **Hit rate ranks as well or better, and so does ranking by nothing but the prices a wallet buys at (+0.354)**: most of this is a price habit, not skill |
| Significant wallets | 417 of 26,218 tested wallets at 10% FDR in part 1; 76% of the 337 still positive in part 2 vs 36% of all evaluated. **With the buying price taken out: 65% vs 45%, and 169 of the 417 still pass** | 3 of 24,826 in the 2024 window. Made-up wallets with the same prices and no skill: about 228 pass |
| Wash-like volume | 5.65% of $7.31B reported volume; 17.4% in the 2024 election window vs 0.08% in recent 2026 | Precision on real data is **unmeasured** |
| Wash detector, injected | 95.6% of rings, 68.5% of pair round trips found; **8.7%** of two-market-maker decoys flagged | Linked-wallet null: 14 to 21 false links vs 69,597 found |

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
uv run undercurrent build-warehouse        # a minute or two; refuses to start with under 25 GB free disk
uv run undercurrent detect-moves           # about half a minute
uv run undercurrent score-trades           # about 13 minutes, about 5.5 GB peak memory, needs detect-moves
uv run undercurrent score-wallets          # about 6 minutes, needs score-trades
uv run undercurrent score-wallets-adjusted # about 20 minutes, the same scores with the buying price taken out
uv run undercurrent detect-wash            # about 26 minutes, up to 3 workers
uv run undercurrent forecast-moves         # the move forecast; needs the model saved by scripts/unseen_test.py
uv run undercurrent serve                  # API on http://localhost:8000 (docs at /docs)
uv run undercurrent replay --from 2026-12-08 --to 2026-12-12 --speed 60   # watch /live
uv run undercurrent live                   # the same on the Polygon chain (first catches up, takes hours)
cd web && npm ci && npm run dev      # site on http://localhost:5173
```

Run times are from the author's laptop on the full data; the commands print progress and write nothing half-finished (temp file, then rename).

## What didn't work

Left in on purpose; details in [docs/methods](docs/methods/) and the Results page.

- **The pre-move classifier is weak and memorises markets.** It scores about 0.4 PR-AUC on its training orders and 0.04 on later ones, and a model that sees only market activity nearly matches it. The rebuilt model is clearly better on clean data, but only because of what it sees of the market; the site's order list still uses the original. This is why traders are scored by markouts instead.
- **The unusual-order score is worse than chance** at predicting moves: the most unusual orders are large one-offs in quiet markets.
- **The move detector is not better at finding jumps** than a 10-point rule (61.2% vs 59.2% recall); it is better on small jumps and exact start dating, and has far fewer false alarms.
- **The trader edge score is not a better ranking than the hit rate.** It is the better estimate, not the better ranker.
- **Most of the "lasting skill" was a price habit.** Wallets that always buy favourites look good in every period, because favourites drift up in log-odds. With the price level removed, the lead of the best tenth shrinks to about a third, and copying the best wallets five minutes later loses money ([decision 0018](docs/decisions/0018-trader-ranking.md)).
- **A learned trader ranking and a more sensitive move detector were built, tested and turned down** ([0018](docs/decisions/0018-trader-ranking.md), [0017](docs/decisions/0017-second-trigger-for-moves.md)).
- **Hold-to-resolution ROI and volume do not predict skill.** The strongest "edge" wallets trade tiny dollar amounts.
- **The move explainer's news labels are mostly coincidence.** A matching headline appears near 19.0% of moves and near 13.2% of the same times a week earlier, so about two in three could be chance. The LLM layer has not been run on real data.
- **The live run has not reached the head of the chain.** It read ten hours of new trades, raised alerts and survived a forced kill, but was stopped while catching up, because free nodes need 11 to 22 hours for a six-day gap.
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
