# Undercurrent

A local portfolio project that looks for unusual trades and traders in Polymarket's public
trade history, explains price moves, and shows it all in a small website. This first piece is
the foundation: a DuckDB warehouse over the downloaded data, a FastAPI API and a React site
with market search and price charts. Everything runs offline on one laptop.

## Quick start

```bash
# 1. Download the data slice (about 5 GB, resumable; the download takes a while)
uv run scripts/download_data.py

# 2. Build the warehouse (rebuilds from scratch, takes seconds to a minute or two)
uv run undercurrent build-warehouse

# 3. Find price moves and evaluate the detector (about half a minute; writes data/derived/)
uv run undercurrent detect-moves

# 4. Score every order: how unusual, and how much it looks like pre-move flow (about 15 minutes,
#    up to ~7 GB of memory with 3 workers; needs detect-moves first; writes data/derived/)
uv run undercurrent score-trades

# 5. Start the API on http://localhost:8000  (interactive docs at /docs)
uv run undercurrent serve

# 6. In another terminal, start the website on http://localhost:5173
export PATH=$HOME/.nvm/versions/node/v26.10.0/bin:$PATH
cd web && npm install && npm run dev
```

Data lives in `data` by default; set `UNDERCURRENT_DATA` to use another
folder. Data is never committed.

## Check command

```bash
uv run ruff check . && uv run pytest -q && (cd web && PATH="$HOME/.nvm/versions/node/v26.10.0/bin:$PATH" command npm run build)
```

## Where to read more

- [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md): how the pieces fit together
- [docs/methods/moves.md](docs/methods/moves.md): the price-move detector and its evaluation
- [docs/methods/trade-anomaly.md](docs/methods/trade-anomaly.md): the trade anomaly models and their evaluation
- [docs/decisions/](docs/decisions/): why each design choice was made
- [docs/ROADMAP.md](docs/ROADMAP.md): the planned tickets
