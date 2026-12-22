"""The chance that a price move is coming, written out for the market page.

What: the "is a move coming?" model of decision 0016 (does a price move of any kind start in this
market within 6 hours?) is run on sampled orders that are later than everything it was fitted or
corrected on, and the probabilities are written next to what then happened.

Why this method:
* The frozen model that passed the locked test is used as it is. Nothing is fitted or chosen here,
  so the hit table is an honest forward check: fitted before 8 November 2026 18:00, corrected on
  9 to 25 November, shown from 26 November.
* A batch file, not a model inside the website: the inputs need hours of work to build, and the
  page only needs (market, time, probability). Sorted by market, one market reads fast.
* The orders are the 1-in-10 uniform sample (the only natural mix), thinned to the last one per
  market per 5 minutes: enough to draw a line, and a busy match does not swamp the hit table.

The model answers when, never which way. It is not a trading signal.
"""

from __future__ import annotations

import json
from datetime import UTC, datetime
from pathlib import Path

import duckdb
import joblib
import numpy as np
import pyarrow as pa
import pyarrow.parquet as pq
from sklearn.metrics import average_precision_score

from undercurrent import config
from undercurrent.trades import context, feature_sample, recipe
from undercurrent.trades.unseen import GAP, SPLITS

FITTED_UNTIL = SPLITS["dev_val"] - GAP  # the model saw no order after this
CORRECTED = (SPLITS["dev_val"], SPLITS["dev_test"])  # its probabilities were corrected on these
FROM_TS = SPLITS["dev_test"]  # nothing earlier is ever written
STEP_S = 300  # at most one point per market in this many seconds
N_BINS = 5
THREADS = 6
BATCH = 100_000


def points(table: recipe.Table, model: recipe.ModelV2) -> dict[str, np.ndarray]:
    """Forecast points, sorted by market and time: market, ts, p, y_any (-1 unknown), category."""
    rows = np.flatnonzero(table.uniform & (table.ts >= FROM_TS))
    # Sorted by market then time (orders of one second keep their chain order), then the last
    # order of every market and 5-minute step.
    rows = rows[np.lexsort((table.ts[rows], table.market[rows]))]
    market, step = table.market[rows], table.ts[rows] // STEP_S
    last = np.ones(len(rows), bool)
    last[:-1] = (market[1:] != market[:-1]) | (step[1:] != step[:-1])
    rows = rows[last]
    cols = [recipe.FEATURES_V2.index(c) for c in model.features]
    p = np.concatenate([model.probability(table.x[rows[i:i + BATCH]][:, cols])
                        for i in range(0, len(rows), BATCH)] or [np.empty(0)])
    # An order inside a move, or without 6 hours of data after it, has no known outcome.
    y_any = np.where(table.y[rows] < 0, -1, table.y_any[rows]).astype(np.int8)
    return {"market_id": table.market[rows], "ts": table.ts[rows].astype(np.int64), "p": p,
            "y_any": y_any, "category": table.category[rows]}


def _score(p: np.ndarray, y: np.ndarray, market: np.ndarray) -> dict:
    """The hit table and the alarm at p >= 0.5, on points whose outcome is known."""
    bins = []
    which = np.minimum((p * N_BINS).astype(int), N_BINS - 1)
    for i in range(N_BINS):
        g = which == i
        n, moved = int(g.sum()), int(y[g].sum())
        bins.append({"lo": i / N_BINS, "hi": (i + 1) / N_BINS, "n": n, "moved": moved,
                     "share": moved / n if n else None,
                     "mean_p": float(p[g].mean()) if n else None})
    flag = p >= 0.5
    hits = int((flag & (y == 1)).sum())
    return {"points": len(y), "markets": int(len(np.unique(market))),
            "base_rate": float(y.mean()) if len(y) else None,
            "precision": hits / int(flag.sum()) if flag.any() else None,
            "recall": hits / int(y.sum()) if y.sum() else None,
            "pr_auc": float(average_precision_score(y, p)) if y.sum() else None,
            "bins": bins}


def evaluate(pts: dict[str, np.ndarray]) -> dict:
    """How often a move followed, overall and by topic."""
    known = pts["y_any"] >= 0
    p, y, market, cat = (pts[k][known] for k in ("p", "y_any", "market_id", "category"))
    topics = [{"topic": name, **_score(p[cat == i], y[cat == i], market[cat == i])}
              for i, name in enumerate(context.CATEGORY_NAMES) if (cat == i).any()]
    return {"model": {"fitted_until": FITTED_UNTIL, "corrected_on": list(CORRECTED),
                      "from": FROM_TS},
            "step_seconds": STEP_S,
            "points_written": len(pts["ts"]), "points_unknown": int((~known).sum()),
            "markets_written": int(len(np.unique(pts["market_id"]))),
            **_score(p, y, market), "topics": topics}


def write(pts: dict[str, np.ndarray], path: Path) -> None:
    """Small row groups, sorted by market: a reader skips all but the one that holds its market."""
    unknown = pts["y_any"] < 0
    t = pa.table({
        "market_id": pa.array(pts["market_id"].tolist(), pa.string()),
        "ts": pa.array(pts["ts"]),
        "p": pa.array(pts["p"].astype(np.float32)),
        "y_any": pa.array(pts["y_any"], pa.int8(), mask=unknown),
    })
    path.parent.mkdir(parents=True, exist_ok=True)
    pq.write_table(t, path, row_group_size=5_000, compression="zstd")


def _resolution_share(path: Path) -> float | None:
    """Of the moves that started after FROM_TS in the forecast markets, the share that were the
    market settling. The page says so: they are the easiest ones to see coming."""
    quote = lambda p: "'" + str(p).replace("'", "''") + "'"  # noqa: E731
    con = duckdb.connect()
    moves = quote(config.table_path("moves"))
    row = con.execute(f"""
        SELECT avg((kind = 'resolution')::INT) FROM read_parquet({moves})
        WHERE start_ts >= {FROM_TS}
          AND market_id IN (SELECT market_id FROM read_parquet({quote(path)}))""").fetchone()
    con.close()
    return row[0]


def build(log=print) -> dict:
    """Run the saved model on the later orders and write the forecast and its evaluation."""
    samples = sorted(feature_sample.cache_dir().glob("sample-*.parquet"))
    if not samples:
        raise SystemExit("no feature sample: run scripts/unseen_test.py inputs first")
    model = joblib.load(config.models_dir() / "trade_models_v2.joblib")["move_coming"]
    table = recipe.load_table(samples[0], config.table_path("moves"), threads=THREADS,
                              where=f"s.uniform AND s.ts >= {FROM_TS}")
    log(f"{len(table.ts):,} sampled orders from {datetime.fromtimestamp(FROM_TS, UTC):%d %b %Y}")
    pts = points(table, model)
    out = config.table_path("move_forecast")
    write(pts, out)
    result = {"generated_at": datetime.now(UTC).isoformat(timespec="seconds"), **evaluate(pts),
              "resolution_share": _resolution_share(out)}
    config.eval_path("move_forecast_eval").parent.mkdir(parents=True, exist_ok=True)
    config.eval_path("move_forecast_eval").write_text(json.dumps(result, indent=1))
    log(f"{len(pts['ts']):,} points written to {out}")
    return result
