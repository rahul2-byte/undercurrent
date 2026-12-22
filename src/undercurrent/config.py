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


def eval_path(name: str) -> Path:
    """The numbers of one method: derived/eval/<name>.json, read by the Results page."""
    return derived_dir() / "eval" / f"{name}.json"


def table_path(name: str) -> Path:
    """One output table: derived/<name>.parquet. It may not exist yet."""
    return derived_dir() / f"{name}.parquet"


def models_dir() -> Path:
    return derived_dir() / "models"


def explain_dir() -> Path:
    """Evidence packs and rule-based explanations."""
    return derived_dir() / "explain"


def gkg_dir() -> Path:
    """Title index built from GDELT's raw 15-minute files (news/gkg.py)."""
    return derived_dir() / "news" / "gkg"


def live_dir() -> Path:
    """Everything the live layer writes, one folder per run."""
    return data_dir() / "live"
