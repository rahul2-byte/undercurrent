# 0006: Move-detector parameters: what was tuned, on what, and what changed

## Context
The method ([docs/methods/moves.md](../methods/moves.md)) has a handful of numbers. They must not be
chosen on the data that is used to report the results.

## Decision
- **Tuning split.** Markets are split by `crc32(market_id) % 5`: bucket 0 (20%) is the `tune` split,
  the rest is `eval`. Tuning used only `tune` markets, seed 777, 700 sampled (market, window) pairs,
  4 injections and 2 control slices each, and the same injection sites for every parameter set
  (paired comparison). Reported numbers use only `eval` markets and seed 20260101.
  Script: `uv run scripts/tune_moves.py` (writes `data/derived/eval/moves_tuning.json`).
- **Result: the design defaults stay.** One parameter at a time, on the tune split (recall of injected
  jumps, `information` false alarms per market-day in the no-jump null, median start error):

| Change | Recall | Null info/day | Start err (median) |
|---|---|---|---|
| defaults (`z_min` 6) | 61.9% | 0.0235 | 126 s |
| `z_min` 4 / 5 | 67.6% / 64.8% | 0.0265 / 0.0235 | 152 / 140 s |
| `z_min` 8 / 10 / 12 | 55.2% / 48.9% / 44.3% | 0.0138 / 0.0117 / 0.0077 | 116 / 112 / 104 s |
| `sigma_floor` 0.02 / 0.08 | 62.0% / 56.4% | 0.0245 / 0.0214 | 126 / 119 s |
| `min_horizon_usd` 100 / 1000 | 65.0% / 55.3% | 0.0286 / 0.0179 | 134 / 126 s |
| `min_pp` 3 / 8 | 63.3% / 56.9% | 0.0342 / 0.0179 | 128 / 119 s |
| `band_k` 2 / 4 | 61.5% / 62.6% | 0.0235 / 0.0235 | 124 / 129 s |
| `band_floor` 0.05 / 0.2 | 60.6% / 62.9% | 0.0240 / 0.0235 | 123 / 152 s |
| `start_pad_min` 15 / 60 | 62.1% / 60.8% | 0.0235 / 0.0209 | 134 / 124 s |
| horizons (5, 30) / (5, 30, 120, 360) | 57.8% / 61.6% | 0.0230 / 0.0204 | 118 / 128 s |

  Recall and false alarms move together along one curve (`z_min`, `min_pp`, `min_horizon_usd`,
  `sigma_floor`). The null rate rests on only about 30 alarm events per setting, so differences of a few
  points are inside the noise. `z_min` 5 is the one setting that looks free (+2.9 points recall, same alarm
  rate); we kept 6, the design's starting value, rather than pick the best cell of a noisy sweep. The
  other starting values stay too: 5 pp, $300 / 3 trades per horizon, floor 0.04, band 3 x MAD with a 0.1
  logit floor, 30 minutes of padding. The band and padding parameters barely matter. The 120-minute
  horizon is worth 4 points of recall; a 360-minute one adds nothing.
- **Changes made while building, looking at tune-split injections and random real markets** (not at
  the `eval` split). Each fixed a visible defect:
  1. The move ends at the first minute within 10% of the peak, not at the arg-max (on a plateau the
     arg-max is a random noise high).
  2. The band is anchored on the window of the candidate that fired first, not the earliest start of a
     merged long-horizon window (those reached 2 hours back and made starts early); it is capped at half
     the move, and a second try around the price at the anchor handles moves that reverse a spike
     (fallbacks fell from 28% to 0.4%).
  3. Follow-up prices (1 h, 6 h) stop where the market settles beyond 95c/5c, so a game that ends hours
     after a swing is not a "revert".
  4. Dust filter: $50 traded at the new level within 30 minutes. A move of 98 points on $0.21 had topped the
     feed. The injection sites carry the same requirement, so recall is conditional on a tradable site.
  5. `sigma_min_samples` 50 -> 30; `resolution` needs the median later trade (not 90% of them) beyond
     95c/5c, since prices wobble around the threshold at the end of a market.
  The `eval` split was run once end to end as a pipeline test partway through; after it only the
  `resolution` rule, the ablation baseline definition and the evaluation sample size changed.

## Consequences
- The reported recall is for one operating point, not the best of a sweep.
- Changing any parameter means rerunning `detect-moves`; the parameters used are stored in
  `moves_eval.json` next to the numbers.
