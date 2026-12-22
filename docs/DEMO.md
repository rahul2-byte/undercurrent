# Three-minute demo script

Goal: show that the project finds patterns in a data set with no labels, and that it is honest about what each result is worth. Start the API and site first (see the README quick start). Screenshots of every page below are in `docs/img/`. All examples are from the real data at the time of writing; IDs are stable because they are hashes of the data.

Wording rule for the whole demo: say "unusual", "wash-like", "linked", "edge distinguishable from luck". Never say a wallet is "insider", "cheating" or "manipulating".

## The route

### Start: the live board (`/`), 45 seconds
Before the demo, in a second terminal: `uv run undercurrent live --quick --history-hours 24` (start it the evening before; it reads a day of trades first), or, without a network, `uv run undercurrent replay --from 2026-12-08 --to 2026-12-09 --speed 60`.
Say: "This watches every Polymarket trade as it reaches the blockchain. Each dot is a market that traded in the last hour, and height is the chance of a sudden move within six hours. At 80% it surfaces and gets a prediction." Click a boat, then a finished thread: "Every prediction is a thread. Here is what it said and why, here is what happened. It counts its failures and the moves it missed, and for every prediction it draws a random market and judges that the same way. That is the grey bar." Then switch to **Research**: "And this is why I trust it."

### 0:00 Overview (`/research`), 20 seconds
Say: "Undercurrent is a lab over 147.7 million Polymarket trades in two windows, October to November 2024 and October to December 2026, from a public archive. Figure 1 is one real market as the detectors see it. Below it are five questions, each with its answer, one chart and the catch, all read from the evaluation files. Several answers say a method did not beat its baseline, and I left them in on purpose."

Point at: "Unusual orders do not predict price moves" and its catch, "worse than guessing (ROC-AUC 0.41)".

### 0:20 Market (`/markets/253591`), 20 seconds
Market: "Will Donald Trump win the 2024 US Presidential Election?" (about $727.5M of volume, the largest in the data).
Say: "This is the warehouse view: 2.5 million trades, 162,322 wallets, price and volume. Arrows are detected moves and dots are orders the anomaly model called unusual. The wash-like section at the bottom says none was found: $727.5M reported and nothing flagged. I will show the opposite in a minute." Don't dwell; this proves the data layer works.

### 0:40 Move (`/moves/3e242c7f9dc12159`), 35 seconds
Move: "US x Iran Effective Ceasefire by November 22?", 2 December 2026. Price fell from 96.7 cents to 7.3 cents (-89.4 points, z-score 23.8) over 52 minutes on $43.0K and 514 trades from 116 wallets, and 100% of the move was still there six hours later, so it is labelled "lasting" (`information` in the API).
Say: "The detector dates the start to an exact trade (block 98,358,445, log index 307), found by a price-band test. Now the honest part: the 'Orders just before the move' table lists 8 orders in the same direction in the six hours before, and the best pre-move score is 3.7% against a 1.6% base rate, with reasons 'no single standout'. The model sees nothing special before this move. That is consistent with the evaluation: the classifier detects busy markets, not informed orders."

### 1:15 Traders (`/wallets`) and one wallet, 40 seconds
Wallet: `0x997c…51f3` (type `0x997c` in the address box on the Traders page; addresses are shortened in these docs on purpose).
Say: "In the first period this address has 889 orders in 299 markets and an edge of +1.24 log-odds that is distinguishable from luck at 10% false discovery (q = 0.005). Skill is scored by markouts, what the price did after each order. In the second period the same address's edge is +0.17 with q = 0.99: not distinguishable from luck. Its maker share is 73%, so it is probably a market maker. The page says exactly this: 'most such wallets do not keep it'. Across all 23,532 wallets active in both periods, the top decile by first-period edge still beats the rest by +0.26 log-odds, and 76% of the significant ones stay positive, so skill persists on average even though this one address did not."

### 1:55 Wash cluster (`/wash/clusters/c-86dd69151b`), 25 seconds
Say: "37 wallets across 32 markets passing the same tokens around, $22.4M of wash-like volume. Wash-like means the pattern of fills; it says nothing about anyone's intent." Optionally contrast with the top market, Inter Milan Champions League (`/markets/507300`): $71.9M reported, $0.8M after removing wash-like volume (98.9% flagged). And the largest pair, in cluster `c-7ef7a1ab26`, is two addresses passing tokens back and forth 1,095 times, a median 26 seconds apart, $14.6M matched in one NFL MVP market and $31.2M across 8 markets.

### 2:20 Results (`/evaluation`), 40 seconds
Say: "One section per model, each with a claim, a verdict, charts and the catch; the full tables and limits open below. Three things to take away." Then, scrolling:
1. Moves: "same recall as a 10-point rule, 0.014 against 1.13 false alarms per market-day".
2. Trade anomaly: the PR-AUC chart: "Model B is 2.5 times the base rate, and the market-state-only ablation matches it. That ablation is why the next piece measures markouts instead."
3. Wash: the decoy chart: "8.7% of market-maker look-alikes are flagged, and precision on real data is unmeasured; the human review labels are pending."

Close: "The method that carries over is how to evaluate detectors with no labels: injection, nulls, time splits, ablations, and baselines on every claim."

### Extra: all alerts (`/live`), 30 seconds
Say: "The board shows predictions. This is everything the detectors raise: moves, unusual orders, wash-like volume. Alerts are provisional: a move stays 'pending' for six hours, and the page says when it was restarted or withdrawn." Open one move alert and show 'Known when raised' next to 'Now'.

## Likely questions, short answers

**Is the prediction just "busy markets move"?** No. The simplest version of that rule, most money in the last hour, is right 43% of the time where the model is right 83%, on the same later weeks and speaking about as often. The model does know that sports markets jump during play, and the Results page says so.

**How often is it right in practice?** In a five-day replay of all markets, 70% of 327 predictions came true, against 3.4% for markets drawn at random at the same moments. The model said 83%, so it is too confident in the live loop. It also announces only one move in five; it stays quiet unless it is sure.

**Could you have changed a prediction afterwards?** Each post stores a fingerprint of itself and the post before it, and the page recomputes the chain every minute. An edited post would show. Rewriting the whole log from the start would not, unless the newest fingerprint is published somewhere else; that is the next step if this is hosted.

**What was the hardest bug?** The data. Five gaps in the 2024 trades turned out to be the public dataset's clock: it assumed 2 seconds per block, fell up to 11.6 hours behind and jumped back. I read the real block times from the chain, corrected 14.6 million trades and computed the results again.

**How do you know the move detector works with no labels?** I inject jumps of known size into real series and measure recall, and I run the detector on a no-jump copy of each series to measure false alarms. Recall is 61.1%, no better than a fixed 10-point rule at 59.0%; the gain is fewer false alarms (0.014 against 1.13 per market-day) and exact start dating (93.9% of instant steps on the exact trade).

**Isn't a model that matches an ablation a failure?** It is a finding. Order and wallet features add only a little beyond what the market's recent activity says: PR-AUC 0.0398 against 0.0385. I would rather report that than a 2.5x lift on a task that measures the wrong thing.

**Why markouts?** A buyer and a seller at the same moment get opposite markouts, so "this market is about to move" cancels and what is left is directional skill. I then test it out of sample: rank on part 1, measure on part 2 after a one-day gap.

**Why is hit rate as good as your edge score?** Mean markouts are heavy-tailed, so a robust statistic does well. Shrinkage gives the better estimate, hit rate the same or better top-decile gap (+0.335 against +0.263). I fixed the baselines before looking at the second period and report it as is.

**Does a significant wallet mean insider trading?** No. It means the wallet's markout edge in that period is unlikely to be luck after correcting for testing many wallets. It does not say why, and it does not guarantee the edge persists: the demo wallet above passed in the first period (q = 0.005), but its second-period edge was not distinguishable from luck (q = 0.99). Market makers, funds and fast traders also show such edges; that wallet has a 73% maker share.

**How reliable is the 5.66% wash share?** It is "wash-like by this rule", not a measured wash rate. On injected patterns the rule finds 95.7% of rings and 68.5% of pair round trips, but flags 8.7% of market-maker look-alikes, and there are no real-data labels yet. The gap between 17.4% (2024) and 0.08% (2026) mixes market mix and time, so I do not read it as a trend.

**Why not use Polymarket's own API?** It is not reachable from the author's location, so the build uses a public archive and, for new trades, public Polygon nodes.

**What would you do next?** Label the 80-row wash review set to get precision, add funding links from Polygon RPC, a direction-aware order-level target, more time windows for a real out-of-time test, and evaluate the move explainer (in progress).

**How was it built?** With AI coding agents, with every design and evaluation choice written down in `docs/decisions/`, and a review by a different model before each merge.
