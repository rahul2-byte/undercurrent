# Wash-like trading and linked wallets

## What it answers
How much reported volume changes nobody's position, and which wallets trade together? Reported volume can overstate real activity, and anything that trusts volume inherits that.

## How it works
Each fill moves tokens from one wallet to another. Each fill is counted once, by the first rule that catches it.
1. **Self-matched:** maker equals taker.
2. **Pair round trips:** the same token goes from A to B and back within 1 hour and 1 cent. The pair must net to about zero (80% cancelled), the pair must be at least 50% of both wallets' volume in that market, and the matched USD at least $20.
3. **Rings:** 3 or more wallets in one market-day, trading mostly among themselves (70% of each member's volume) and ending with about no net tokens (80% cancelled), with $50 or more inside.
4. Flagged groups that share wallets are joined into clusters.
5. **Linked wallets:** two wallets placing same-direction taker orders within one block of each other in at least 3 markets, at least 5 times more often than chance (1% false discovery). Very crowded blocks are skipped.

## Why this way
- **Token flow, not buy and sell labels.** A round trip needs the same token to come back.
- **Both wallets' share.** A market maker facing many customers is not a pair.
- **Count markets, not orders.** One busy market cannot create a link.
- **Fixed thresholds**, set before looking at flagged volume ([decision 0009](../decisions/0009-wash-detection-design.md)).

## Results
**Planted patterns** (4,800 fake patterns in 400 real markets):

| Pattern | Found |
|---|---|
| Self-matched fills | 100% |
| Rings of 3 to 6 wallets | 95.7% |
| Pair round trips, all variants | 68.5% (91%, 91%, 86% with 0, 25, 50% outside volume; 0% at 75%, by design) |
| Decoy: two market makers holding inventory (should not be flagged) | 8.7% flagged |

**Links:** on shuffled data the rule finds 0 links, and on time-shifted data 24 and 20, against 69,521 on real data.

**Real data:**

| | |
|---|---|
| Wash-like share of $7.31B volume | 5.66% ($413.5M) |
| Election 2024 window / late 2026 window | 17.5% / 0.08% |
| Pair round trips / rings | $397.3M / $16.2M |
| Flagged pairs / rings / clusters | 3,817 / 755 / 2,336 |
| Markets with 10% or more (volume at least $1,000) | 658 |

The volume is concentrated in a few long-dated markets. No self-matched fill exists in this data.

## What it cannot show
- **Precision on real data is unmeasured.** There are no human labels. 5.66% means "wash-like by this rule", not a measured wash rate.
- Two market makers who trade nearly flat against each other look the same as wash trading.
- "Linked" is correlation, not common ownership. There are no funding links in the data.
- Slow or noisy round trips are missed, and likely rings that cross midnight.
- The two windows differ in market mix, so the gap between them is not a trend.
- It describes fills. It says nothing about anyone's intent.

## Run it
```bash
uv run undercurrent detect-wash
```
Code in `src/undercurrent/wash/`: `core.py` (detectors), `links.py`, `run.py`, `evaluate.py`.
Outputs in `data/derived/`: `market_wash`, `wash_pairs`, `wash_clusters`, `wallet_links`, `wallet_wash`, `eval/wash_eval.json`.
Pages: `/wash`, `/wash/clusters/:id`, and a section on each market page.
