"""The second recipe for the pre-move model: more inputs, smaller trees, markets weighted fairly.

What: one place that says exactly how "model v2" is made (inputs, settings, weights, how the
probability is corrected), so the notebook, the test on unseen weeks (decision 0016) and the saved
model file all use the same thing and none of them can quietly differ.

What changed against the first recipe (`trades/model.py`), and why:
* 65 inputs instead of 20. The old ones see the market's last hour. The new ones add a longer view,
  the related markets, the planned event time (`context.py`) and the wallet's own finished orders
  (`track_record.py`). This is where nearly all of the gain comes from.
* Trees with 15 leaves instead of 31. Larger ones remember single markets.
* Each order weighs 1/sqrt(orders in its market): otherwise a few giant markets are most of the
  training data.
* The average of three fits with different random seeds. The scores of single fits differ by a few
  percent for no reason; the average does not.

scikit-learn's boosting is used although XGBoost and LightGBM were tried too: all three score the
same within noise, and this one is already a dependency of the website.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path

import duckdb
import numpy as np
from sklearn.ensemble import HistGradientBoostingClassifier
from sklearn.linear_model import LogisticRegression

from undercurrent.trades import context, track_record
from undercurrent.trades.core import FEATURES_B, FEATURES_MARKET_ONLY, HORIZON_S

FEATURES_V2 = [*FEATURES_B, *context.CONTEXT, *track_record.TRACK]
# The same recipe without any detail of the order itself or of its wallet.
FEATURES_V2_MARKET = [*FEATURES_MARKET_ONLY, *context.CONTEXT]
PARAMS = {
    "max_iter": 400, "learning_rate": 0.04, "max_leaf_nodes": 15, "min_samples_leaf": 300,
    "l2_regularization": 10.0, "max_features": 0.3, "early_stopping": False,
}
SEEDS = (0, 1, 2)
WEIGHT_POWER = 0.5
MIN_MARKET_ORDERS = 50.0  # tiny markets are not weighted up any further than this


@dataclass
class Table:
    """One data folder's sampled orders with every input, as arrays sorted by time."""

    x: np.ndarray  # float32, columns = FEATURES_V2
    y: np.ndarray  # 1, 0 or -1 (undefined): a lasting move in the order's direction within 6 h
    y_any: np.ndarray  # 1 when a move of any kind and direction starts within 6 h
    y_lasting: np.ndarray  # 1 when a lasting move in either direction starts within 6 h
    ts: np.ndarray
    uniform: np.ndarray  # in the 1-in-10 sample (the other rows are extra positives)
    market: np.ndarray  # market id, string
    category: np.ndarray

    def cols(self, names: list[str]) -> np.ndarray:
        return self.x[:, [FEATURES_V2.index(c) for c in names]]


def concat(a: Table, rows_a: np.ndarray, b: Table, rows_b: np.ndarray) -> Table:
    """Chosen rows of two tables, one after the other."""
    return Table(**{k: np.concatenate([getattr(a, k)[rows_a], getattr(b, k)[rows_b]])
                    for k in a.__dataclass_fields__})


def load_table(sample: Path, moves: Path, where: str = "true", threads: int = 8) -> Table:
    """Join a feature sample with its context and track-record files and the moves list.

    `where` (SQL over the sample, `s`) loads only some of the orders, to save memory."""
    side = {k: sample.with_name(sample.name.replace("sample-", f"{k}-"))
            for k in ("context2", "record")}
    pick = [f"s.{c}" for c in FEATURES_B] + [f"c.{c}" for c in context.CONTEXT]
    pick += [f"r.{c}" for c in track_record.TRACK]
    con = duckdb.connect(config={"memory_limit": "3GB", "threads": threads})
    t = con.sql(f"""
        WITH m AS (SELECT market_id, start_ts, kind FROM '{moves}'),
        j AS (SELECT s.market_id, s.ts, s.block, s.first_log, s.label, s.uniform,
                     {", ".join(pick)}
              FROM '{sample}' s JOIN '{side["context2"]}' c USING (block, first_log)
              JOIN '{side["record"]}' r USING (block, first_log)
              WHERE {where}),
        a AS (SELECT j.*, m.start_ts - j.ts AS to_any
              FROM j ASOF LEFT JOIN m ON j.market_id = m.market_id AND j.ts < m.start_ts)
        SELECT a.*, i.start_ts - a.ts AS to_lasting
        FROM a ASOF LEFT JOIN (FROM m WHERE kind = 'information') i
          ON a.market_id = i.market_id AND a.ts < i.start_ts
        ORDER BY ts, block, first_log""").to_arrow_table()
    con.close()
    col = lambda n: t.column(n).to_numpy(zero_copy_only=False)  # noqa: E731
    x = np.empty((t.num_rows, len(FEATURES_V2)), np.float32)
    for i, name in enumerate(FEATURES_V2):
        x[:, i] = col(name)
    within = lambda n: np.nan_to_num(col(n).astype(np.float64), nan=np.inf) <= HORIZON_S  # noqa: E731
    return Table(x=x, y=col("label").astype(np.int8), y_any=within("to_any").astype(np.int8),
                 y_lasting=within("to_lasting").astype(np.int8), ts=col("ts"),
                 uniform=col("uniform").astype(bool), market=col("market_id").astype(str),
                 category=col("category").astype(np.int8))


def market_weights(market: np.ndarray, power: float = WEIGHT_POWER) -> np.ndarray:
    """1 / orders-in-the-market ** power, scaled to average 1."""
    _, inverse, n = np.unique(market, return_inverse=True, return_counts=True)
    w = np.maximum(n[inverse], MIN_MARKET_ORDERS) ** -power
    return w / w.mean()


def _log_odds(p: np.ndarray) -> np.ndarray:
    p = np.clip(p.astype(np.float64), 1e-7, 1 - 1e-7)
    return np.log(p / (1 - p))


@dataclass
class ModelV2:
    """The fitted trees of every seed, the inputs they expect and the probability correction."""

    trees: list[HistGradientBoostingClassifier]
    features: list[str]
    platt: LogisticRegression | None = None
    info: dict = field(default_factory=dict)

    def raw(self, x: np.ndarray) -> np.ndarray:
        """Score for ranking: the seeds' average, in log-odds, turned back into 0 to 1."""
        z = np.mean([_log_odds(m.predict_proba(x)[:, 1]) for m in self.trees], axis=0)
        return 1 / (1 + np.exp(-z))

    def probability(self, x: np.ndarray) -> np.ndarray:
        """Corrected probability. Needs `platt`, fitted on orders in their natural mix."""
        return self.platt.predict_proba(_log_odds(self.raw(x)).reshape(-1, 1))[:, 1]


def fit(
    x: np.ndarray, y: np.ndarray, market: np.ndarray, features: list[str],
    seeds: tuple[int, ...] = SEEDS, power: float = WEIGHT_POWER, **params,
) -> ModelV2:
    """Fit the recipe. `x` has the columns `features`."""
    w = market_weights(market, power)
    trees = [HistGradientBoostingClassifier(**{**PARAMS, "random_state": s, **params})
             .fit(x, y, sample_weight=w) for s in seeds]
    return ModelV2(trees, list(features))


def calibrate(model: ModelV2, x: np.ndarray, y: np.ndarray) -> ModelV2:
    """Fit the correction on later orders in their natural mix (the 1-in-10 part only)."""
    z = _log_odds(model.raw(x)).reshape(-1, 1)
    model.platt = LogisticRegression(alpha=1e-6, max_iter=1000).fit(z, y)
    return model
