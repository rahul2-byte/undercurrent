# 0009: Wash-trading detection: token flow, thresholds, null model and evaluation

## Context
The wash detector finds wash-like volume (fills that change nobody's position) and linked wallets, and reports a
wash-adjusted "real volume" per market. There are no labels, and the dataset has no funding transfers.
The method is in [methods/wash.md](../methods/wash.md); this file keeps the decisions and the reasons.
Wording everywhere: "wash-like", "self-matched", "linked". A pattern in fills says nothing about intent.

## Decisions

**1. Legs are matched per outcome token, not per YES exposure.** Each fill moves tokens from the maker to
the taker (taker BUY) or back (SELL). A round trip is "tokens of the same outcome go a to b, then b to a".
The first design netted in YES-equivalent exposure (receiving NO = short YES) and flagged a wallet that
bought YES at 0.9c and then NO at 99.9c from the same counterparty: exposure cancels, but every token and
every dollar moved one way (a complete set), so it is not a round trip. Cancellation (net / gross) is
therefore also measured per token. Direction for co-trading is on the YES scale, as in decision 0007.

**2. A pair must be mostly each other's volume.** Matching round trips alone flagged market makers and
other intermediaries: one wallet that round-trips with 50 counterparties produced 50 "pairs" with
cancellation 1. A flagged pair must be at least 50% of BOTH wallets' volume in the market, which a wash
pair is and an intermediary's customer pair is not. This was added after looking at flagged real examples
and before the injection evaluation; its price is recall when a wash pair also trades heavily with
others (measured in the evaluation as "outside volume share").

**3. T = 1 h is the flagged tier, 24 h is reported only.** A way back inside an hour at the same price is
hard to explain by ordinary trading; over 24 h, price drift and position changes make the same pattern
common. The 24 h tier is stored (`round_trip_24h_usd`) as a sensitivity number and is not in adjusted
volume. Price tolerance is 1 cent (one tick on most markets), with a 1e-9 slack: 0.51 - 0.50 is not
exactly 0.01 in floating point, and a test caught the missed matches.

**4. Detectors run in a fixed order and split each fill.** Self-matched, then round trips, then rings; each
only gets the quantity left by the previous ones (`allocate`), so wash USD never exceeds reported USD and
no fill is counted twice. Matched quantity is FIFO, partial fills leave the rest open, and an old leg that
fails the price test is skipped, not consumed.

**5. Rings by peeling, with scipy, not networkx.** Per (market, UTC day): edges are wallet pairs with at
least $20 between them; the 2-core is taken; each connected component is repeatedly stripped of members
whose in-group net token flow is not about zero (cancellation below 0.8) or whose in-group volume is under
70% of their own, until it is stable or smaller than 3 wallets. The brief allowed networkx/Louvain; peeling
needs only scipy (already a dependency), directly encodes the two conditions we want to state in an
interview, and avoids a new runtime dependency. Day buckets bound the graph and make large markets
tractable; a ring that straddles midnight is found only if each side qualifies alone (see recall).

**6. Self-matches are implemented and found nothing.** maker == taker occurs in 0 of the 147.7M fills (the
trade anomaly work saw the same in a sample). The detector and its test stay: the data source may change.

**7. Linked wallets: one statistic (markets with a coincidence), two nulls, BH, lift.** Orders are taker orders (market,
taker, block, YES direction). A coincidence is two same-direction orders of different wallets in the same or the adjacent block
(+-1 block window). Orders in a crowd (more than 6 same-direction orders within +-1 block) are skipped. The first version tested
the number of markets against an expectation of coincident order *pairs*: different units, and the lift and p-value were not
comparable (a review caught it). Now the observed statistic X is the number of markets with at least one coincidence and the
expectation is in the same unit: per market-day lam = P (n_u+ n_v+ + n_u- n_v-), P = S / C(N, 2) the permutation-null chance that two
orders are within +-1 block; per market 1 - exp(-sum of lam over its days); mu = their sum. The tail is Poisson(mu), justified because a
sum of independent Bernoulli variables has variance at most mu, so the Poisson tail is never too optimistic. Choosing the number of
coincident pairs instead would have rewarded pairs that coincide repeatedly in one busy market, the opposite of the "repeated across
markets" evidence we want. A pair needs X >= 3, Benjamini-Hochberg at 1% over all candidate pairs and lift X / mu >= 5.
The permutation null (block numbers permuted among a market-day's orders) breaks each wallet's own timing, so independent bursty
bots coincide more than mu predicts. A second null, a circular shift of each wallet's orders within the market-day (its rhythm
survives), measures the false-link rate: 14 and 21 significant pairs of about 1.07M candidates in two replicates, against 69,597 on real
data (the permutation null gives 0 and 0). Components larger than 50 wallets are split by dropping the weakest edges (a swarm of bots
reacting to the same signal chained into one 780-wallet "group" in a 20k-market trial).

**8. Clusters join flagged groups through shared wallets, except hubs.** A wallet in more than 10 flagged
groups does not merge anything (otherwise one intermediary merged 684 wallets into one cluster in the trial).

**9. Evaluation by injection, with decoys, plus a human review set.** Patterns with fresh wallet ids are
inserted into 400 real market streams (seed fixed); decoys are legitimate-looking (market-maker pair with
inventory, market-maker group with customer flow, an intermediary with many customers). A pattern counts
as found when at least 50% of its USD is flagged. Precision on real data is not claimed: 60 flagged
examples and 20 controls are exported with an empty label column.

**10. Run shape.** All markets, not only focus markets, in 3M-fill chunks with up to 3 workers (a market
lives in one chunk). A SQL join of every candidate pair with the market-days both wallets share exhausted 8 GB of spill (and ran
for hours) on bot-like wallets; the expectation mu is instead computed in two steps: a lower bound from only the markets where the pair
coincided (every market term is >= 0) screens out pairs that cannot reach lift 5, and the exact mu of the rest is a sparse-matrix
product. Screened pairs get p = 1 in the BH step (conservative). The link stage takes about 22 minutes with four null replicates. Only
flagged pairs, groups and per-market and per-wallet sums are written; there are no per-fill flags.

## Consequences
- Thresholds (0.8 cancellation, 0.5 / 0.7 shares, 1 h, 1 cent, 3 markets, lift 5, FDR 1%) were chosen a
  priori and checked against decoys, not tuned to real flagged volume; changing any means rerunning
  `detect-wash` (about 15 minutes) and rereading the evaluation.
- Recall numbers are for our own planted patterns; the market-maker pair decoy is not zero.
- No funding links: wallets controlled by one owner but never trading together are invisible.
