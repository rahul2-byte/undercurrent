# Finding unusual trades without ground truth: notes on building Undercurrent

Undercurrent is a local project that looks for unusual price moves, orders, traders and wash-like volume in Polymarket trade data, and shows the results in a small website. This is a write-up of how it was built and, mostly, of how each piece was evaluated. Several of the results are negative, and I think those are the more useful part.

All numbers come from the evaluation files in `data/derived/eval/` and are shown live on the site's Results page. Intervals are 95%.

## The problem, and why there is no ground truth

Prediction-market trades are public. The interesting questions are not: did someone trade ahead of a price move, is this wallet unusually good, is this volume real. Nobody publishes labels for any of them. There is no list of informed orders, no list of wash trades, and "unusual" is not "informed" or "wrong". An unusual order is often a market maker, a fund, or someone hedging.

So a detector here cannot be scored by accuracy against labels. Every piece needed a different kind of proxy evidence, and the project's design follows from that:

- **Inject known patterns** into real data and measure how many the detector finds, and how often it fires on look-alikes that should not count.
- **Build null models** that keep the data's structure but remove the effect, and measure how often the detector fires on them anyway.
- **Split by time**, train on the past, test on a later period, with a gap so the label horizon cannot leak.
- **Compare with a simple baseline** every time, and with an ablation that removes the thing the method claims to rely on.
- **Resample markets, not rows**, for confidence intervals, because trades in one market share news and are not independent.

None of this proves anything about intent. The site and the docs say "unusual", "wash-like" and "linked", never more.

## The data

The dataset is the public Hugging Face archive `SII-WANGZJ/Polymarket_data` (MIT licence, release `v2026-12-14`). It has every trade, 51 GB for the trade file alone. I use two windows: 1 October to 1 December 2024, the US election, and 15 October to 12 December 2026, the newest data. The slice is about 5 GB: 147.7M trades, 800,097 markets, 740,794 wallets and $7.31B of volume.

I did not use Polymarket's own API. It is not reachable from the author's location, so the research uses a public archive, and the live part (piece 5) reads the same trades straight from the public Polygon chain.

The download reads the Parquet footer, fetches only the row groups that overlap the windows with range requests, and writes each as its own file, so a failed download resumes. Short-horizon crypto "Up or Down" markets dominate trade counts; they are hidden from the market lists and left out of the move detector's universe by default, but the wash analysis covers all markets.

## Piece 1: price moves

**Method.** Per market, a one-minute YES-price series. For horizons of 5, 30 and 120 minutes, take the change in logit price and divide it by a robust volatility (1.4826 times the median absolute deviation over the previous three days). A point fires at |z| of at least 6 and at least 5 points of price change with some volume behind it. Overlapping firings merge into one move, and the start is then located on the exact trade: the first trade after the last one inside a price band around the pre-move level. Each move gets a kind: `resolution`, `reverted` (less than 30% of it left six hours later) or `information` (the rest).

The logit makes a move comparable at 50% and at 97%, and the median-based scale means a market's own past jumps do not hide the next one. The result is 24,305 moves in 12,591 markets.

**Evaluation.** I injected 7,853 jumps of known size into real series where the detector had found nothing, and compared with a baseline that fires on a 10-point change within 30 minutes. Overall recall is 61.1% against 59.0% for the baseline, so the detector is not better at finding jumps. It is better on small ones (29.4% against 15.3% for jumps of 0.2 to 0.4 logit) and at dating: for instant steps it finds the exact start trade 93.9% of the time, where the baseline never does.

The larger difference is false alarms. On a no-jump copy of the series, the detector fires 0.014 information moves per market-day, against 1.13 for the baseline. Almost all of its alarms on that null are noise spikes that revert within hours and are labelled `reverted`.

A second check uses closed markets with a known winner: 65.6% (64.2 to 67.0) of information moves point toward the eventual winner. Prices drift toward the winner anyway, so I compared with random windows of the same length in the same market. The excess is +13.6 points (11.4 to 15.8), and +7.5 (4.6 to 10.2) when restricted to moves that end more than a day before the market's last trade. The excess shrinks away from resolution, so part of the headline is late-market behaviour.

**What surprised me.** That an obvious fixed rule is nearly as good at recall. The detector's value is that it is quiet, not that it sees more.

## Piece 2: the trade anomaly model, and the lesson in it

**Method.** The unit is a taker order: fills of one taker in one block of one market with the same direction on the YES scale, which turns 53.96M fills into 32.3M orders. Features use only earlier data, enforced by tests that change later trades and require earlier features to stay identical. Two scores: Model A, an Isolation Forest, for how unusual an order is; and Model B, gradient-boosted trees, for how much an order looks like flow before a move. Model B's label is weak and comes from my own detector: an `information` move in the same direction starts within six hours.

**Evaluation.** Train on everything before 8 November 2026 plus the 2024 window; validate 9 to 25 November; test from 26 November, with six-hour gaps between sets, the same length as the label horizon. On the test set (70,616 positives among 4.37M labelled orders, base rate 1.62%):

| | PR-AUC | ROC-AUC |
|---|---|---|
| Base rate | 0.0162 | 0.50 |
| Big-trade rule | 0.0162 | 0.52 |
| Model A | 0.0126 | 0.41 |
| Model B | 0.0398 (0.0347 to 0.0475) | 0.74 |
| Market-state-only ablation | 0.0385 (0.0332 to 0.0462) | 0.74 |

Model B is 2.5 times better than the base rate and calibrates well (expected calibration error 0.0015). That looks like a result. The ablation says it is not the result I wanted.

**The lesson.** I added the ablation, a model with seven market-activity features and nothing about the order or the wallet, because the label is mostly a property of the market. It does as well as Model B. Permutation importance agrees: order count in the last hour, 24-hour volume, odds level and volatility lead; wallet features are near zero. The model predicts that *this market is about to move*, not that *this order is informative*. Model A is worse: ROC-AUC of 0.41 means the most unusual orders, huge one-offs in quiet markets, are less likely than average to precede a move. Unusual is a useful description and a poor predictor.

Without the ablation I would have reported a 2.5x lift on a pre-move classifier. This was the most useful single decision in the project.

**A second attempt, and a clean test.** By December I had looked at the test weeks many times, so every improvement on them was suspect. I downloaded six older weeks nobody had opened, wrote the rules down, committed the recipe, and ran it once ([decision 0016](decisions/0016-an-untouched-test.md)). The rebuilt model sees 65 inputs instead of 20, mostly about the market's last day and about related markets. PR-AUC went from 0.038 to 0.066, and from 0.029 to 0.064 when trained only on earlier weeks. The lesson above got stronger: remove the order and the wallet, and the new model loses nothing.

**Asking what the data can answer.** The label asks three things at once: that a move comes, that it lasts, and which way it goes. The same inputs asked only the first, *does any move start here within six hours?*, give 84% precision at 82% recall on the clean weeks. That number needs its footnote: about half of the moves are a market ending. For the rest PR-AUC is 0.54 against 0.13 for guessing, still useful, no longer spectacular. It says when, never which way.

## Piece 3: trader scores, and the fix

The fix for the trade anomaly model's problem was to change what is measured. A **markout** is what the price did after an order, in the order's own direction: a buyer and a seller at the same moment get opposite markouts, so the market-wide "something is about to happen" effect cancels. What is left is direction skill. The unit then becomes the wallet: one lucky order proves nothing, but a wallet whose orders keep being followed by favourable moves in many markets is evidence.

**Method.** Markouts at 1, 6 and 24 hours per taker order. Per wallet, a USD-weighted mean with a cluster-robust standard error (markets are the clusters), an empirical-Bayes shrunk edge, a sign-flip permutation test across markets, and Benjamini-Hochberg at 10% false discovery. Of 26,218 tested wallets in the first period, 414 pass. In the 2024 window 3 of 24,841 do: the uncorrected count is 397 where chance alone would give 1,242, so that window mostly has noise.

**Evaluation.** The central test is persistence. Rank wallets using only the first period (to 19 November), skip a day, and measure the 6-hour markout in the second period (from 20 November), for 23,532 wallets active in both. The average wallet loses 0.19 log-odds, because takers pay to trade.

| Ranking from period 1 | Top minus rest, period 2 |
|---|---|
| Shrunk edge | +0.263 (0.234 to 0.294) |
| Hit rate | +0.335 (0.299 to 0.374) |
| Cluster-robust t | +0.291 |
| Raw mean markout | +0.189 |
| Total volume | +0.037 |
| Hold-to-resolution ROI | +0.022 |
| Random | -0.001 |

Skill in the markout persists. Of the 334 significant wallets active in both periods, 76% are still positive, against 36% of all evaluated wallets, and the result holds when restricted to markets that opened after the first period ended.

**What surprised me.** The hit rate ranks at least as well as the more careful edge score on the top-decile gap, and better on the top 100. The shrunk edge is the better estimate of skill but not a better ranking. I fixed all thresholds and baselines before looking at period 2, so I report that and do not tune it away. Also, the highest-edge wallets trade very small sums (some under $1,000 in total), mostly sniping near-decided markets: an edge in log-odds is not an edge in dollars.

A first version of the shrinkage collapsed to no shrinkage at all because a few wallets had a near-zero standard error; the estimator and the fix are in [decision 0008](decisions/0008-trader-scores.md).

**What I got wrong.** Later I ranked wallets by nothing except the prices they buy at. That ranking did as well as the skill score (+0.35 against +0.31 on the untouched weeks). A wallet that always buys favourites gains in log-odds in every period, because favourites drift up on that scale. It is a habit, not skill. With the price level removed the top tenth still leads, by roughly a third of the original gap. The luck check had the same flaw: wallets I made up, with real prices and no skill, pass it about 228 times where the real ones pass 414 times. Of the passers, 65% stay ahead of their prices later, against 45% of all wallets; the first version of this page said 76% against 36%. And copying the top wallets five minutes later loses money in cents ([decision 0018](decisions/0018-trader-ranking.md)).

## Piece 4: wash-like volume

**Method.** Three detectors, each fill counted once: self-matched fills (maker equals taker; none exist in this data), pair round trips (the same token passing between two wallets and back within an hour and one cent, netting to about zero, and the pair at least half of both wallets' volume in that market), and rings (groups of three or more wallets trading mostly among themselves and ending with no net tokens). Linked wallets are pairs that place same-direction orders in the same or adjacent block in at least three markets more often than a block-permutation null expects.

**Evaluation.** I planted 4,800 patterns in 400 real markets, plus look-alikes that should not be flagged. Found: all self-matched fills, 95.7% of rings, 68.5% of pair round trips (91%, 91% and 86% when 0, 25 and 50% of the pair's market volume is outside the pair, and 0% at 75% outside, by design). The honest weak spot: 8.7% (6 to 12) of decoys made of two market makers with net inventory are flagged, since any flow-based rule confuses two market makers who trade nearly flat against each other. For the link test, the permutation null produced no false links and a stricter circular-shift null produced 14 and 21, against 69,597 found.

On real data, 5.66% of the $7.31B of reported volume is wash-like by this rule: 17.5% in the 2024 window and 0.08% in late 2026, concentrated in a few long-dated markets.

**What I cannot say.** Precision on real data is unmeasured. An 80-row review set is exported for human labelling, and the labels are empty. The 5.66% is "wash-like by this rule", not a measured wash rate. The two windows also differ in market mix, so the gap between them is not a trend.

## Piece 5: saying it before it happens

Research on an archive can always be accused of hindsight. So the last piece makes predictions in public: a process reads new blocks from the chain, scores every order, and when the chance of a sudden move within six hours reaches 80% it opens a thread. The thread cannot be edited, and it ends with a result ([decision 0021](decisions/0021-live-predictions.md)).

**The model.** Boosted trees on 21 inputs the live engine really has. On weeks after its training its first warning in a market is right 83% of the time. A warning for the markets with the most money in the last hour, given as often, is right 43% of the time.

**The test that counts** is the whole loop, replayed over all trades from 8 to 12 December: engine, posting rules and the detector that judges. 229 of 327 predictions came true, 70% (64 to 76, by event). A random active market drawn at each of those moments moved 3.4% of the time. Half of the hits came at least 49 minutes ahead.

**What that does not say.** The model promised 83% and kept 70%, so it is too sure of itself in the loop. It announced 21% of the moves and missed 981. Of the 229 hits, 137 were a market being decided and 71 came back later. It never says which way the price will go, because the research found almost nothing there. And I had seen 8 December while setting the rules; without it the share is 67%.

**A bug that flattered nobody.** The replay's clock first ran on after the data had ended, and closed the last predictions as failures without a trade to judge them by. Fixing it moved the result from 67% to 70%. A test now covers it.

## The engineering

**Bounded memory and disk.** The first full warehouse build filled the laptop's disk with temporary sort space. Since then each batch job checks free disk before it starts (25 GB for the warehouse build, 10 GB for the move and trade jobs), sets a DuckDB memory limit and a spill cap so a runaway job fails with an error, and keeps workers to at most three or four processes. Peak memory is about 5.5 GB for the heaviest jobs. Every output is written to a temporary name and renamed, so a failure never leaves half a file.

**A derived-data layer.** The warehouse holds facts and is rebuilt from scratch; model outputs are parquet files in `data/derived/`, one command each. Rebuilding the warehouse never wipes a model, and a model can be rerun alone. The API reads derived files inside its queries, so a missing file gives an empty result instead of an error and a new file appears without a restart ([decision 0005](decisions/0005-derived-outputs.md)).

**Time splits and embargoes.** Trade models use a six-hour gap, the label horizon, between train, validation and test. Trader persistence skips a day, the longest markout horizon, and counts a resolution outcome only if the market's last trade was before the end of the first period. Move tuning used a hash-split 20% of markets that the reported numbers never touch.

**Honest tests.** Features that must use only the past are tested by changing the future. Pure functions carry the methods, so tests run on toy data in code and never read the real files. The API is checked against fixtures and against missing files.

## What I would do next

- **Label something.** The wash review set exists and is unlabelled; labelling those 80 rows would turn "wash-like" into a precision figure.
- **Funding links** from public Polygon RPC, to join wallets of one owner, which would improve wash links and trader scores alike.
- **More windows**, for a true out-of-time test; every result here has one test period.
- **Run the LLM explainer.** Headline matching alone is weak (about two matches in three could be chance). The next test is whether an LLM that reads the trades and headlines rejects the wrong ones, evaluated against the detector's own `reverted` and `information` kinds rather than judged by eye.

## A note on wording

The scores describe patterns in public fills. A wallet with a persistent markout edge may be a skilled trader, a market maker or a fund. Nothing here says why, and nothing should be read as an accusation.
