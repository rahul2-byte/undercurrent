"""The evaluation files: `GET /api/eval/<name>` returns `derived/eval/<file>.json` as it is.

Why one route for all: every method writes its numbers to one JSON file and the Results page reads
them unchanged, so a number on the site can be traced to its file. The table also says how each
file is made, which is what a 404 answers.
"""

from __future__ import annotations

import json

from fastapi import APIRouter, HTTPException

from undercurrent import config

router = APIRouter()

FILES = {  # name in the URL: (file, what writes it)
    "moves": ("moves_eval", "undercurrent detect-moves"),
    "trade-anomaly": ("trade_anomaly_eval", "undercurrent score-trades"),
    "premove": ("premove_eval", "undercurrent score-premove"),
    "traders": ("traders_eval", "undercurrent score-wallets"),
    "traders-adjusted": ("traders_adjusted_eval", "undercurrent score-wallets"),
    "wash": ("wash_eval", "undercurrent detect-wash"),
    "explainer": ("explainer_eval", "undercurrent explain"),
    "unseen": ("unseen_eval", "scripts/unseen_test.py run"),
    "move-coming": ("move_coming_check", "scripts/move_coming_check.py"),
    "block-times": ("block_times", "undercurrent fix-block-times"),
    "live-forecast": ("live_forecast_eval", "undercurrent fit-live-forecast"),
    "live-record": ("live_record_eval", "scripts/live_record.py"),
}


@router.get("/eval/{name}")
def evaluation(name: str) -> dict:
    if name not in FILES:
        raise HTTPException(status_code=404, detail="no such evaluation")
    file, command = FILES[name]
    try:
        return json.loads(config.eval_path(file).read_text())
    except (OSError, ValueError):
        raise HTTPException(status_code=404, detail=f"not made yet: uv run {command}") from None
