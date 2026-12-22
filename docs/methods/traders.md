# Trader scores

## What it answers
Which wallets' orders keep being followed by favourable prices, beyond what luck and the price they pay would give?

## How it works
1. **Markout:** how far the logit price moved after an order, in the order's own direction, at 1, 6 and 24 hours. Only trades after the order's own block count. An unobserved horizon is left blank, not zero.
2. Per wallet: a USD-weighted mean 6-hour markout, with a standard error that treats each market as one cluster.
3. **Shrink** it toward the average (empirical Bayes), so thin histories do not top the list.
4. **Luck check:** for wallets with at least 30 orders in 20 markets, flip each market's sign at random and see how often chance does as well.
5. Correct for testing many wallets (Benjamini-Hochberg, 10% false discovery).
6. **Take the price out:** subtract the average markout of all orders of the same period at the same price bucket (16) and direction, then repeat steps 2 to 5.
7. Separately, an Isolation Forest scores how unusual each wallet is.

Periods: part 1 is recent orders before 19 November 2026, part 2 from 20 November. The 2024 window is its own period.

## Why this way
- **Markouts.** A buyer and a seller at the same moment get opposite values, so "this market is about to move" cancels. What is left is direction skill.
- **Wallets, not orders.** One lucky order proves nothing.
- **Price adjustment.** A wallet that always buys favourites gains in log-odds because favourites drift up on that scale. That is a habit, not skill.
- "Unlikely to be luck" on the site needs a pass both before and after the price is taken out.

## Results
| Period | Tested | Pass before | Pass after price | Pass both |
|---|---|---|---|---|
| Part 1 | 26,218 | 414 | 747 | 168 |
| Part 2 | 17,735 | 239 | 438 | 107 |
| 2024 | 24,841 | 3 | 2,538 | 3 |

Made-up wallets (real markets, sizes and prices, no skill) pass the unadjusted test about 228 times in part 1, and the adjusted one about 50 times.

**Persistence** (rank on part 1, measure part 2; 23,532 wallets active in both). Shrunk edge, top tenth minus the rest: +0.263 (0.234 to 0.294). Volume +0.037, random -0.001. The plain hit rate does better: +0.335.

| Passed in part 1 | Wallets | Ahead in part 2 | Ahead of their prices |
|---|---|---|---|
| Before adjustment | 334 | 76% | 65% |
| Both tests | 137 | 79% | 78% |
| All wallets | 23,532 | 36% | 45% |

So the lead of the passers is real but smaller than it first looked. Much of the persistence is price level, and copying top wallets did not pay ([decision 0018](../decisions/0018-trader-ranking.md); code in tag `full-research`).

## What it cannot show
- The adjusted count is **not** a count of skilled wallets. In quiet markets an order that goes nowhere beats the average, every time.
- The luck check assumes a market's result is as likely above as below zero. Excess markouts are skewed: it is too generous for buyers of favourites and in 2024.
- An edge in log-odds is not profit. Some top-edge wallets trade very small sums.
- Takers only. Linked wallets of one owner count separately, and wash trades are not removed.
- Two short periods. Nothing here says why a wallet does well.

## Run it
```bash
uv run undercurrent score-wallets     # both the plain and the price-adjusted scores
```
Code in `src/undercurrent/wallets/`: `markouts.py`, `stats.py`, `scores.py`, `adjusted.py`, `evaluate.py`, `run.py`. Choices: [decision 0008](../decisions/0008-trader-scores.md).
