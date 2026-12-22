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
# (see docs/decisions/0001-data-slice.md). `autumn_2026` is the unseen test window: its trades live
# in a data folder of their own (data/unseen), so it never mixes with the two development windows
# (docs/decisions/0016-an-untouched-test.md).
WINDOWS: dict[str, tuple[str, str]] = {
    "election_2024": ("2024-10-01", "2024-12-01"),
    "recent_2026": ("2026-10-15", "2026-12-13"),
    "autumn_2026": ("2026-09-01", "2026-10-15"),
}


def _unix(day: str) -> int:
    return int(datetime.strptime(day, "%Y-%m-%d").replace(tzinfo=UTC).timestamp())


# window name -> (start_unix, end_unix), end exclusive
WINDOW_BOUNDS: dict[str, tuple[int, int]] = {
    name: (_unix(a), _unix(b)) for name, (a, b) in WINDOWS.items()
}


def data_dir() -> Path:
    return Path(os.environ.get("UNDERCURRENT_DATA", DEFAULT_DATA_DIR))


def unseen_dir() -> Path:
    """The data folder of the unseen test window (point UNDERCURRENT_DATA at it to process it)."""
    return data_dir() / "unseen"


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


def wallet_scores_adjusted_path() -> Path:
    """The price-adjusted wallet scores (`score-wallets-adjusted`); may not exist."""
    return derived_dir() / "wallet_scores_adjusted.parquet"


def traders_adjusted_eval_path() -> Path:
    return derived_dir() / "eval" / "traders_adjusted_eval.json"


def trader_ranking_eval_path() -> Path:
    """The ranking comparison of decision 0018, {"dev": ..., "unseen": ...}."""
    return derived_dir() / "eval" / "trader_ranking_eval.json"


def wallet_wash_path() -> Path:
    """Written by the wash-trading piece; may not exist."""
    return derived_dir() / "wallet_wash.parquet"


def live_eval_path() -> Path:
    return derived_dir() / "eval" / "live_eval.json"


def unseen_eval_path() -> Path:
    """Results of the locked recipes on the unseen window (decision 0016)."""
    return derived_dir() / "eval" / "unseen_eval.json"


def move_forecast_path() -> Path:
    """"Is a move coming?" probabilities on later orders, for the market page."""
    return derived_dir() / "move_forecast.parquet"


def move_forecast_eval_path() -> Path:
    return derived_dir() / "eval" / "move_forecast_eval.json"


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


def premove_scores_path() -> Path:
    """The rebuilt model's score for every order after its training data (`score-premove`)."""
    return derived_dir() / "premove_scores.parquet"


def live_forecast_eval_path() -> Path:
    """How the live forecast does on later orders, written by `fit-live-forecast`."""
    return derived_dir() / "eval" / "live_forecast_eval.json"


def premove_eval_path() -> Path:
    return derived_dir() / "eval" / "premove_eval.json"


def block_times_eval_path() -> Path:
    """How wrong the source's times were, and are after `fix-block-times`."""
    return derived_dir() / "eval" / "block_times.json"


def chain_eval_path() -> Path:
    return derived_dir() / "eval" / "chain_eval.json"
