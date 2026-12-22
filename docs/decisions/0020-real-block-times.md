# 0020: Real block times for the 2024 trades

## Context
The overview showed five stretches of 7 to 12 hours in October and November 2024 without a single
trade. The first guess was missing data. Three checks said otherwise:

1. **No trades are missing.** The last trade before each gap and the first one after it are in
   neighbouring blocks (for example 62,899,999 and 62,900,000).
2. **The clock is wrong.** Polygon's own time for block 62,899,999 is 11 October 2024 09:01, the
   dataset says 01:38. Every jump sits on a round block number.
3. **The reason is visible.** In the affected stretches the dataset's clock runs at exactly 2.0000
   seconds per block. Polygon needed about 2.13 to 2.15 then. Where the source had no block time, it
   seems to have filled in 2 seconds per block, fell further and further behind, and was set right
   at the next stretch that had real times.

On random 2024 trades the source was off by 25 minutes at the median and by 10 hours at worst. The
2026 windows, including the unseen weeks of decision 0016, match the chain to the second.

## Why it matters here
Block numbers and the order of trades were always right, so prices, volumes and "who traded before
whom" were not affected. Anything measured in hours was: "within 6 hours" labels, volatility per
minute, the hour of the day, wallet results after 6 hours, and above all the match between a price
move and the news of that hour. The 2024 window is also part of the models' training data.

## Decision
- `undercurrent fix-block-times` reads the real time of every 250th block from public Polygon nodes
  and puts a straight line between them. It runs once, between download and `build-warehouse`.
- It rewrites only the raw parts of the 2024 window and keeps the originals in
  `raw/original_times/`. Everything after the raw files then needs no special case.
- It measures its own error on other blocks, before and after, in `derived/eval/block_times.json`.
- Every result that the 2024 trades feed into, and that the site shows, was computed again. The
  unseen test of decision 0016 was run a second time for this reason only: same recipe, same rules,
  corrected training data. Both results are in its note.
- Not run again: the live engine comparison, the drift check, the retraining dry run, the two
  tuning sweeps, and the move detector variant that was turned down. The first two measure 2026
  data, whose clock was right; the others only led to choices that stay as they were.

## What it changed
Less than feared. No conclusion turned around, because the tests run on 2026 data and only the
training data and the 2024 window were affected.

| Result | Wrong clock | Real clock |
|---|---|---|
| Planted jumps found (fixed rule) | 61.2% (59.2%) | 61.1% (59.0%) |
| False lasting moves per market-day (fixed rule) | 0.0152 (1.137) | 0.0141 (1.132) |
| Moves toward the winner, above random windows | +13.1 points | +13.6 points |
| First order model, PR-AUC (market activity only) | 0.0387 (0.0397) | 0.0398 (0.0385) |
| Rebuilt order model on the unseen weeks (first model) | 0.068 (0.039) | 0.066 (0.038) |
| The same, trained on earlier weeks only | 0.066 (0.031) | 0.064 (0.029) |
| Is any move coming? PR-AUC | 0.919 | 0.919 |
| Wallets that pass the luck test, of 26,218 | 417 | 414 |
| The same, with the buying price taken out | 169 | 168 |
| Wash-like share of volume (2024 window) | 5.65% (17.4%) | 5.66% (17.5%) |
| Co-trading links (false ones in shifted data) | 69,597 (14, 21) | 69,521 (24, 20) |
| News near a move, against the same times a week earlier | 19.0% vs 13.2% | 19.5% vs 13.1% |
| Lead of the top tenth of traders | +0.263 | +0.263 |

## Alternatives turned down
- **Drop the affected stretches.** They hold about half of the 2024 window, including election night.
- **Assume 2.14 seconds per block.** Good to minutes, not seconds, and the chain is free to ask.
- **Ask for every block.** 2.5 million requests for an improvement of seconds.

## Consequences
- The earlier 2024 numbers in the git history, and the detailed tables in `docs/methods/` that say
  so at the top, were computed on the wrong clock. README, write-up and site show the new ones.
- The dataset is used by others. Reporting this to its maintainers is worth doing; that is the
  project owner's call, because it means posting in public under their name.
