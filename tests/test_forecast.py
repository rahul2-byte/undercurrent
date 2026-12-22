"""The move forecast: what gets written (only later orders, thinned) and what the API serves.
Tiny tables built here, a stand-in model, and no real data."""

from __future__ import annotations

import json

import numpy as np
import pyarrow.parquet as pq

from undercurrent import config
from undercurrent.trades import forecast, recipe

T0 = forecast.FROM_TS


class Fake:
    """A "model" whose probability is the first input, so the expected values are known."""

    features = [recipe.FEATURES_V2[0]]

    def probability(self, x):
        return x[:, 0].astype(np.float64)


def table(rows):
    """rows: (market, ts, p, label, y_any, uniform, category)"""
    market, ts, p, y, y_any, uniform, cat = zip(*rows, strict=True)
    x = np.zeros((len(rows), len(recipe.FEATURES_V2)), np.float32)
    x[:, 0] = p
    return recipe.Table(
        x=x, y=np.array(y, np.int8), y_any=np.array(y_any, np.int8),
        y_lasting=np.zeros(len(rows), np.int8), ts=np.array(ts, np.int64),
        uniform=np.array(uniform), market=np.array(market), category=np.array(cat, np.int8))


ROWS = [
    ("m1", T0 - 1, 0.9, 0, 1, True, 0),  # inside the correction period: never written
    ("m1", forecast.CORRECTED[0], 0.9, 0, 1, True, 0),
    ("m2", T0 + 10, 0.7, 0, 0, True, 2),
    ("m1", T0 + 10, 0.1, 0, 0, True, 0),  # same 5 minutes as the next: only the last stays
    ("m1", T0 + 20, 0.9, 0, 1, True, 0),
    ("m1", T0 + 700, 0.3, -1, 1, True, 0),  # outcome unknown
    ("m1", T0 + 1300, 0.6, 0, 0, False, 0),  # an extra positive, not in the natural mix
]


def test_only_later_orders_thinned_and_sorted():
    pts = forecast.points(table(ROWS), Fake())
    assert pts["ts"].min() >= forecast.FROM_TS > forecast.CORRECTED[0] > forecast.FITTED_UNTIL
    assert pts["market_id"].tolist() == ["m1", "m1", "m2"]
    assert (pts["ts"] - T0).tolist() == [20, 700, 10]
    np.testing.assert_allclose(pts["p"], [0.9, 0.3, 0.7], rtol=1e-6)
    assert pts["y_any"].tolist() == [1, -1, 0]


def test_hit_table_counts_known_outcomes_only():
    res = forecast.evaluate(forecast.points(table(ROWS), Fake()))
    assert res["points_written"] == 3 and res["points_unknown"] == 1
    assert res["points"] == 2 and res["markets"] == 2 and res["markets_written"] == 2
    top, seventy = res["bins"][4], res["bins"][3]
    assert (top["n"], top["moved"], top["share"]) == (1, 1, 1.0)
    assert (seventy["n"], seventy["moved"]) == (1, 0)
    assert res["precision"] == 0.5 and res["recall"] == 1.0
    assert [t["topic"] for t in res["topics"]] == ["sports", "politics"]


def test_api_is_empty_without_the_files(client):
    for market in ("m1", "nope"):
        r = client.get(f"/api/markets/{market}/forecast")
        assert r.status_code == 200
        assert r.json()["points"] == [] and r.json()["model"] is None and r.json()["bins"] == []


def test_api_serves_one_market(client):
    pts = forecast.points(table(ROWS), Fake())
    forecast.write(pts, config.table_path("move_forecast"))
    assert pq.read_table(config.table_path("move_forecast")).column("y_any").null_count == 1
    config.eval_path("move_forecast_eval").parent.mkdir(parents=True, exist_ok=True)
    config.eval_path("move_forecast_eval").write_text(json.dumps(forecast.evaluate(pts)))

    r = client.get("/api/markets/m1/forecast").json()
    assert [(q["ts"] - T0, q["happened"]) for q in r["points"]] == [(20, True), (700, None)]
    assert min(q["ts"] for q in r["points"]) >= r["model"]["from"] == r["model"]["corrected_on"][1]
    assert r["model"]["fitted_until"] == forecast.FITTED_UNTIL
    assert len(r["bins"]) == 5 and r["top_bin_sports_share"] == 1.0
    assert client.get("/api/markets/nope/forecast").json()["points"] == []
