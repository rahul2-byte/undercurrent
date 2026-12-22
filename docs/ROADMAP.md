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
| Live runner, API and page, drift check, retraining | Done; tested on the chain during catch-up, not yet at the head |
| Rebuilt order model, move forecast, clean test on six unseen weeks | Done (decision 0016) |
| Trader scores with the price level removed | Done (decision 0018); a better luck check after price is open |

Next: run the Claude Haiku explanations, let the live run catch up to the head, and label the two review sets.
