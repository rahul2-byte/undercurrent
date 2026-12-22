# Wash-like trading, linked wallets and real volume

> **The 2024 clock.** The tables below were measured before the source's wrong 2024 timestamps were
> repaired. [Decision 0020](../decisions/0020-real-block-times.md) compares the two: 5.65% became
> 5.66%, 69,597 links became 69,521. No conclusion changed.

Code: `src/undercurrent/wash/`. Command: `uv run undercurrent detect-wash` (about 6 minutes on all
147.6M fills of 688,132 markets: 3.6 min for the detectors with 3 workers, 2.4 min for the link test and its four null
replicates with 6, down from about 22; under the shared lock). Outputs in `data/derived/`: `market_wash`, `wash_pairs`, `wash_clusters`, `wash_edges`,
`wallet_links`, `wallet_wash` (parquet) and `eval/wash_eval.json` (every number below). Choices and evidence:
[decision 0009](../decisions/0009-wash-detection-design.md). Wording: "wash-like", "self-matched", "linked": these
describe patterns in fills, never intent.

## What and why
Wash trading is trading with yourself (or a partner) so that volume appears without anyone's risk changing.
Prediction markets attract it because volume is visible and rewarded: liquidity and volume incentives, leaderboards,
and the chance of a future airdrop for "active" wallets. Reported volume then overstates real activity, and any
model that trusts volume (including our own price-move and anomaly layers) inherits the bias. The goal is a
conservative, explainable estimate of how much volume is wash-like, per market, and a view of who is involved.

## Token-flow semantics
One row per fill: the taker either receives the outcome token (`taker_direction` BUY; the maker gives it) or gives
it (SELL). So giver/receiver are (maker, taker) for BUY and (taker, maker) for SELL, for token1 (YES) or token2 (NO).
A round trip needs the SAME token to go a to b and back; buying YES and NO from one wallet is a complete set, not
a round trip. For direction on the YES scale (co-trading) a taker gains YES when (BUY, token1) or (SELL, token2).
All four combinations are unit-tested.

## Detectors (each fill is counted once: self, then round trip, then ring)
1. **Self-matched**: maker == taker. Implemented and tested; the data has **0** such fills.
2. **Pair round trips**: per market and wallet pair, FIFO matching of opposite legs of the same token within T =
   1 h and 1 cent in YES price (partial quantities allowed; a leg that fails the price test is skipped). Flagged
   only when the pair's fills net to about zero per token (cancellation = 1 - sum|net| / gross >= 0.8), the pair is
   at least 50% of BOTH wallets' volume in the market (an intermediary facing many customers is not a pair), and
   the matched USD is at least $20. Wash-like volume = matched USD only. A 24 h window is reported as a sensitivity.
3. **Rings**: per (market, day) graph with edges of at least $20 between wallets; 2-core; connected components
   (scipy) peeled of members whose in-group net token flow is not about zero (cancellation < 0.8) or whose
   in-group volume is below 70% of their own; at least 3 wallets, $50. Score = cancellation x in-group share.
Flagged groups that share wallets across markets are joined into **clusters** (a wallet in more than 10 groups is a hub
and does not merge anything).

## Linked wallets (co-trading) and its null models
Two wallets are linked when they place same-direction taker orders in the same or the adjacent block (a +-1 block window) in at
least 3 distinct markets more often than chance. The evidence is a count of **markets**: X = markets with at least one coincidence.
Its expectation uses the same unit: for each market-day, lam = P x (n_u+ n_v+ + n_u- n_v-), where P = S / C(N, 2) is the chance
that two given orders of that day land within +-1 block when block numbers are permuted among the day's orders (S = order pairs
already that close); a market's chance of at least one coincidence is 1 - exp(-sum of lam over its days), and the expected X (mu) is
the sum over markets. A pair passes when the Poisson tail P(Poisson(mu) >= X) clears Benjamini-Hochberg at 1% and lift = X / mu is at
least 5. (X is a sum of independent Bernoulli variables, whose variance is at most mu, so the Poisson tail is conservative.) Crowds
(more than 6 same-direction orders within +-1 block) are skipped; components larger than 50 wallets are split by dropping their weakest
edges. Because the permutation destroys each wallet's own timing, two independent bots that both trade in bursts coincide more than mu
predicts; a second null, a **circular shift** of each wallet's orders within the market-day (its rhythm survives, only the alignment
between wallets is broken), is therefore used to measure the false-link rate. Funding links (USDC transfers) are not in the dataset:
next step, Polygon RPC.

## Evaluation (no labels exist)
**Injection** (seed fixed; 4,800 patterns with fresh wallets in 400 real markets, 200 focus and 200 non-focus; found = at least
50% of the pattern's USD flagged). Background flagged share of these markets before injection: 0.22%.

| Pattern | n | Found (95% CI) |
|---|---|---|
| Self-matched fills | 400 | 100% (99-100) |
| Pair round trips, all variants | 1,200 | 69% (66-71) |
| ... without outside volume or with <= 50% outside volume | | 91% / 91% / 86% (0 / 25 / 50% outside) |
| ... pair is 75% outside volume (pair share 25%) | | 0% (by design: fails the 50% share rule) |
| ... by round trips 1 / 2 / 3 / 5 / 8 | | 59 / 66 / 69 / 72 / 76% |
| ... by price noise sd 0 / .003 / .006 / .012 | | 71 / 75 / 71 / 58% (one-cent tolerance) |
| ... slow (2-12 h between legs): 1 h tier / 24 h tier | 400 | 22% / 69% |
| Rings of 3 / 4 / 5 / 6 wallets | 400 each | 96.5 / 97 / 94.5 / 94.5% |
| **Decoys flagged**: two market makers with net inventory | 400 | **8.7%** (6-12) |
| market-maker group with customer flow | 400 | 1.8% (0.9-3.6) |
| market maker facing many customers | 400 | 0% (0-1) |

Ring misses (4-5%) are not diagnosed; rings that straddle a UTC midnight are one likely cause. The 8.7% decoy rate is the honest weak spot: two
market makers that happen to trade nearly flat with each other look like wash trading to any flow-based rule.
**Null calibration** (the full link test on null copies of all fills; false links are pairs that pass on data with no real alignment):

| Null | Candidate pairs (>= 3 coincident markets) | Significant | False-link rate |
|---|---|---|---|
| Real data | 658,120 | 69,597 | |
| Permutation within market-day (2 replicates) | 858,645 / 857,926 | 0 / 0 | 0 |
| Circular shift per wallet and market-day (2 replicates) | 1,072,715 / 1,072,056 | 14 / 21 | 1.6e-5 per candidate; 0.025% of the real count |

The shift null creates more candidates (bursty wallets keep coinciding by chance) and is the stricter check: 14-21 false links against
69,597 found is far below the 1% FDR the rule targets, but not zero. Planted coordinated pairs are linked, at the scale of a 400-market
sample (an upper bound, as the multiple-testing cut is milder there), in 60% of cases for 3 markets all coinciding, 92% for 5, 100% for 8
or 12; with only half of the markets coinciding, 8% / 23% / 75% / 93% for 3 / 5 / 8 / 12 markets (full grid in the JSON; zero false links
on both nulls at that scale).
**Human review set**: `docs/labeling/wash_review_sample.csv` (written by `detect-wash`, git-ignored because it lists real wallets) has 60 flagged examples (20 round trips across three strengths,
20 rings, 20 linked pairs) and 20 unflagged controls (10 near misses, 10 random pairs), with the market question, wallets,
evidence, first fills as A->B token transfers, the reason, and an empty `label` column. **Precision on real data is pending
those labels.**

## Real-data results
| | Markets | Reported USD | Wash-like USD | Share |
|---|---|---|---|---|
| All | 688,132 | $7.31B | $413.4M | **5.65%** |
| Focus markets | 504,220 | $6.69B | $413.4M | 6.18% |
| Non-focus (short-horizon) | 183,912 | $0.62B | $9.8K | 0.0016% |

By detector: self-matched $0; pair round trips $397.3M (of which $391.9M in pairs with 3+ matched round trips; $399.2M
with a 24 h window); rings $16.1M. By window: election 2024 17.4%, recent 2026 0.08%. 3,816 flagged pairs, 749 rings, 2,329
clusters (1,906 of two wallets), 1,851 markets with any wash-like volume and 656 (volume >= $1,000) with 10% or more; 69,597
significant co-trading pairs in 8,214 linked groups (largest 50 wallets; 10 oversized components were split); 34,183 flagged wallets.
The volume is concentrated: top markets are "Will Inter Milan win the UEFA Champions League?" ($71.9M, 98.9% flagged), the LA
Clippers 2025 Finals ($39.8M, 97.7%), Paris Saint-Germain ($26.1M, 98.6%). The largest pair (two wallets, 1,095 matched round trips,
median 26 s apart, cancellation 0.999, $14.6M in a single NFL MVP market) accounts for $31.2M over 9 markets and forms the largest
cluster; another 552-wallet cluster of 9 rings spans 6 markets ($20.5M). The short-horizon crypto markets that dominate trade counts
are almost clean. Typical reading: a few accounts passing the same tokens back and forth seconds apart in long-dated markets.

## Limitations
- No funding links: wallets of one owner that never trade together are invisible; "linked" is correlation, not ownership.
- Legitimate market makers can look like round trips; the cancellation, mutual-share and price rules lower but do not remove it
  (decoy rate above). Thresholds were fixed a priori (decision 0009), not tuned on flagged real volume.
- Recall is for our own patterns; day-bucketed rings miss midnight-straddling ones; 1-cent tolerance misses noisier trips.
- Self-matched fills do not occur in this data; coordinated activity is only seen as round trips, rings and links.
- Precision on real data is pending the human labels; the 5.65% is "wash-like by this rule", not a measured wash rate.

## Architecture notes
- Modules: `core.py` pure functions (tested on toy fills), `links.py` pure functions, `run.py` job, `evaluate.py`, `review.py`; API in
  `api/wash.py`; web in `pages/Wash.tsx`, `pages/WashCluster.tsx`, `components/NetworkGraph.tsx` (d3-force, SVG, at most 200 nodes),
  `components/WashBits.tsx`, `components/WashTypes.ts`, and a section on `pages/Market.tsx`.
- Run shape: markets (688,132 of them, all, not only focus) are cut into 51 chunks of about 3M fills (a market lives in one chunk),
  processed by 3 spawn workers (DuckDB 1 GB each, spill cap 4 GB); each worker also writes co-trading inputs (real, two block-permuted and two circularly shifted
  copies) as parquet. The parent aggregates in DuckDB with a 2.5 GB limit, so peak RSS stays near 5 GB (3 workers at about 1.2-1.4 GB plus
  the parent). The link expectation mu is computed with sparse matrices after a lower-bound screen (sum over only the markets where the pair coincided) (a SQL join of all candidates with shared market-days
  ran for hours). `--limit-markets N` writes to `derived/wash_dev/`, never over real outputs. No per-fill flags are written.
- Contract: `wallet_wash.parquet` = wallet, wash_usd, wash_share (wash-like USD / the wallet's total USD, both roles), cluster_id, linked_group_id
  (nullable); the wallet profile endpoint returns it (checked on a flagged wallet).
- Endpoint timings on real data: `/api/wash/markets` 0.12 s, `/api/wash/clusters` 0.04 s, cluster detail 0.05 s, `/api/markets/{id}/wash` 0.04 s,
  `/api/eval/wash` 2 ms.
