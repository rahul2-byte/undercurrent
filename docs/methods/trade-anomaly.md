# Trade anomaly model

## What it answers
How unusual is each order, and how much does it look like trading that comes before a price move? Nobody has labelled informed orders, so the first score needs no labels and the second uses a weak one.

## How it works
1. The unit is a taker order: one taker's fills in one block of one market, in one direction on YES. 53.96M fills give 32.3M orders.
2. Features use only earlier orders: size against the market's last 500 orders (within 7 days), slippage, the wallet's history, recent volatility and volume, price level. Tests change later trades and require earlier features to stay identical.
3. **Model A**, "unusual": an Isolation Forest (100 trees, 256 rows each), no labels.
4. **Model B**, "before a move": gradient boosting on 20 features (31 leaves, learning rate 0.08), then Platt calibration.
5. B's label is weak: an `information` move in the same direction starts within 6 hours ([moves](moves.md)).
6. Split by time with 6-hour gaps: train on 2024 and up to 8 November 2026, validate 9 to 25 November, test from 26 November.
7. Each order gets up to 4 plain-language reasons; size, price and timing reasons need at least $50.

## Why this way
- **Orders, not fills.** One order sweeping five price levels would otherwise be flagged five times.
- **An ablation.** A model with 7 market features and nothing about the order or wallet, because the label is mostly a property of the market.
- **Time split.** Random splits would leak: the model memorises markets.

## Results
Test set: 4,367,628 labelled orders, 70,616 positive, base rate 1.62%. Intervals are 95%, resampling markets.

| | PR-AUC | ROC-AUC |
|---|---|---|
| Base rate | 0.0162 | 0.50 |
| Big-trade rule | 0.0162 | 0.52 |
| Model A | 0.0126 | 0.41 |
| Model B | 0.0398 (0.0347 to 0.0475) | 0.74 |
| Market-state only | 0.0385 (0.0332 to 0.0462) | 0.74 |

**The main lesson.** B is about 2.5 times the base rate, and the market-only model does as well. The signal is "this market is about to move", not "this order is informative". Model A is worse than guessing: the most unusual orders are less likely than average to precede a move. Unusual is a description, not a predictor.

**Rebuilt model, tested once on six untouched weeks** ([decision 0016](../decisions/0016-an-untouched-test.md)). It has 65 inputs (mostly the market's last day and related markets), smaller trees, and weights that stop busy markets dominating.

| PR-AUC | Frozen, 4 Sep to 14 Oct | Forward, 1 to 14 Oct |
|---|---|---|
| Guessing | 0.0127 | 0.0109 |
| First model (B) | 0.0379 | 0.0288 |
| Rebuilt model | 0.0659 | 0.0640 |
| Rebuilt, market inputs only | 0.0660 | 0.0612 |

The order and the wallet add nothing. A small neural network did not change the verdict ([decision 0016](../decisions/0016-an-untouched-test.md); code in tag `full-research`).

**An easier question.** "Does a move of any kind start within 6 hours?" reaches PR-AUC 0.919 (guessing 0.28), with 84% precision at 82% recall. About half of those moves are markets ending; for the others it is 0.55 (guessing 0.13). It says when, never which way.

## What it cannot show
- No order-level lift over market activity, and nothing about intent.
- The rebuilt model uses the planned end time and a market flag from a later snapshot. Without them it scores a little lower, so read its scores as up to 0.02 too high in the worst case.
- The label comes from our own detector, which misses moves and raises false ones.
- Wallet age is cut off by the data windows: "fresh" means fresh in our data.
- The site's list of unusual orders still uses the first model; market pages use the rebuilt one for the move forecast.

## Run it
```bash
uv run undercurrent score-trades      # first model: every order, both scores
uv run undercurrent score-premove     # rebuilt model's score for later orders
uv run undercurrent forecast-moves    # move forecast on market pages
```
Code in `src/undercurrent/trades/`: `core.py` (features, label), `run.py`, `recipe.py` and `context.py` (rebuilt model), `unseen.py` (clean test). Choices: [decision 0007](../decisions/0007-trade-anomaly-design.md).
