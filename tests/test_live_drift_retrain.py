"""The feature sample, the drift check and retraining, on small synthetic data. The sample built
from a warehouse plus live files must equal the one from a warehouse that holds everything."""

from __future__ import annotations

import json

import joblib
import numpy as np
import pyarrow as pa
import pyarrow.compute as pc
import pyarrow.parquet as pq
import pytest
from test_live_engine import HOUR, S, synthetic_trades, write_warehouse
from test_live_runner import chain_rows

from undercurrent import config
from undercurrent.live import drift, feature_sample, retrain
from undercurrent.live.store import Store
from undercurrent.live.types import TRADE_SCHEMA
from undercurrent.moves import run as moves_run
from undercurrent.trades import model, stages
from undercurrent.trades.core import FEATURES_B
from undercurrent.trades.stages import Splits

DAY = 86_400


def no_moves():
    moves_run._write_parquet([], moves_run.MOVE_COLUMNS, config.moves_path(), ["market_id"])


# --- the sample ----------------------------------------------------------------------------------


def sample_rows(path):
    t = pq.read_table(path)
    return t.sort_by([("market_id", "ascending"), ("block", "ascending"),
                      ("first_log", "ascending")])


def test_live_files_extend_the_warehouse_exactly(data_dir):
    write_warehouse(data_dir, synthetic_trades())
    no_moves()
    whole = sample_rows(feature_sample.build(n_buckets=2, workers=1, every_order=True,
                                             log=lambda m: None))
    assert set(whole["market_id"].to_pylist()) == {"up", "back", "wash"}  # not the Up/Down one

    write_warehouse(data_dir, [t for t in synthetic_trades() if t["timestamp"] < S])
    no_moves()
    later = [r for r in chain_rows() if r["timestamp"] >= S]
    store = Store("live", min_free_gb=0)
    store.write_trades(S, [pa.Table.from_pylist(later, schema=TRADE_SCHEMA)])
    store.close()
    files = sorted((config.live_dir() / "live" / "trades").glob("*.parquet"))
    bounds, opener = dict(config.WINDOW_BOUNDS), stages.open_reader
    joined = sample_rows(feature_sample.build(files, n_buckets=2, workers=1, every_order=True,
                                              log=lambda m: None))
    assert config.WINDOW_BOUNDS == bounds and stages.open_reader is opener  # both restored
    assert joined.num_rows == whole.num_rows
    for name in ("market_id", "block", "first_log", "usd"):
        assert joined[name].equals(whole[name]), name
    for name in FEATURES_B:
        np.testing.assert_allclose(joined[name].to_numpy(), whole[name].to_numpy(), rtol=1e-6,
                                   err_msg=name)


def test_sample_keeps_one_in_ten_and_every_positive(data_dir):
    write_warehouse(data_dir, synthetic_trades())
    no_moves()
    path = feature_sample.build(n_buckets=1, workers=1, log=lambda m: None)
    t = pq.read_table(path)
    assert t["uniform"].to_pylist() == [True] * t.num_rows  # no positives without moves
    assert feature_sample.uniform(t["block"].to_numpy(), t["first_log"].to_numpy()).all()
    again = []
    feature_sample.build(n_buckets=1, workers=1, log=again.append)
    assert again == [f"feature sample: cached {path.name}"]


# --- drift ---------------------------------------------------------------------------------------


def test_psi_is_zero_for_the_same_distribution_and_counts_undefined():
    rng = np.random.default_rng(0)
    ref = rng.normal(0, 1, 20_000).astype(np.float32)
    edges = drift.bin_edges(ref)
    base = drift.shares(ref, edges)
    assert drift.psi(base, drift.shares(rng.normal(0, 1, 20_000), edges)) < 0.01
    assert drift.psi(base, drift.shares(rng.normal(1, 1, 20_000), edges)) > 0.5
    holes = ref.copy()
    holes[:5000] = np.nan
    assert drift.psi(base, drift.shares(holes, edges)) > 0.1
    flag = np.r_[np.zeros(900), np.ones(100)]
    assert len(drift.bin_edges(flag)) == 1
    assert drift.shares(flag, drift.bin_edges(flag)).tolist() == [0.9, 0.1, 0.0]


def test_thresholds_come_from_normal_windows():
    assert drift.judge(0.3, [0.05, 0.4], 0.1) == (0.4, False)
    assert drift.judge(0.3, [0.05], 0.1) == (0.1, True)
    table = np.array([[0.05, 0.5], [0.3, 0.2], [0.05, 0.2]])
    assert drift.normal_flag_counts(table, np.array([0.1, 0.1])) == [1, 1, 0]


def features(n, rng, shift=0.0):
    out = {f: rng.normal(0, 1, n).astype(np.float32) for f in FEATURES_B}
    out["log_usd"] = (rng.normal(6, 1, n) + shift).astype(np.float32)
    return out


def tiny_models(rng, label_feature=None):
    """A TradeModels fitted on random data; `label_feature` makes Model B see that feature."""
    x = np.column_stack([v for v in features(6000, rng).values()])
    y = (rng.random(len(x)) < 0.1).astype(np.int8)
    if label_feature:
        y = (x[:, FEATURES_B.index(label_feature)] > 1).astype(np.int8)
    pipe, grid = model.fit_model_a(x[:2000], x, n_jobs=1)
    hgb, best, _ = model.fit_model_b(x[:4000], y[:4000], x[4000:], y[4000:])
    platt, iso = model.fit_calibrators(hgb.predict_proba(x[4000:])[:, 1], y[4000:])
    return model.TradeModels(iforest=pipe, ecdf=grid, hgb=hgb, platt=platt, isotonic=iso,
                             neg_keep_rate=1.0, best_iter=best, hgb_market=hgb,
                             best_iter_market=best)


def save_models(models):
    path = config.models_dir() / "trade_models.joblib"
    path.parent.mkdir(parents=True, exist_ok=True)
    joblib.dump(models, path)
    return path


def write_sample(path, ts, label, columns):
    n = len(ts)
    pq.write_table(pa.table({
        "market_id": pa.array([["up", "back", "wash"][i % 3] for i in range(n)]),
        "ts": ts, "block": ts // 2, "first_log": np.arange(n), "usd": np.exp(columns["log_usd"]),
        "label": label, **columns, "uniform": np.ones(n, bool)}), path)
    return path


@pytest.fixture
def drift_setup(data_dir, monkeypatch):
    monkeypatch.setattr(model, "MAX_ITER", 20)
    write_warehouse(data_dir, synthetic_trades())
    no_moves()
    rng = np.random.default_rng(1)
    save_models(tiny_models(rng))
    split = Splits()
    first, last = split.val_start - 20 * DAY, split.val_start + 24 * DAY
    ts = np.sort(rng.integers(first, last, 120_000))
    sample = write_sample(data_dir / "sample.parquet", ts, np.zeros(len(ts), np.int8),
                          features(len(ts), rng))

    def make_run(name, shift):
        store = Store(name, min_free_gb=0)
        store.set_state(S, 1, S + 3 * DAY, {})
        store.close()
        n = 60_000
        when = np.sort(rng.integers(last, last + 3 * DAY, n))
        record = store.dir / "record"
        record.mkdir()
        pq.write_table(pa.table({
            "market_id": pa.array([["up", "back", "wash"][i % 3] for i in range(n)]),
            "ts": when, "block": np.arange(n) * 10, "log_index": np.zeros(n, np.int64),
            "usd": np.full(n, 100.0), "score_a": np.full(n, 0.5, np.float32),
            "prob_b": np.full(n, 0.01, np.float32), **features(n, rng, shift)}),
            record / f"orders-{int(when[-1]) // HOUR * HOUR}.parquet")

    return sample, make_run


def test_drift_flags_a_shifted_feature(drift_setup):
    sample, make_run = drift_setup
    make_run("shifted", 1.5)
    out = drift.check_drift("shifted", sample=sample, log=lambda m: None)
    flagged = {m["name"] for m in out["metrics"] if m["flagged"]}
    assert "log_usd" in flagged and "vol_1h" not in flagged
    assert out["normal"]["windows"] >= 3 and out["verdict"]["metrics_checked"] == len(
        FEATURES_B) + 5  # two scores, market mix, two alert rates
    assert json.loads(drift.drift_path().read_text())["run"] == "shifted"


def test_drift_needs_recorded_orders(drift_setup):
    sample, _ = drift_setup
    Store("bare", min_free_gb=0).close()
    with pytest.raises(RuntimeError, match="no recorded orders"):
        drift.check_drift("bare", sample=sample)
    with pytest.raises(RuntimeError, match="no run has recorded orders"):
        drift.check_drift(sample=sample)


# --- retraining ----------------------------------------------------------------------------------


def test_cuts_leave_six_hour_gaps():
    c = retrain.cuts(100 * DAY, 7, 10)
    assert c["test_start"] == 100 * DAY - 6 * HOUR - 7 * DAY
    assert c["val_start"] - c["train_end"] == c["test_start"] - c["val_end"] == 6 * HOUR


def test_decision_needs_a_clear_gain():
    def comparison(low, gain):
        return {"difference": {"ci95": [low, 1.0], "relative": gain}}

    assert retrain.decide(comparison(0.01, 0.2), 500)[0]
    assert not retrain.decide(comparison(-0.01, 0.2), 500)[0]
    assert not retrain.decide(comparison(0.001, 0.02), 500)[0]
    assert not retrain.decide(comparison(0.01, 0.2), 50)[0]


def test_bootstrap_difference_of_identical_scores_is_zero():
    rng = np.random.default_rng(0)
    y = (rng.random(3000) < 0.1).astype(np.int8)
    score = rng.random(3000)
    out = retrain.bootstrap_difference(score, score, y, rng.integers(0, 50, 3000), n_boot=20)
    assert out["difference"]["pr_auc"] == 0 and out["difference"]["ci95"] == [0.0, 0.0]


@pytest.fixture
def retrain_setup(data_dir, monkeypatch):
    monkeypatch.setattr(model, "MAX_ITER", 30)
    rng = np.random.default_rng(2)
    path = save_models(tiny_models(rng))  # the current model was trained on noise
    end = Splits().test_start + 30 * DAY
    ts = np.sort(rng.integers(end - 40 * DAY, end, 40_000))
    columns = features(len(ts), rng)
    label = (columns["vol_1h"] + rng.normal(0, 0.5, len(ts)) > 1.5).astype(np.int8)
    sample = write_sample(data_dir / "sample.parquet", ts, label, columns)
    return path, sample


def versions():
    return sorted((config.models_dir() / "versions").glob("*.joblib"))


def test_retraining_dry_run_then_promotion(retrain_setup):
    path, sample = retrain_setup
    before = path.read_bytes()
    dry = retrain.retrain(dry_run=True, sample=sample, log=lambda m: None)
    assert dry["promote"] and not dry["promoted"] and path.read_bytes() == before
    assert not versions()

    real = retrain.retrain(sample=sample, log=lambda m: None)
    assert real["promoted"] and path.read_bytes() != before
    kept = config.models_dir() / real["previous_file"]
    assert kept.read_bytes() == before and len(versions()) == 2
    promoted = joblib.load(path)
    assert promoted.info["data_until"] == pc.max(pq.read_table(sample)["ts"]).as_py() - 6 * HOUR \
        - 7 * DAY - 6 * HOUR
    log = [json.loads(line) for line in retrain.log_path().read_text().splitlines()]
    assert [e["dry_run"] for e in log] == [True, False]

    # The same data again: the challenger is no better, so the model stays.
    current = path.read_bytes()
    again = retrain.retrain(sample=sample, log=lambda m: None)
    assert not again["promoted"] and path.read_bytes() == current


def test_retraining_refuses_a_test_period_the_current_model_saw(retrain_setup):
    _, sample = retrain_setup
    with pytest.raises(RuntimeError, match="current model used"):
        retrain.retrain(sample=sample, test_days=29.9, log=lambda m: None)


