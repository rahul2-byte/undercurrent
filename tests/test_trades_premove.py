"""The rebuilt model's order file: right orders, right probabilities, fair comparison."""

import numpy as np
import pyarrow as pa
import pyarrow.parquet as pq
import pytest
from test_trades_api import order, write_scores

from undercurrent import config
from undercurrent.trades import forecast, premove, recipe
from undercurrent.trades.core import V2_FROM_TS


@pytest.fixture
def data(tmp_path, monkeypatch):
    monkeypatch.setenv("UNDERCURRENT_DATA", str(tmp_path))


def test_the_start_is_after_everything_the_model_was_made_with():
    assert V2_FROM_TS == forecast.FROM_TS == premove.FROM_TS
    assert V2_FROM_TS >= max(forecast.CORRECTED) > forecast.FITTED_UNTIL


def test_scores_stay_with_their_orders(data, tmp_path, monkeypatch):
    """Orders are read in slices of days; every probability must land on its own order."""
    ts = V2_FROM_TS + np.array([5, 5, 86_400 * 4, 86_400 * 9])
    block, log = np.array([20, 10, 30, 40]), np.array([1, 7, 2, 3])
    sample = tmp_path / "sample-x.parquet"
    pq.write_table(pa.table({"ts": ts, "block": block, "first_log": log}), sample)

    def load(path, moves, where, threads):
        t = pq.read_table(path).to_pandas().rename_axis(None)
        lo, hi = (int(p.split()[-1]) for p in where.split(" AND "))
        t = t[(t.ts >= lo) & (t.ts < hi)].sort_values(["ts", "block", "first_log"])
        x = np.zeros((len(t), len(recipe.FEATURES_V2)), np.float32)
        x[:, 0] = t.block
        none = np.zeros(len(t))
        return recipe.Table(x, none, none, none, t.ts.to_numpy(), none, none, none)

    class Model:
        features = recipe.FEATURES_V2

        def probability(self, x):
            return x[:, 0] / 100

    monkeypatch.setattr(recipe, "load_table", load)
    got = premove.score(sample, Model(), V2_FROM_TS, V2_FROM_TS + 86_400 * 12, log=lambda m: None)
    assert dict(zip(got["block_number"].to_pylist(), got["prob"].to_pylist(), strict=True)) == \
        pytest.approx({10: 0.1, 20: 0.2, 30: 0.3, 40: 0.4})
    assert got["log_index"].to_pylist() == [7, 1, 2, 3]


def test_file_keeps_the_page_columns_and_the_old_probability(data):
    rng = np.random.default_rng(0)
    rows = []
    for i in range(400):
        y = int(rng.random() < 0.3)
        rows.append(order(f"m{i % 20}", V2_FROM_TS + 600 * i, b=float(rng.random()), label=y,
                          split="val", window="recent_2026"))
    write_scores([*rows, order("m1", V2_FROM_TS - 600, b=0.4)])
    scores = pa.table({"block_number": [r["block_number"] for r in rows],
                       "log_index": [r["log_index"] for r in rows],
                       "prob": [0.6 + 0.3 * r["label"] for r in rows]})
    out = config.table_path("premove_scores")
    assert premove.write(scores, out) == 400
    t = pq.read_table(out)
    assert set(t["split"].to_pylist()) == {"test"} and min(t["ts"].to_pylist()) >= V2_FROM_TS
    by_block = {r["block_number"]: r for r in rows}
    for r in t.select(["block_number", "prob_b", "prob_first", "taker"]).to_pylist():
        assert r["prob_first"] == pytest.approx(by_block[r["block_number"]]["prob_b"])
        assert r["prob_b"] == pytest.approx(0.6 + 0.3 * by_block[r["block_number"]]["label"])
    res = premove.evaluate(out, n_boot=20)
    assert res["scores"]["v2"]["pr_auc"] == pytest.approx(1.0)
    assert res["lead"]["original"]["ci95"][0] > 0
    assert res["alarm"]["precision"] == 1.0 and res["alarm"]["recall"] == 1.0
