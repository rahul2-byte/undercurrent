"""Evaluation index endpoint (HUB-49): which evaluation files exist and when they were written.

What: `GET /api/eval` lists the four model evaluations (moves, trade anomaly, traders, wash)
with `available` and `generated_at`, read from the JSON files in derived/eval/.
Why: the Evaluation page and the README regenerate-note need to know what has been run without
fetching every large JSON; a missing or broken file is reported as unavailable, never as an error.
Each model's full numbers stay at their own `/api/eval/<name>` endpoint.
"""

from __future__ import annotations

import json
from pathlib import Path

from fastapi import APIRouter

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
