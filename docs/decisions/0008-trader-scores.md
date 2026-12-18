# 0008: Trader scores: markouts, luck adjustment, periods and evaluation

## Context
The trade anomaly model could not separate "informed order" from "market about to move" (a market-state-only ablation matched it).
This piece scores wallets. There is no ground truth for informed trading, so the central question is whether a wallet's
past edge predicts its future edge. Method and results: [methods/traders.md](../methods/traders.md).

## Decisions
1. **Markouts, not the pre-move label, are the wallet's outcome.** Direction x change of logit price (clipped to
   1%..99%) at 5 min / 1 h / 6 h / 24 h, from the last trade strictly after the order's block. Missing is NaN, never 0;
   horizons crossing the data end are flagged. Logit because a move from 5% to 10% is more information than 50% to 55%.
2. **Primary horizon 6 h, fixed in advance** (it matches the trade anomaly label horizon); 1 h and 24 h are reported as a
   sensitivity check only.
3. **Periods with a gap.** p1 ends 19 Nov, p2 starts 20 Nov: the 24 h gap keeps p2 prices out of p1 markouts. Hold-to-
   resolution ROI in p1 counts only markets whose last trade was before 19 Nov 00:00 UTC (the end of p1). The first
   version used 20 Nov (p2's start), so a market finishing inside the gap leaked its outcome into the p1 ROI ranking
   (found in review). ROI is the only resolution-derived p1 field; the cutoff is also written to the eval JSON. A stricter `p2_new` (markets opened after p1)
   removes shared-market momentum from the test.
4. **Markets are the clusters** (cluster-robust t and sign-flip); orders in one market are not independent.
5. **Tested wallets: at least 30 orders in 20 markets** (6 h markout observed). With 20 clusters the sign-flip test
   has an exact minimum p of 2^-20 = 9.5e-7, below the BH threshold for ~26,000 tests (3.8e-6); with 10 markets it
   cannot (p >= 1e-3). The test is Monte Carlo, so eligibility alone is not enough: the draws must resolve that
   p-value (decision 6). Chosen
   from this arithmetic and the counts, before looking at any result.
6. **Permutation p-values are refined adaptively in three stages** (2,000 draws; 100,000 for p < 0.01; 2,000,000 for
   p < 1e-4) and one-sided; BH at 10% per period. A review pointed out that two stages floor p at 1e-5, above the
   smallest BH cutoff; with the third stage the floor is 5e-7. It changed the q < 0.1 counts by a few wallets
   (p1 421 to 417) because a wallet that scored 0 exceedances in 100,000 draws could have a true p of a few 1e-5. Sign-flip draws are shared across wallets within a block of similar size (each p-value stays valid).
7. **Shrinkage uses an unweighted method-of-moments prior** (mu0 = mean, tau^2 = Var - mean se^2), fitted on wallets
   with 10 orders in 5 markets. Two failed attempts are documented because they were instructive: (a) an iid standard-
   error floor sigma0/sqrt(n) for *every* wallet inflated all errors (sigma0 ~ 3 logit is the whole market's spread)
   and tau^2 fell to 0; (b) after limiting the floor to wallets with fewer than 5 markets, the precision-weighted
   DerSimonian-Laird estimator still gave tau^2 ~ 1e-34 because wallets with a near-zero standard error (all markouts
   identical) dominated the weights. The unweighted estimator gives tau^2 = 0.19. A global floor of 0.05 logit stops
   zero-variance wallets looking certain. Both failures were found on the real data, from persistence-independent
   diagnostics (a constant ranking); no p2 number was used to choose between them.
8. **Isolation Forest fitted on p1 only** and applied to all periods; the percentile is against the p1 scores.
9. **Baselines for the ranking**: raw mean, cluster-robust t, volume, hit rate, hold-to-resolution ROI, random. The t
   ranking was added after the first run to have a "statistically informed" baseline; no choice depended on p2.
10. **Trial runs write to `derived/dev/`** so they cannot overwrite real outputs.

## Consequences
- Skill in the markout persists (top decile +0.26 logit, 76% of significant wallets stay positive) but hit rate and t
  rank about as well as the shrunk edge; the page says "best estimate", not "best ranking".
- The edge is in log-odds, so tiny orders near resolution top the edge ranking. A dollar-weighted edge is next work.
- Rerun `score-wallets` after `score-trades` (it reads `trade_scores.parquet`, including labels).
- The wash detector's file is only displayed; wash wallets are not removed from any statistic.
