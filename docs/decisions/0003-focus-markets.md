# 0003: Focus markets, leaving out short-horizon crypto "Up or Down" markets

## Context
Polymarket creates crypto "Up or Down" markets in bulk: every 5 minutes, 15 minutes, 4 hours,
hour and day, for Bitcoin, Ethereum, Solana, XRP and others (questions like "Bitcoin Up or Down -
October 14, 10:30PM-10:45PM ET", slugs like `btc-updown-5m-1792036800`). Each one is a coin flip
on a short price tick. They dominate trade counts and would drown out the markets we want to
study for unusual trading.

## Decision
A market is a **focus market** unless its `question` contains "up or down" (case-insensitive).
Everything else is kept, including "Will Bitcoin hit $100k in November?" style markets.
Why the question and not the slug: the question catches every horizon (5m, 15m, 4h, hourly and
daily markets); the `-updown-` slug is missing on hourly markets and also matches a few
unrelated events. Checked on the full markets table (6.4M rows): 1,071,989 questions match;
the slug rule matches 985,703, and 17 of those lack the phrase in the question (SpaceX IPO
"Up/Down" and some unemployment-rate markets that are not short-horizon). The rule is one line (`SHORT_HORIZON_SQL` in `warehouse/build.py`).

Excluded markets stay in `markets` and `trades` (`is_focus = false`) but have no price bars and
are hidden from market lists unless `focus=false` is passed.

## Measured effect
Snapshot: 27 of 162 trade parts downloaded. All of the election window, but only the first day
(2026-10-15) of the recent window. The recent-window share will move as parts arrive; rerun the
query below after the full download.

| Slice | Markets | Excluded markets | Trades | Excluded trades | USD volume | Excluded volume |
|-------|--------:|-----------------:|-------:|----------------:|-----------:|----------------:|
| election_2024 | 6,739 | 0 (0.0%) | 14,593,155 | 0 (0.0%) | $2,347.6M | $0 (0.00%) |
| recent_2026 (1 day so far) | 22,201 | 1,836 (8.3%) | 1,563,288 | 814,951 (52.1%) | $49.7M | $6.1M (12.2%) |
| all | 28,940 | 1,836 (6.3%) | 16,156,443 | 814,951 (5.0%) | $2,397.3M | $6.1M (0.25%) |

Excluded markets by horizon (recent window snapshot): 5-minute 1,240 markets / 629,083 trades;
15-minute 441 / 160,363; 4-hour 33 / 4,254; hourly and daily 122 / 21,251.

So these markets are about half of all trades in the recent window but only about 12% of its
volume: lots of tiny trades. The 2024 window predates them.

Reproduce: in the warehouse, join `market_stats` to `markets` and sum `n_trades` and
`usd_volume` with and without `WHERE NOT is_focus`, grouped by `"window"`.

## Consequences
- Lists, bars, overview "top markets" and later models see a cleaner set of markets.
- Anything that looks for manipulation in the short-horizon markets themselves is out of scope.
- The rule is text-based. A differently worded short-horizon market would slip through; the
  Overview page shows the focus count so a drift would be visible.
