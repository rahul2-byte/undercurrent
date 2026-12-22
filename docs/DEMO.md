# Three-minute demo

Goal: show that the project finds patterns in unlabelled data and is honest about what each result is worth.

Say "unusual", "wash-like", "linked". Never accuse a wallet of anything.

## Before
Start the API and site (see the README). For live data, the evening before: `uv run undercurrent live --quick --history-hours 24`. Offline: `uv run undercurrent replay --from 2026-12-08 --to 2026-12-09 --speed 60`.

## Route
1. **Board, `/` (45 s).** "Each dot is a market that traded in the last hour. Higher means a sudden move is likelier. At 80% it gets a prediction." Open a finished thread: what it said, why, what happened. Point at the random-markets score and the missed moves.
2. **Overview, `/research` (20 s).** "147.7 million trades. Each idea faced a simple alternative, and the ones that sank are shown too."
3. **Market, `/markets/253591` (20 s).** The 2024 presidential election market, about $727.5M of volume. Arrows are detected moves. No wash-like volume is flagged.
4. **Move, `/moves/3e242c7f9dc12159` (35 s).** A ceasefire market fell from 96.7c to 7.3c and stayed there. The start is one exact trade (block 98,358,445). Of the 8 orders just before it, the best pre-move score is 2.4% against a 1.6% base rate: the model sees nothing special.
5. **Trader, `/wallets`, search `0x997c` (25 s).** In part 1 its edge was +1.24 and unlikely to be luck (q = 0.006). In part 2 it was +0.17 (q = 1.0). One strong period is not proof.
6. **Wash cluster, `/wash/clusters/c-86dd69151b` (15 s).** 37 wallets, 32 markets, $22.4M of wash-like volume.
7. **Results, `/evaluation` (20 s).** "Same recall as a 10-point rule, far fewer false alarms. The order model is matched by one that ignores the order. Wash precision on real data is unmeasured."

Close: "The method that carries over is how to test detectors with no labels."

## Likely questions
- **Is it just "busy markets move"?** The money-in-the-last-hour rule is right 43% of the time, the model 83% on the same later weeks.
- **How often is it right live?** 70% of 327 in a replay, against 3.4% for random markets. It announces one move in five.
- **Could a prediction be changed afterwards?** An edited post breaks the fingerprint chain. A log rewritten from the start would not.
- **Does a significant wallet mean wrongdoing?** No. It says nothing about why.
- **What was the hardest bug?** The dataset's 2024 clock ran hours slow. Real block times from the chain fixed it.
