# 0018: Ranking traders, and how much of it is only the price they buy at

## Context
Wallets scored on part 1 (15 October to 18 November 2026) and measured on part 2 (from 20
November): ranking by the plain hit rate did better than our shrunk edge (top tenth minus rest,
average 6-hour edge: +0.335 against +0.264). Code: `wallets/ranking.py`,
`scripts/eval_trader_ranking.py`.

## Why the hit rate wins (dev pair, 23,532 wallets)
- **Price level.** Each order was compared with the average order of the same period at the same
  side price and direction. A ranking that knows only *which prices a wallet buys at*, nothing
  about how its orders did, gets +0.354: more than the hit rate. Of the hit rate's +0.335, about
  two thirds (+0.219) is what the price level alone gives. For the shrunk edge it is three quarters
  (+0.194 of +0.264). **Most of the persistence reported in decision 0008 is price level.**
- **Not all of it.** Ranking by price-adjusted edge gives a gap of +0.181 [0.153, 0.207] in
  price-adjusted edge in part 2 (price part -0.010). With 1-cent price buckets it is +0.178.
- **Not the other suspects.** Winsorised, trimmed, equal-order and equal-market versions of the
  edge get +0.25 to +0.27, no real change. Ranked markouts get +0.31, still below the hit rate.
- 22% of part-1 orders have a markout of exactly zero; they count as "not a hit". No other way of
  counting ties was tried.

## Decision (written and committed before any autumn result)
- **Locked ranker: `gbm_d3_rank`.** Gradient boosting (depth 3, 200 trees, learning rate 0.03,
  at least 200 wallets per leaf) from within-period percentile ranks of part-1 wallet statistics to
  the rank of the part-2 edge. It had the highest gap on the dev pair over wallets it was not
  fitted on (+0.415, hit rate +0.335, shrunk edge +0.264). About 40 candidates were compared on
  this pair, so that number is optimistic.
- **Clean test, one run:** score autumn (1 September to 13 October), measure part 1. The locked
  ranker is fitted on part 1 to part 2 only.
- **Pass (decision 0016):** the range of its gain over the hit rate and over the shrunk edge is
  above zero.
- **Also declared now:** (a) the price-level-only ranking does about as well as the hit rate;
  (b) the price-adjusted edge and price-adjusted hit rate still separate wallets on price-adjusted
  edge (range above zero); (c) a follower entering 5 minutes later does not come out ahead in cents.

## Result of the clean test (26,821 wallets; 95% ranges; run once, after the lock above)

| Ranking from autumn | Gap on part 1 [range] | Price part | Excess |
|---|---|---|---|
| **Locked `gbm_d3_rank`** | **+0.401** [0.377, 0.425] | +0.310 | +0.091 |
| Price level only | +0.347 [0.320, 0.376] | +0.354 | -0.007 |
| Hit rate | +0.329 [0.299, 0.359] | +0.215 | +0.114 |
| Shrunk edge | +0.313 [0.286, 0.338] | +0.199 | +0.114 |
| Price-adjusted hit rate | +0.238 [0.212, 0.265] | +0.069 | +0.169 |
| Price-adjusted edge | +0.171 [0.145, 0.194] | -0.044 | +0.215 |

- **Passes the rule:** +0.072 [0.046, 0.100] over the hit rate, +0.088 [0.059, 0.116] over the
  shrunk edge. Of its top 100, 83% stayed positive (hit rate 72%, all wallets 37%).
- **But it is not better at finding skill.** After removing price level its gap is +0.091, against
  +0.114 for the hit rate (difference -0.023 [-0.051, 0.005]). It wins by leaning on price. Its top
  500 also did worse for a follower than the hit rate's (difference -1.1 cents [-1.9, -0.4]).
- Declared checks: (a) held, price level only is level with the hit rate (difference -0.018
  [-0.047, 0.013]); (b) held, price-adjusted rankings separate wallets on price-adjusted edge
  (+0.215 and +0.169); (c) held, no ranking's follower result has a range above zero.
- The hit rate's lead over the shrunk edge is small here (+0.329 against +0.313).

## What to use
- To ask "who did better than the price they paid would suggest?": the price-adjusted shrunk edge
  or hit rate. The learned ranker is not worth shipping: its advantage is price level.
- The website's ranking is not changed by this decision.

## Limits
- The baseline uses side price and direction only (the markouts file has no buy/sell flag). Other
  differences between markets (sport, time to resolution) stay in the "excess".
- "Edge" is a change in log-odds, not profit. From 95c, a 4-cent rise counts +1.65 and a 40-cent
  fall -2.74: ten times the cents, less than twice the log-odds. A positive edge can therefore go
  with a loss in cents.
- The clean pair uses data nobody had looked at, but it is not a forecast: the ranker was fitted on
  later weeks (part 1 to part 2).
- Wallets and some markets are present in both periods of a pair. The new-markets-only check of
  decision 0008 was not repeated here.
- Autumn is now used up (decision 0016).

## Follow-up: the website shows the price-adjusted edge and its luck check

The site still showed the unadjusted edge, its permutation test (417 wallets of 26,218 in part 1)
and "76% of those that passed stayed positive, against 36% of all". Main numbers:
[methods/traders.md](../methods/traders.md), code `wallets/adjusted.py`.

**Found**
- Made-up wallets with no skill but the same markets, sizes and prices pass the old test about 228
  times in part 1. Only 169 of the 417 still pass once the price is taken out.
- Measured after price, the lead of the old passers in part 2 halves: 65% positive against 45% of
  all (before: 76% against 36%). The result is weaker, not gone.
- The adjusted test alone passes MORE wallets (747; 2,633 against 3 in the 2024 window). This is
  not more skill: where prices often do not move, an order that went nowhere counts as better than
  the average order at its price, every time. In 2024, made-up wallets pass it 563 times.

**Decided**
- "Edge after price" is added beside the edge and is the default ranking when its file exists. The
  unadjusted numbers stay visible.
- The words "unlikely to be luck" for that ranking need a pass BOTH before and after the price.
- The same sign-flip test is kept for both, so the two can be compared, and its miscalibration is
  stated instead of tuned away after seeing results.

**Not done**
- A baseline that also holds the kind of market equal, or a test that does not assume symmetry
  (for example made-up wallets as the null itself). Either would change what "after" means and
  needs a fresh, unused period to test.
