# Roadmap

| Piece | Status |
|-------|--------|
| Foundation: warehouse, API and website | Done |
| Price-move detector | Done |
| Trade anomaly model | Done |
| Order markouts and trader scores (luck-adjusted skill, wallet pages) | Done |
| Wash trading, linked wallets and real volume | Done |
| LLM move explainer | Rules and news search done; weak (about two news matches in three could be chance). LLM run needs a key |
| Evaluation page and write-up | Done |
| Live engine on a warehouse replay | Done |
| Live runner, API and page, drift check, retraining | Done; follows the head of the chain, a median of 23 seconds behind |
| Live predictions with a thread each, a score with random controls, a log that shows edits | Done (decision 0021) |
| Real block times for the 2024 trades | Done (decision 0020) |
| Rebuilt order model, move forecast, clean test on six unseen weeks | Done (decision 0016) |
| Trader scores with the price level removed | Done (decision 0018); a better luck check after price is open |

Next: let the live board run for weeks and compare its record with the replay, publish the newest log fingerprint somewhere public, run the Claude Haiku explanations, and label the two review sets.
