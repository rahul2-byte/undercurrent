"""Retrain the pre-move classifier on newer data and keep the old one unless the new one is
clearly better: `retrain-trades`.

What: builds order features and labels with the batch code (`feature_sample`), trains a
challenger with the batch recipe (`trades.model`) on everything before a cut-off, and compares
it with the current model on a later period neither has seen, with a 6-hour gap before each cut
and a market-level bootstrap on the difference. Every run is logged to
derived/models/retrain_log.jsonl; model files are versioned and the old one is kept.

Why this way: newer data is not a reason to switch, a measured gain is. The bootstrap is paired
(both models on the same resampled markets), so the interval is of the difference itself, and
the bar is that its lower end is above zero and the gain is at least 5%. Only the supervised
model is retrained: the unusual score has no target, so nothing could show that a refitted one
is better, and the live alert threshold depends on it staying put.
"""

from __future__ import annotations

import json
import shutil
import time
from datetime import UTC, datetime
from pathlib import Path

import joblib
import numpy as np
import pyarrow.parquet as pq

from undercurrent import config
from undercurrent.live import feature_sample, runner
from undercurrent.trades import model
from undercurrent.trades.core import FEATURES_B, HORIZON_S
from undercurrent.trades.evaluate import Ranked, curve_metrics
from undercurrent.trades.stages import Splits

DAY = 86_400
EMBARGO_S = Splits().embargo_s
MIN_GAIN = 0.05  # relative PR-AUC
MIN_TEST_POSITIVES = 200
N_BOOT = 200
SEED = 20261219


def log_path() -> Path:
    return config.models_dir() / "retrain_log.jsonl"


def cuts(data_end: int, test_days: float, val_days: float) -> dict:
    """Period boundaries. The last `HORIZON_S` of the data has no label yet."""
    test_start = int(data_end - HORIZON_S - test_days * DAY)
    val_start = int(test_start - val_days * DAY)
    return {"train_end": val_start - EMBARGO_S, "val_start": val_start,
            "val_end": test_start - EMBARGO_S, "test_start": test_start, "data_end": int(data_end)}


def seen_until(models: model.TradeModels) -> int:
    """The newest data the current model used. The batch job's models carry no date: theirs is
    the end of its validation period."""
    return int(models.info.get("data_until") or Splits().test_start - EMBARGO_S)


def bootstrap_difference(
    old: np.ndarray, new: np.ndarray, y: np.ndarray, group: np.ndarray, n_boot: int = N_BOOT,
) -> dict:
    """PR-AUC of both and of their difference, resampling markets (the same draws for both)."""
    codes, inverse = np.unique(group, return_inverse=True)
    rng = np.random.default_rng(SEED)
    ranked = {"current": Ranked.from_scores(old), "challenger": Ranked.from_scores(new)}
    point = {k: curve_metrics(r, y) for k, r in ranked.items()}
    reps: dict[str, list[float]] = {k: [] for k in ranked}
    for _ in range(n_boot):
        counts = np.bincount(rng.integers(0, len(codes), len(codes)), minlength=len(codes))
        w = counts[inverse].astype(np.float64)
        for k, r in ranked.items():
            reps[k].append(curve_metrics(r, y, w)["pr_auc"])
    a, b = np.array(reps["current"]), np.array(reps["challenger"])
    interval = lambda v: [float(np.nanpercentile(v, q)) for q in (2.5, 97.5)]  # noqa: E731
    out = {k: {"pr_auc": point[k]["pr_auc"], "pr_auc_ci95": interval(np.array(reps[k])),
               "roc_auc": point[k]["roc_auc"]} for k in ranked}
    diff = point["challenger"]["pr_auc"] - point["current"]["pr_auc"]
    out["difference"] = {"pr_auc": diff, "ci95": interval(b - a),
                         "relative": diff / max(point["current"]["pr_auc"], 1e-12)}
    return out


def decide(comparison: dict, positives: int) -> tuple[bool, str]:
    low = comparison["difference"]["ci95"][0]
    gain = comparison["difference"]["relative"]
    if positives < MIN_TEST_POSITIVES:
        return False, f"only {positives} positive test orders; {MIN_TEST_POSITIVES} are needed"
    if low <= 0:
        return False, "the interval of the PR-AUC difference includes zero or is below it"
    if gain < MIN_GAIN:
        return False, f"the gain of {gain:.1%} is under the {MIN_GAIN:.0%} bar"
    return True, f"PR-AUC up {gain:.1%} with the whole interval above zero"


def _live_files(run: str) -> list[Path]:
    files = sorted((runner.run_dir(run) / "trades").glob("*.parquet"))
    if not files:
        raise RuntimeError(f"run '{run}' has no trade files")
    return files


def retrain(
    *, dry_run: bool = False, live_run: str | None = None, test_days: float = 7,
    val_days: float = 10, buckets: int = feature_sample.N_BUCKETS, sample: Path | None = None,
    log=print,
) -> dict:
    t0 = time.time()
    path = config.models_dir() / "trade_models.joblib"
    if not path.exists():
        raise RuntimeError(f"{path} not found. Run `uv run undercurrent score-trades` first.")
    current: model.TradeModels = joblib.load(path)
    current.set_threads(2)
    if sample is None:
        sample = feature_sample.build(_live_files(live_run) if live_run else None,
                                      n_buckets=buckets, log=log)
    t = pq.read_table(sample, columns=["market_id", "ts", "label", "uniform", *FEATURES_B])
    ts, label = t["ts"].to_numpy(), t["label"].to_numpy()
    uniform = t["uniform"].to_numpy(zero_copy_only=False)
    c = cuts(int(ts.max()), test_days, val_days)
    seen = seen_until(current)
    if c["test_start"] - EMBARGO_S < seen:
        raise RuntimeError(
            f"the test period would start {_utc(c['test_start'])}, within 6 h of data the current "
            f"model used (up to {_utc(seen)}). Use a shorter --test-days or newer data.")

    train = (ts < c["train_end"]) & (label >= 0)
    val = np.flatnonzero((ts >= c["val_start"]) & (ts < c["val_end"]) & (label >= 0) & uniform)
    test = np.flatnonzero((ts >= c["test_start"]) & (label >= 0) & uniform)
    positives = np.flatnonzero(train & (label == 1))
    negatives = np.flatnonzero(train & (label == 0) & uniform)  # one in ten, as the batch job
    fit = np.sort(np.concatenate([positives, negatives]))
    x = np.column_stack([t[f].to_numpy(zero_copy_only=False).astype(np.float32)
                         for f in FEATURES_B])
    log(f"train {len(fit):,} ({len(positives):,} positive) before {_utc(c['train_end'])}; "
        f"validation {len(val):,}; test {len(test):,} ({int(label[test].sum()):,} positive) "
        f"from {_utc(c['test_start'])}")
    if len(positives) < 100 or label[val].sum() < 20 or not len(test):
        raise RuntimeError("too few positive orders to train and calibrate a challenger")

    hgb, best, info = model.fit_model_b(x[fit], label[fit].astype(np.int8), x[val],
                                        label[val].astype(np.int8))
    mc = model.MARKET_COLS
    market, best_market, _ = model.fit_model_b(x[fit][:, mc], label[fit].astype(np.int8),
                                               x[val][:, mc], label[val].astype(np.int8))
    platt, isotonic = model.fit_calibrators(hgb.predict_proba(x[val])[:, 1], label[val])
    challenger = model.TradeModels(
        iforest=current.iforest, ecdf=current.ecdf, hgb=hgb, platt=platt, isotonic=isotonic,
        neg_keep_rate=1 / runner.RECORD_EVERY, best_iter=best, hgb_market=market,
        best_iter_market=best_market,
        info={**info, "data_until": c["val_end"], "model_a": "kept from the previous model",
              "platt_coef": float(platt.coef_[0, 0]),
              "platt_intercept": float(platt.intercept_[0])})
    log(f"challenger fitted: {best} trees; comparing on the test period")

    y = label[test].astype(np.int8)
    markets = t["market_id"].take(test).to_numpy(zero_copy_only=False).astype(str)
    raw_old, raw_new = current.raw_b(x[test]), challenger.raw_b(x[test])
    comparison = bootstrap_difference(raw_old, raw_new, y, markets)
    baseline = curve_metrics(Ranked.from_scores(challenger.raw_market(x[test])), y)
    for name, raw, m in (("current", raw_old, current), ("challenger", raw_new, challenger)):
        comparison[name]["brier"] = float(np.mean((m.calibrate(raw) - y) ** 2))
    promote, why = decide(comparison, int(y.sum()))

    stamp = datetime.now(UTC).strftime("%Y%m%dT%H%M%SZ")
    entry = {
        "at": datetime.now(UTC).isoformat(timespec="seconds"), "dry_run": dry_run,
        "live_run": live_run, "cuts": {k: _utc(v) for k, v in c.items()},
        "current_data_until": _utc(seen), "train_rows": int(len(fit)),
        "train_positives": int(len(positives)), "val_rows": int(len(val)),
        "test_rows": int(len(test)), "test_positives": int(y.sum()),
        "test_base_rate": float(y.mean()), "test_markets": int(len(np.unique(markets))),
        "comparison": comparison, "market_state_only_pr_auc": baseline["pr_auc"],
        "best_iter": best, "promote": promote, "reason": why, "promoted": False,
        "seconds": round(time.time() - t0),
    }
    if not dry_run:
        versions = config.models_dir() / "versions"
        versions.mkdir(parents=True, exist_ok=True)
        new = versions / f"trade_models_{stamp}.joblib"
        joblib.dump(challenger, new)
        entry["challenger_file"] = str(new.relative_to(config.models_dir()))
        if promote:
            kept = versions / f"trade_models_{stamp}_replaced.joblib"
            shutil.copy2(path, kept)
            tmp = path.with_suffix(".joblib.tmp")
            shutil.copy2(new, tmp)
            tmp.replace(path)
            entry.update(promoted=True, previous_file=str(kept.relative_to(config.models_dir())))
    log_path().parent.mkdir(parents=True, exist_ok=True)
    with open(log_path(), "a") as f:
        f.write(json.dumps(entry) + "\n")
    d = comparison["difference"]
    log(f"test PR-AUC: current {comparison['current']['pr_auc']:.4f}, challenger "
        f"{comparison['challenger']['pr_auc']:.4f} (difference {d['pr_auc']:+.4f}, 95% "
        f"{d['ci95'][0]:+.4f} to {d['ci95'][1]:+.4f}); market-state-only "
        f"{baseline['pr_auc']:.4f}; base rate {y.mean():.4f}")
    log(f"{'promote' if promote else 'keep the current model'}: {why}"
        f"{' (dry run: nothing written)' if dry_run else ''}")
    return entry


def _utc(ts: int) -> str:
    return datetime.fromtimestamp(int(ts), UTC).strftime("%Y-%m-%d %H:%M")
