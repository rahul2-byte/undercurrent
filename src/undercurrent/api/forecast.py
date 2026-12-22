"""Endpoint for the "is a move coming?" forecast of one market.

What: `GET /api/markets/{id}/forecast` reads the points `forecast-moves` wrote for one market,
with the model's dates and the hit table of its evaluation file.

Why this method: like the moves, the forecast is derived data read straight from parquet, so the
API works, with no points, before the command has ever run. An unknown market or a missing file is
an empty answer and not an error: the page then simply shows nothing.
"""

from __future__ import annotations

import json

from fastapi import APIRouter
from pydantic import BaseModel, Field

from undercurrent import config
from undercurrent.api.db import rows
from undercurrent.api.routes import Db

router = APIRouter()


class ForecastPoint(BaseModel):
    ts: int
    p: float
    happened: bool | None  # did a move start within 6 h; None when that cannot be told


class ForecastModel(BaseModel):
    fitted_until: int
    corrected_on: tuple[int, int]
    from_ts: int = Field(serialization_alias="from")  # nothing earlier is shown


class ForecastBin(BaseModel):
    lo: float
    hi: float
    n: int
    moved: int
    share: float | None


class MarketForecast(BaseModel):
    market_id: str
    points: list[ForecastPoint]
    model: ForecastModel | None
    bins: list[ForecastBin]
    # Two facts the page must say next to the numbers.
    top_bin_sports_share: float | None
    resolution_share: float | None


def _evaluation() -> dict:
    try:
        d = json.loads(config.eval_path("move_forecast_eval").read_text())
        m, bins = d["model"], d["bins"]
        sports = next((t for t in d["topics"] if t["topic"] == "sports"), None)
        top = bins[-1]["n"]
        return {
            "model": ForecastModel(fitted_until=m["fitted_until"],
                                   corrected_on=m["corrected_on"], from_ts=m["from"]),
            "bins": [ForecastBin(**b) for b in bins],
            "top_bin_sports_share": sports["bins"][-1]["n"] / top if sports and top else None,
            "resolution_share": d.get("resolution_share"),
        }
    except (OSError, ValueError, KeyError, TypeError, IndexError):
        return {"model": None, "bins": [], "top_bin_sports_share": None, "resolution_share": None}


@router.get("/markets/{market_id}/forecast", response_model=MarketForecast)
def market_forecast(market_id: str, db: Db) -> MarketForecast:
    path = config.table_path("move_forecast")
    found = [] if not path.exists() else rows(
        db,
        "SELECT ts, p, y_any FROM read_parquet(?) WHERE market_id = ? ORDER BY ts",
        [str(path), market_id],
    )
    points = [ForecastPoint(ts=r["ts"], p=r["p"],
                            happened=None if r["y_any"] is None else bool(r["y_any"]))
              for r in found]
    return MarketForecast(market_id=market_id, points=points, **_evaluation())
