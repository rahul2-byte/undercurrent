# Undercurrent (Polymarket market-integrity lab)

Portfolio project: finds unusual trades and traders in Polymarket data, explains price moves, and shows it all in a local website. Research behind it: `research/POLYMARKET_RESEARCH_REPORT.md`.

## Project facts
- Plane: project `HUB`; parent ticket HUB-42. One sub-ticket per core piece.
- Repo: private GitHub remote `origin` (`rahul2-byte/undercurrent`); push only when the user says so. Use the local flow (WORKFLOW.md §3b): worktree branch → checks → cross-model review → squash-merge to `main`.
- Scope now: local only, offline and live (the user asked for the live part on 2026-12-19; design in `docs/decisions/0011-live-design.md`). No hosting until the user says so.
- Check command (must pass before merge):
  `uv run ruff check . && uv run pytest -q && (cd web && PATH="$HOME/.nvm/versions/node/v26.10.0/bin:$PATH" command npm run build)`
- Node: put that bin dir on PATH and call `command npm` (the zsh nvm lazy-load function loops in agent shells, HUB-13).

## Rules
- Polymarket's own sites are blocked in India. Never call polymarket.com hosts and never bypass the block (no proxies, VPNs or mirrors). Data comes from the Hugging Face dataset `SII-WANGZJ/Polymarket_data` and, later, public Polygon RPC.
- Data lives in `data/` (git-ignored; the default is `data/` in the checkout). In a worktree, set `UNDERCURRENT_DATA` to the main checkout's `data/`. Never commit data. Tests use tiny fixtures built in code.
- Python through `uv` only. Frontend in `web/` (Vite + React + TypeScript).
- Wording in code, UI and docs: "unusual" or "anomalous", never "insider" or any accusation against a wallet.
- Every module starts with a short docstring saying what it does and why this method was chosen, so the user can explain it in an interview. Design choices go in `docs/decisions/` (one short file each).
- Models: train on past data, test on later data (time split), always compare with a simple baseline, and report the numbers honestly in `docs/` and the website's evaluation page.
