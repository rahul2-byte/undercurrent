# 0019: Show the move forecast on the market page

## Context
The model that asks "will a price move of any kind start in this market within 6 hours?" passed the
locked test of decision 0016 clearly, and the website did not show it.

## Decision
- **A batch file, not a model in the website.** `undercurrent forecast-moves` runs the saved model
  (`trade_models_v2.joblib`, nothing refitted or chosen) and writes `derived/move_forecast.parquet`
  and `derived/eval/move_forecast_eval.json`. The API reads them.
- **Only truly later orders.** The model was fitted before 8 November 2026 18:00 and corrected on 9 to
  25 November, so nothing before 26 November is written. A test checks this.
- **1-in-10 sample, the last order per market per 5 minutes.** The hit table counts these points, so
  it is weighted by time with trading, not by order.
- **Its own chart under the price chart, not the same time axis.** The forecast covers only the weeks
  from 26 November, and the price chart leaves out hours without trades, so its axis is not linear in
  time. Forcing the two together would squeeze the forecast into a corner of long markets.
- **Markets without a forecast (or with fewer than 5 points) show nothing.**

## Result (26 November to 12 December, 150,096 points with a known outcome, 8,995 markets)
| It said | Points | A move started within 6 h |
|---|---|---|
| 0-20% | 99,769 | 4% |
| 20-40% | 14,336 | 25% |
| 40-60% | 10,355 | 43% |
| 60-80% | 9,049 | 65% |
| 80-100% | 16,587 | 93% |

At 50% or more: precision 0.78, recall 0.71, against a base rate of 0.22. PR-AUC 0.84.

## Limits, said on the page or here
- It says when, not which way. It is not a trading signal.
- 48% of the moves in these markets after 26 November are the market settling.
- Nearly all of the 80-100% points are sports (16,052 of 16,587). Outside sports and other fast
  markets it is much weaker: PR-AUC 0.38 for politics (base rate 0.07), 0.06 for the economy (0.02).
- These weeks had been looked at before for other models, so the table is a forward check, not a
  second untouched test.
