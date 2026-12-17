# Order markouts and trader scores (HUB-46)

Code: `src/undercurrent/wallets/`. Command: `uv run undercurrent score-wallets` (5.8 minutes, peak 5.4 GB with
3 workers, on the full data; every order is processed, nothing is sampled). Outputs in `data/derived/`:
`order_markouts.parquet` (one row per taker order, sorted by wallet), `wallet_scores.parquet` (one row per wallet
and period), `eval/traders_eval.json` (every number below), `models/wallet_models.joblib`.
Choices and the evidence for them: [decision 0008](../decisions/0008-trader-scores.md).
Wording: a wallet has an *edge that is or is not distinguishable from luck*, or is *unusual*; nothing here says
anything about intent.

## Why markouts (the HUB-45 lesson)
HUB-45's pre-move classifier turned out to predict "this market is about to move", not "this order is informed":
a market-state-only ablation matched it and wallet features added nothing. A **markout** measures what the price
did after an order *in the order's own direction*. A buyer and a seller at the same moment get opposite
markouts, so the "market is about to move" effect cancels and what is left is direction skill. The turn from
orders to wallets is the next step: one lucky order proves nothing, a wallet whose orders keep being followed by
favourable moves, in many different markets, is evidence.

## Definitions
- `L(p) = logit(clip(p, 0.01, 0.99))`. `markout_h = direction x (L(p_{t+h}) - L(p_fill))` for h = 5 min, 1 h, 6 h,
  24 h. `direction` is +1 for "pushes YES up" (buy YES or sell NO), `p_fill` the order's VWAP on the YES scale.
  `p_{t+h}` is the last trade at or before t+h among trades **strictly after the order's own block** (its own
  fills are excluded). No such trade: the markout is missing (NaN), not zero. If t+h reaches the end of the data
  window the horizon is unobserved: NaN plus a bit in `cut`. Of 20.46M recent-window orders, 98.7% have an
  observed 6 h markout. Timestamps are not monotone in chain order, so "at or before" uses the running maximum of
  timestamps. Checked against a brute-force reimplementation on sampled orders (0 mismatches).
- **Hold-to-resolution return** per $: long YES at p pays (1-p)/p if YES wins and -1 otherwise; a -1 order is long NO
  at 1-p and pays p/(1-p) if NO wins; p clipped to [0.01, 0.99]. Only for markets with a known winner.
- **Periods**: `p1` = recent orders before 19 Nov 2026, **a one-day gap** (the longest horizon: a late p1 order's
  24 h markout would otherwise read p2 prices), `p2` = from 20 Nov. `p2_new` = p2 orders in markets that opened
  after 20 Nov (shares no market with p1). `election_2024` is its own period and `recent_2026` the whole window
  (website default; never used for the persistence test). Each period's scores use only that period's data.

## Wallet features (per period)
Orders, markets, USD, age in our data (first fill in any role), USD-weighted mean markout at 1 h / 6 h / 24 h, hit
rate (share of orders with a positive markout), hold-to-resolution ROI (a p1 order counts only if its market's last
trade was before **19 Nov 00:00 UTC, the end of p1**, so no outcome from the gap or from p2 reaches a p1 field;
the ROI is the only resolution-derived field), concentration (Herfindahl index and top-market share over markets), share of USD in
orders labelled pre-move by HUB-45, a fresh-wallet-big-first-bet flag (first fill in the period, not in the
first 3 days after a window opened, first order in the 99.9th size percentile of p1's fresh wallets), maker share
of volume (from the raw fills).

## Is the edge luck? (cluster-robust t, shrinkage, permutation, FDR)
- **Cluster-robust t.** Orders in one market share news and price, so they are not independent. The
  USD-weighted mean's standard error uses markets as clusters (CR1: `G/(G-1) sum_c u_c^2 / (sum w)^2`, `u_c` the
  cluster's weighted residual sum). Wallets with fewer than 5 markets get an iid floor, and every wallet at least
  0.05 logit.
- **Empirical-Bayes shrinkage.** Observed mean ~ N(true edge, se^2), true edge ~ N(mu0, tau^2); mu0 and tau^2
  by the method of moments over wallets with at least 10 orders in 5 markets (p1: mu0 = -0.19, tau^2 = 0.19 at
  6 h). The edge score is the posterior mean, so thin histories are pulled to the average. (The first, precision-
  weighted estimator collapsed to tau^2 = 0 because a few wallets had a standard error near zero; see the ADR.)
- **Sign-flip permutation test.** Tested wallets: at least 30 orders in 20 markets with a 6 h markout. Under "no
  skill" a market's net markout is as likely negative as positive, so we flip each market's sign at random
  in three Monte Carlo stages (2,000 draws; 100,000 for p < 0.01; 2,000,000 for p < 1e-4) and ask how often the
  total reaches the real one. One-sided: positive edge. The smallest reportable p is 1/2,000,001 = 5e-7, below
  the smallest BH cutoff that matters (0.1 / 26,000 = 3.8e-6) and the same order as the exact minimum for 20
  markets (2^-20 = 9.5e-7); with 10 markets (p >= 1e-3) no wallet could ever be significant.
- **Benjamini-Hochberg** across the tested wallets of each period, at 10% FDR (q < 0.1).

| Period | Wallets | Tested | q < 0.1 | uncorrected p < 0.05 (chance alone: ~5% of tested) |
|---|---|---|---|---|
| p1 | 219,454 | 26,218 | **417** (1.6%) | 1,746 |
| p2 | 135,951 | 17,735 | 238 | 1,084 |
| election_2024 | 387,398 | 24,826 | **3** | 396 (1,241 expected by chance) |

So most wallets are indistinguishable from luck, a small number clearly are not, and in the 2024 window almost none.

## Does skill persist? (the central test)
Wallets active in both periods (p1: at least 10 orders in 5 markets; p2: at least 10 orders in 3 markets with a 6 h
markout): 23,532. Rank by **p1 data only**; measure the USD-weighted 6 h markout in p2 (mean over wallets, wallets
equal weight). The average wallet's p2 markout is -0.19 (takers pay to trade); 95% intervals resample wallets with
the top-decile cut recomputed.

| Ranking from p1 | Top decile p2 | Rest | Top minus rest [95% CI] | Top 100 | Spearman |
|---|---|---|---|---|---|
| **Shrunk edge (ours)** | +0.046 | -0.218 | **+0.263** [0.232, 0.297] | +0.503 | **0.260** [0.248, 0.273] |
| Raw mean markout | -0.021 | -0.210 | +0.189 [0.152, 0.226] | +0.177 | 0.226 |
| Cluster-robust t | +0.071 | -0.221 | +0.291 [0.259, 0.322] | +0.359 | 0.219 |
| Hit rate | +0.110 | -0.225 | **+0.335** [0.298, 0.370] | **+0.599** | 0.182 |
| Total volume | -0.158 | -0.195 | +0.037 [0.010, 0.067] | -0.218 | -0.017 |
| Hold-to-resolution ROI (cutoff 19 Nov) | -0.173 | -0.195 | +0.022 [-0.011, 0.055] | -0.125 | 0.027 |
| Random | -0.198 | -0.191 | -0.008 [-0.041, 0.028] | -0.229 | -0.005 |

- **Skill in the markout persists.** The top decile of p1 is about 0.26 logit better than the rest in p2, and the
  decile table is monotone (p2 markout +0.05 in decile 1 to -0.51 in decile 10; share of wallets positive 55% to
  20%). Volume and hold-to-resolution ROI do not predict it.
- Of the **337 p1 wallets with q < 0.1 that are active in p2, 76% (95% CI 72 to 80%) are still positive**, against
  36% of all evaluated wallets (35% of the non-significant ones).
- **It is not the shared markets.** Restricting p2 outcomes to markets that opened after p1 ended: top minus rest
  +0.281 [0.242, 0.326], Spearman 0.224, 78% of significant wallets still positive.
- Horizon check (not a tuning step): top minus rest +0.20 / +0.26 / +0.29 at 1 h / 6 h / 24 h.
- **Honest comparison.** Shrinkage beats the raw mean everywhere and wins on rank correlation, but the hit rate and
  the t-statistic are as good or better on the top-decile gap; the hit rate also wins on the top 100. Mean markouts
  are heavy-tailed (a few jumps to resolution), so a robust statistic does well. The edge score is the best
  *estimate*; it is not a clear winner as a *ranking*.
- The 6 h horizon, the thresholds and all baselines were fixed before p2 was looked at; nothing was tuned on p2.

## Unusual-trader score
An Isolation Forest (300 trees x 256 rows) on 12 standardised wallet features (log orders / markets / USD / mean
order size, concentration, top-market share, log age, pre-move share, maker share, clipped 6 h markout, hit rate,
log first-order size of fresh wallets), fitted on 200,000 p1 wallets with at least 5 orders and applied to every
period. The percentile is against the p1 scores. Reasons are the feature percentiles above 95% ("first trade was in
the top 0.1% for size among wallets new to the data", "73% of volume in one market", "6 h markout in the top 1%
(q = 0.04)"), at most three per wallet. The reference for the markout percentile includes thin wallets, so even
the strongest wallets read "top 5%" there; read the q-value instead.

## Case studies (all in `traders_eval.json`)
- **Top edge in p1** (tested wallets, edge +1.4 to +2.9 logit, q 0.0002 to 0.13): all trade **small dollars** (total volume $56 to $7.5k), mostly as snipers on near-decided markets.
  The #2 wallet has 415 orders in 66 markets and 92% positive markouts but traded $736 in total; its orders are $0.40
  at 92c on sports games that then went to 99c. An edge in logit units is not an edge in dollars. In p2, 7 of the 8
  top-10 wallets with p2 data stayed positive (one of the 8 on only 3 orders; two have no p2 orders).
- **Most unusual in election_2024** (percentile 100%): mostly single-market wallets with $5k to $480k, several
  with 57 to 100% of volume before a same-direction move, or a huge first order from a new wallet; none has a
  testable edge. These are unusual, which has many ordinary explanations (market makers, funds, hedgers).
- Markouts of pre-move-labelled orders (HUB-45) are +0.77 at 6 h vs -0.08 for the rest: the label does select
  flow that was followed by moves, which is why it could not separate informed from just-in-time.

## Limitations
- **Data windows truncate history**: a wallet's age and prior behaviour start at the window (first 3 days
  excluded from "fresh"); two months of 2024 and two months of 2026 say nothing about other periods. The 2024
  window has almost no significant wallets, so skill is regime-dependent or the tests have less power there.
- **No funding links**: wallets of one person are separate here (a funded-by graph needs RPC data, out of scope).
- **Wash wallets are not excluded** (HUB-51 runs in parallel): wash volume cannot create a markout edge by itself, but
  it inflates volume, order counts and the anomaly score. The profile shows the wash fields when HUB-51's file exists.
- **Taker-only**: maker orders are not scored; maker share is a feature only. Markouts treat the taker as the
  informed side, which a market maker is not.
- **Survivorship and selection**: tested wallets need 30 orders in 20 markets; persistence needs activity in both
  periods, so wallets that stopped or were liquidated drop out. Both bias toward persistent traders.
- **Edge is in log-odds, not dollars**, and clipped at 1%/99%, so cheap orders near resolution are over-rewarded
  (dust snipers above). The null centres at zero while the average taker earns -0.19, so the test is conservative for
  positive edge. Sign-flip draws are shared across wallets within a block (each p-value is still valid alone).
- Persistence is a statement about a 5-week and a 3-week period; a shared market-level momentum is controlled only
  by the new-markets check.

## Architecture notes
- `wallets/markouts.py` (pure markout and resolution maths), `stats.py` (cluster t, EB, sign-flip, BH),
  `stages.py` (workers: markouts per market chunk, wallet sums per address bucket, one fills scan), `scores.py`
  (period statistics, Isolation Forest, reasons), `evaluate.py` (persistence and baselines), `run.py` (orchestration,
  guards, evaluation file), `periods.py` (period definitions).
- `api/wallets.py`: `GET /api/wallets` (sort unusual / edge / volume; min_orders, significant_only, q prefix, window,
  limit, offset; window is `recent_2026`, `p1`, `p2` or `election_2024`), `GET /api/wallets/{address}`,
  `GET /api/eval/traders`. All read parquet inside the query and degrade to empty or 404 when a file is missing; the
  profile adds `wallet_wash.parquet` (HUB-51: wash_usd, wash_share, cluster_id, linked_group_id) when it exists.
  Real-data timings: feed 40 to 90 ms, profile 180 ms, evaluation 3 ms.
- Web: `/wallets` (Traders), `/wallets/:address`; `Address.tsx` now links every wallet address to its page (with a
  separate copy button); types and formatters in `web/src/walletApi.ts`, styles in `web/src/wallets.css`.
- Pipeline data flow: `trade_scores.parquet` + warehouse -> `order_markouts.parquet` (sorted by wallet) -> wallet
  sums per period -> `wallet_scores.parquet`. Trial runs (`--limit-markets`) write to `derived/dev/`.
- Memory: peak 5.3 GB in the scoring stage (main process holds 1M wallet-period rows); the heavy stages stay at
  4.1 GB with three workers.
