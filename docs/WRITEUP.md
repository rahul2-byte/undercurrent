# Finding unusual trades without ground truth

Undercurrent looks for unusual price moves, orders, traders and wash-like volume in Polymarket trade data, and shows them on a small local website. Several results are negative, and those may be the most useful part.

## The problem
Trades are public, but nobody publishes labels: no list of informed orders or wash trades. "Unusual" is not "informed" or "wrong". So each method needed its own proxy evidence: planted patterns, data with the effect removed, later time periods, simple baselines, and ablations. Intervals resample markets, because trades in one market share news. None of this shows intent.

## The data
A public Hugging Face archive, `SII-WANGZJ/Polymarket_data`: two windows (the 2024 US election and late 2026), 147.7M trades, 800,097 markets, 740,794 wallets, $7.31B of volume. Polymarket's own sites are not reachable from where this was built, so live trades come from the public Polygon chain.

The data had a bug: its 2024 clock ran up to hours behind. We read real block times from the chain, corrected the trades and computed the results again. No conclusion changed ([decision 0020](decisions/0020-real-block-times.md)).

## Price moves
A move is a large change in logit price against the market's own robust volatility, dated to an exact trade. On planted jumps it finds 61.1% against 59.0% for a 10-point rule: no better at finding. Its value is that it is quiet (0.23 false alarms per market-day on data with no jumps, 0.014 of them of the lasting kind, against 1.13) and dates instant steps to the exact trade 93.9% of the time. [More](methods/moves.md)

## Unusual orders, and the main lesson
A model that scores how much an order looks like flow before a move reaches PR-AUC 0.0398 against a base rate of 0.0162. That looks like success. A model that sees only the market's activity, nothing about the order or wallet, reaches 0.0385. The model predicts that a market is about to move, not that an order is informative. The most unusual orders are less likely than average to precede a move (ROC-AUC 0.41).

A rebuilt model was then tested once on six weeks nobody had opened: 0.066 against 0.038. Removing the order and wallet inputs loses nothing. The data does answer an easier question well: will any move start within 6 hours? PR-AUC 0.919 against 0.28 for guessing, though about half of those moves are markets ending, and it never says which way. [More](methods/trade-anomaly.md)

## Traders
A markout is what the price did after an order, in the order's direction, so market-wide news cancels and direction skill is left. Ranked on one period and measured on the next, the top tenth leads the rest by +0.263 log-odds.

Then the catch. Much of that is the price level wallets buy at: a habit, not skill. With price taken out, 65% of the earlier passers stay ahead against 45% of all wallets, where the first version said 76% against 36%. The plain hit rate also ranks better than our score, and copying top wallets did not pay. [More](methods/traders.md)

## Wash-like volume
Round trips and closed rings, tested on planted patterns: 95.7% of rings and 68.5% of pair round trips found, but 8.7% of market-maker look-alikes flagged. 5.66% of volume is wash-like by this rule (17.5% in 2024, 0.08% in 2026). Precision on real data is unmeasured. [More](methods/wash.md)

## Explaining moves
Rules match each move to GDELT headlines and unusual orders. Most stay unclear (87%). A matching headline appears in 19.5% of moves and in 13.1% at the same hours a week earlier, so a "news" label is only a lead. [More](methods/explainer.md)

## Saying it before it happens
Work on an archive can be accused of hindsight, so the last piece makes predictions as trades arrive. At 80% chance it opens a thread that ends with a result, and each post is fingerprinted so an edit would show. In a five-day replay 70% of 327 predictions came true, against 3.4% for random markets at the same moments.

The limits: the model promised 83%, so it is too sure of itself; it announced only 21% of moves; most hits were markets being decided; it never says which way. [More](methods/live.md)

## What carries over
- Run an ablation. It turned a 2.5 times lift into an honest finding.
- Compare with the dumbest rule, and report when it wins.
- Keep one test window unopened, and write the rules down first.
- Count the failures next to the hits.

Next would be labels for some real wash-like cases, funding links between wallets, and newer data for another clean test.
