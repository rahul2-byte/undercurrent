"""The trade anomaly model, part 3: Model A (how unusual) and Model B (looks like pre-move flow).

What: two small scikit-learn models on the same order features.
* Model A, Isolation Forest, unsupervised. Fitted on a sample of *training-period* orders, it gives
  every order an anomaly score; we turn the score into a percentile against the training sample
  (a monotone transform, so rankings are unchanged, but "99.9th percentile" is readable).
* Model B, HistGradientBoostingClassifier, weakly supervised on the label "an information move in
  the same direction started within 6 h". Its probability is calibrated on the validation period.

Why these two: nobody labelled which Polymarket orders are "suspicious", so there is no ground
truth. Model A needs none: it says *unusual*, which is not the same as *informative*. Model B uses
a proxy label (move detector output) and says *looks like flow that came before a real move*,
at the price of inheriting the label's weaknesses (docs/methods/trade-anomaly.md). A small
gradient-boosted tree model is the right size for ~20 tabular features and 10^7 rows: it handles
NaN (blank wallet history), needs no scaling and is fast to score.

Honesty rules enforced here: fit on the train split only; pick the number of trees on the
validation split; calibrate on the validation split; never touch the test split.
"""

from __future__ import annotations

from dataclasses import dataclass, field

import numpy as np
from sklearn.ensemble import HistGradientBoostingClassifier, IsolationForest
from sklearn.impute import SimpleImputer
from sklearn.isotonic import IsotonicRegression
from sklearn.linear_model import LogisticRegression
from sklearn.pipeline import Pipeline
from sklearn.preprocessing import StandardScaler

from undercurrent.trades.core import FEATURES_A, FEATURES_B, FEATURES_MARKET_ONLY
from undercurrent.trades.evaluate import Ranked, curve_metrics

N_A = len(FEATURES_A)  # Model A uses the first N_A columns of the B feature matrix
MARKET_COLS = [FEATURES_B.index(c) for c in FEATURES_MARKET_ONLY]

IF_PARAMS = {"n_estimators": 100, "max_samples": 256, "random_state": 0}
HGB_PARAMS = {
    "learning_rate": 0.08, "max_leaf_nodes": 31, "min_samples_leaf": 200,
    "l2_regularization": 1.0, "random_state": 0, "early_stopping": False,
}
MAX_ITER = 400


def _logit(p: np.ndarray) -> np.ndarray:
    p = np.clip(p, 1e-7, 1 - 1e-7)
    return np.log(p / (1 - p))


@dataclass
class TradeModels:
    """Everything needed to score new orders; saved with joblib."""

    iforest: Pipeline
    ecdf: np.ndarray  # sorted raw anomaly scores of a held-out training sample
    hgb: HistGradientBoostingClassifier
    platt: LogisticRegression
    isotonic: IsotonicRegression
    neg_keep_rate: float  # share of negative training rows kept (prior-shift correction)
    best_iter: int
    hgb_market: HistGradientBoostingClassifier | None = None  # ablation: market-state features only
    best_iter_market: int = 0
    features_a: list[str] = field(default_factory=lambda: list(FEATURES_A))
    features_b: list[str] = field(default_factory=lambda: list(FEATURES_B))
    info: dict = field(default_factory=dict)

    def score_a(self, x: np.ndarray) -> np.ndarray:
        """Percentile (0-1) of the order's anomaly score among training-period orders."""
        raw = -self.iforest.score_samples(x[:, :N_A])  # higher = more unusual
        return (np.searchsorted(self.ecdf, raw, side="right") / len(self.ecdf)).astype(np.float32)

    def raw_b(self, x: np.ndarray) -> np.ndarray:
        return self.hgb.predict_proba(x)[:, 1].astype(np.float32)

    def raw_market(self, x: np.ndarray) -> np.ndarray:
        return self.hgb_market.predict_proba(x[:, MARKET_COLS])[:, 1].astype(np.float32)

    def calibrate(self, raw: np.ndarray, method: str = "platt") -> np.ndarray:
        if method == "isotonic":
            return self.isotonic.predict(raw).astype(np.float32)
        z = _logit(raw.astype(np.float64)).reshape(-1, 1)
        return self.platt.predict_proba(z)[:, 1].astype(np.float32)

    def set_threads(self, n: int) -> None:
        self.iforest.set_params(iso__n_jobs=n)


def fit_model_a(
    x_fit: np.ndarray, x_ecdf: np.ndarray, n_jobs: int = 4
) -> tuple[Pipeline, np.ndarray]:
    """Isolation Forest on standardised features (median-imputed where undefined).

    Standardising does not change an Isolation Forest (its splits are per-feature thresholds, so
    any monotone rescaling gives the same trees) but it is cheap and makes the pipeline easy to
    explain and to swap for a distance-based detector. The score percentile is measured against a
    *different* training sample than the one the trees were fitted on, so it is not optimistic.
    """
    pipe = Pipeline([
        ("impute", SimpleImputer(strategy="median", keep_empty_features=True)),
        ("scale", StandardScaler()),
        ("iso", IsolationForest(n_jobs=n_jobs, **IF_PARAMS)),
    ])
    pipe.fit(x_fit[:, :N_A])
    grid = np.sort(-pipe.score_samples(x_ecdf[:, :N_A]))
    return pipe, grid


def fit_model_b(
    x_train: np.ndarray, y_train: np.ndarray, x_val: np.ndarray, y_val: np.ndarray,
    every: int = 5,
) -> tuple[HistGradientBoostingClassifier, int, dict]:
    """Gradient boosting with the number of trees chosen on the validation split.

    The number of trees is the one with the best validation PR-AUC (average precision, smoothed
    over three neighbouring checkpoints), not the best log-loss. With a rare, weak label, log-loss
    is won by the constant base rate (one tree), which would give a useless ranking; the task is
    ranking, so the ranking metric picks the stopping point. The training sample keeps every
    positive and only a share of the negatives; ranking metrics do not care, and calibration is a
    separate step fitted on the unbiased validation sample.
    """
    hgb = HistGradientBoostingClassifier(max_iter=MAX_ITER, **HGB_PARAMS)
    hgb.fit(x_train, y_train)
    marks, aps = [], []
    for i, p in enumerate(hgb.staged_predict_proba(x_val), 1):
        if i % every == 0 or i == MAX_ITER:
            marks.append(i)
            aps.append(curve_metrics(Ranked.from_scores(p[:, 1]), y_val)["pr_auc"])
    aps_a = np.array(aps)
    smooth = np.convolve(np.pad(aps_a, 1, mode="edge"), np.ones(3) / 3, mode="valid")
    best = int(marks[int(np.argmax(smooth))])
    if best < MAX_ITER:
        hgb = HistGradientBoostingClassifier(max_iter=best, **HGB_PARAMS)
        hgb.fit(x_train, y_train)
    by_iter = {str(m): round(float(a), 5) for m, a in zip(marks, aps, strict=True)}
    return hgb, best, {"val_pr_auc_by_iter": by_iter, "val_pr_auc_best": float(aps_a.max())}


def fit_calibrators(
    raw_val: np.ndarray, y_val: np.ndarray
) -> tuple[LogisticRegression, IsotonicRegression]:
    """Platt scaling (a logistic fit on the log-odds, strictly monotone so no ties in the ranking)
    and isotonic regression (more flexible, piecewise constant). Both fitted on validation."""
    z = _logit(raw_val.astype(np.float64)).reshape(-1, 1)
    platt = LogisticRegression(alpha=1e-6, max_iter=1000).fit(z, y_val)
    iso = IsotonicRegression(y_min=0.0, y_max=1.0, out_of_bounds="clip").fit(raw_val, y_val)
    return platt, iso
