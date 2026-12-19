"""Where the data lives and which time windows we study.

Every other module asks this one for paths, so there is a single place to change them.
The data directory comes from the UNDERCURRENT_DATA environment variable. Tests point it at
a temporary folder, so they can never touch the real 5 GB download. The paths are functions,
not constants, so they read the variable at call time and not once at import.
"""

from __future__ import annotations

import os
from datetime import UTC, datetime
from pathlib import Path

# <repo>/data, wherever the repo is cloned
DEFAULT_DATA_DIR = Path(__file__).resolve().parents[2] / "data"

# [start, end) in UTC. Same two slices that scripts/download_data.py fetches
# (see docs/decisions/0001-data-slice.md).
WINDOWS: dict[str, tuple[str, str]] = {
    "election_2024": ("2024-10-01", "2024-12-01"),
    "recent_2026": ("2026-10-15", "2026-12-13"),
}


def _unix(day: str) -> int:
    return int(datetime.strptime(day, "%Y-%m-%d").replace(tzinfo=UTC).timestamp())


# window name -> (start_unix, end_unix), end exclusive
WINDOW_BOUNDS: dict[str, tuple[int, int]] = {
    name: (_unix(a), _unix(b)) for name, (a, b) in WINDOWS.items()
}


def data_dir() -> Path:
    return Path(os.environ.get("UNDERCURRENT_DATA", DEFAULT_DATA_DIR))


def trades_glob() -> str:
    return str(data_dir() / "raw" / "trades" / "part-*.parquet")


def markets_path() -> Path:
    return data_dir() / "raw" / "markets.parquet"


def warehouse_path() -> Path:
    return data_dir() / "warehouse.duckdb"


def derived_dir() -> Path:
    """Model outputs (derived data), kept apart from the warehouse (docs/decisions/0005)."""
    return data_dir() / "derived"


def moves_path() -> Path:
    return derived_dir() / "moves.parquet"


def baseline_moves_path() -> Path:
    return derived_dir() / "eval" / "baseline_moves.parquet"


def moves_eval_path() -> Path:
    return derived_dir() / "eval" / "moves_eval.json"


def trade_scores_path() -> Path:
    return derived_dir() / "trade_scores.parquet"


def trade_eval_path() -> Path:
    return derived_dir() / "eval" / "trade_anomaly_eval.json"


def models_dir() -> Path:
    return derived_dir() / "models"


def wash_path(name: str) -> Path:
    """Wash-trading outputs: wash_pairs, wash_clusters, wash_edges, wallet_links,
    market_wash and wallet_wash parquet files in the derived folder."""
    return derived_dir() / f"{name}.parquet"


def wash_eval_path() -> Path:
    return derived_dir() / "eval" / "wash_eval.json"


def order_markouts_path() -> Path:
    return derived_dir() / "order_markouts.parquet"


def wallet_scores_path() -> Path:
    return derived_dir() / "wallet_scores.parquet"


def traders_eval_path() -> Path:
    return derived_dir() / "eval" / "traders_eval.json"


def wallet_wash_path() -> Path:
    """Written by the wash-trading piece; may not exist."""
    return derived_dir() / "wallet_wash.parquet"


def live_eval_path() -> Path:
    return derived_dir() / "eval" / "live_eval.json"


# --- Move explainer -------------------------------------------------------------
# Universe: every `information` move plus the largest `reverted` moves, up to this many.
EXPLAIN_MAX_REVERTED = 1500


def explain_dir() -> Path:
    """Evidence packs, rule-based explanations and LLM outputs (derived data)."""
    return derived_dir() / "explain"


def news_cache_dir() -> Path:
    """One JSON file per GDELT request, keyed by query + window (see news/gdelt.py)."""
    return derived_dir() / "news_cache"


def gkg_dir() -> Path:
    """Title index built from GDELT's raw 15-minute GKG files: one parquet and one manifest per
    day (see news/gkg.py)."""
    return derived_dir() / "news" / "gkg"


def news_matches_path() -> Path:
    """Per-move articles found in the title index (see news/match.py)."""
    return derived_dir() / "news" / "gkg_matches.parquet"


def explainer_eval_path() -> Path:
    return derived_dir() / "eval" / "explainer_eval.json"


# --- Live layer -----------------------------------------------------------------


def live_dir() -> Path:
    """Everything the live layer writes, apart from the warehouse (docs/decisions/0011)."""
    return data_dir() / "live"


def chain_eval_path() -> Path:
    return derived_dir() / "eval" / "chain_eval.json"
