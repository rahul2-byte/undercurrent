"""Evaluation index endpoint: which evaluation files exist and when they were written.

What: `GET /api/eval` lists the four model evaluations (moves, trade anomaly, traders, wash)
with `available` and `generated_at`, read from the JSON files in derived/eval/.
Why: the Evaluation page and the README regenerate-note need to know what has been run without
fetching every large JSON; a missing or broken file is reported as unavailable, never as an error.
Each model's full numbers stay at their own `/api/eval/<name>` endpoint. `GET /api/eval/unseen`
serves the one test on weeks nobody had looked at (decision 0016).
"""

from __future__ import annotations

import json
from pathlib import Path

from fastapi import APIRouter, HTTPException

from undercurrent import config

router = APIRouter()


def _entries() -> list[tuple[str, str, str, Path]]:
    # (key, title, command that regenerates it, file)
    return [
        ("moves", "Price moves", "detect-moves", config.moves_eval_path()),
        ("trade-anomaly", "Trade anomaly", "score-trades", config.trade_eval_path()),
        ("traders", "Trader scores", "score-wallets", config.traders_eval_path()),
        ("wash", "Wash trading", "detect-wash", config.wash_eval_path()),
    ]


def _generated_at(path: Path) -> str | None:
    """`generated_at` from the file, or None if the file is missing, unreadable or lacks it."""
    try:
        value = json.loads(path.read_text()).get("generated_at")
    except (OSError, ValueError, AttributeError):
        return None
    return value if isinstance(value, str) else None


@router.get("/eval")
def evaluation_index() -> dict:
    items = []
    for key, title, command, path in _entries():
        generated = _generated_at(path)
        items.append(
            {
                "key": key,
                "title": title,
                "endpoint": f"/api/eval/{key}",
                "command": f"undercurrent {command}",
                "available": path.exists() and generated is not None,
                "generated_at": generated,
            }
        )
    return {"items": items}


# Results written by scripts, not by a CLI command: (endpoint, file, what makes it).
_SCRIPT_RESULTS = {
    "unseen": ("unseen_eval", "scripts/unseen_test.py run"),
    "move-coming": ("move_coming_check", "scripts/move_coming_check.py"),
    "move-variant": ("move_variant_eval", "scripts/eval_move_variant.py"),
}


def _script_result(name: str) -> dict:
    """One of the files above, or a 404 that says how to make it."""
    file, command = _SCRIPT_RESULTS[name]
    path = config.derived_dir() / "eval" / f"{file}.json"
    if not path.exists():
        raise HTTPException(status_code=404, detail=f"not made yet: uv run {command}")
    return json.loads(path.read_text())


@router.get("/eval/unseen")
def unseen_eval() -> dict:
    """The locked recipes on six weeks nobody had looked at (decision 0016)."""
    return _script_result("unseen")


@router.get("/eval/move-coming")
def move_coming_eval() -> dict:
    """What the move forecast knows beyond the timetable."""
    return _script_result("move-coming")


@router.get("/eval/move-variant")
def move_variant_eval() -> dict:
    """The move detector against a variant that was tried and not adopted (decision 0017)."""
    return _script_result("move-variant")
