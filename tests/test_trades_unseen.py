"""The recipe and the unseen-weeks test, on small random tables with a planted signal."""

import re
from pathlib import Path
from types import SimpleNamespace

import joblib
import numpy as np
import pytest

from undercurrent import config
from undercurrent.trades import recipe, unseen

S = unseen.SPLITS


def _table(n: int, spans: list[tuple[int, int]], seed: int, markets: int = 40) -> recipe.Table:
    r = np.random.default_rng(seed)
    ts = np.sort(np.concatenate([r.integers(a, b, n // len(spans)) for a, b in spans]))
    n = len(ts)
    x = r.normal(size=(n, len(recipe.FEATURES_V2))).astype(np.float32)
    signal = x[:, recipe.FEATURES_V2.index("vol_24h")] + r.normal(size=n)
    y = (signal > 1.5).astype(np.int8)
    y[r.random(n) < 0.05] = -1
    return recipe.Table(
        x=x, y=y, y_any=(signal > 0.5).astype(np.int8), y_lasting=(signal > 1).astype(np.int8),
        ts=ts, uniform=r.random(n) < 0.8, market=np.char.add("m", r.integers(0, markets, n)
                                                             .astype(str)),
        category=r.integers(0, 3, n).astype(np.int8))


@pytest.fixture
def quick(monkeypatch):
    monkeypatch.setattr(recipe, "SEEDS", (0,))
    monkeypatch.setattr(recipe, "PARAMS", {**recipe.PARAMS, "max_iter": 20,
                                           "min_samples_leaf": 20})


def test_market_weights_favour_small_markets_but_not_tiny_ones():
    market = np.array(["big"] * 800 + ["mid"] * 200 + ["tiny"] * 2)
    w = recipe.market_weights(market)
    assert w.mean() == pytest.approx(1)
    assert w[800] / w[0] == pytest.approx(2)  # a quarter of the orders: twice the weight each
    assert w[-1] / w[0] == pytest.approx(4)  # counted as if it had 50 orders


def test_run_fits_on_the_past_and_reports_both_tests(monkeypatch, quick, tmp_path):
    monkeypatch.setenv("UNDERCURRENT_DATA", str(tmp_path))
    e0, e1 = config.WINDOW_BOUNDS["election_2024"]
    r0, _ = config.WINDOW_BOUNDS["recent_2026"]
    dev = _table(6000, [(e0, e1), (r0, S["dev_test"] + 10 * 86_400)], 0)
    new = _table(6000, [config.WINDOW_BOUNDS["autumn_2026"]], 1, markets=80)
    config.models_dir().mkdir(parents=True)
    joblib.dump(SimpleNamespace(best_iter=1), config.models_dir() / "trade_models.joblib")
    seen = []

    def fake_question(t_fit, fit, t_cal, cal, t_test, test, website, network, n_boot, log):
        seen.append((t_fit.ts[fit], t_cal.ts[cal], t_test.ts[test], website, network))
        return {"all": {"lead": {"original": {"ci95": [0.1, 0.2]}}}}, None

    monkeypatch.setattr(unseen, "_question", fake_question)
    out, _, timing = unseen.run(dev, new, log=lambda *_: None, n_boot=3)
    assert out["v2_is_better"] and timing.platt is not None
    assert out["frozen"]["move_coming"]["all"]["scores"]["v2"]["pr_auc"] > 0.35
    assert out["frozen"]["move_coming"]["new_markets"]["orders"] > 500
    (fit, cal, test, website, _), (fit2, cal2, test2, website2, _) = seen
    assert fit.max() < S["dev_val"] - unseen.GAP and cal.min() >= S["dev_val"]
    assert cal.max() < S["dev_test"]  # the already used test weeks are not touched
    assert test.min() >= S["unseen_from"] and website is not None
    # the forward test never sees anything later than what it predicts
    assert fit2.max() < S["forward_val"] - unseen.GAP
    assert S["forward_val"] <= cal2.min() and cal2.max() < S["forward_test"] - unseen.GAP
    assert test2.min() >= S["forward_test"] and website2 is None


def test_question_compares_every_contestant(quick):
    t = _table(5000, [(S["dev_val"] - 20 * 86_400, S["dev_val"])], 2)
    lab, mid = t.y >= 0, int(np.median(t.ts))
    fit, test = lab & (t.ts < mid), lab & (t.ts >= mid)
    net = np.random.default_rng(0).normal(size=int(test.sum()))
    out, model = unseen._question(t, fit, t, fit, t, test, None, net, 5, lambda *_: None)
    assert set(out["all"]["scores"]) == {"v2", "original", "v2_market_only", "network", "blend"}
    assert out["all"]["scores"]["v2"]["pr_auc"] > 2 * out["all"]["base_rate"]
    assert out["all"]["lead"]["original"]["ci95"][0] > 0  # the signal is in a new input
    assert out["all"]["lead"]["network"]["pr_auc"] > 0
    assert out["new_markets"] is None  # every market was in the training orders
    p = model.probability(t.x[test])
    assert abs(p.mean() - t.y[test].mean()) < 0.05  # corrected to the natural rate
    with pytest.raises(ValueError, match="scores for"):
        unseen._question(t, fit, t, fit, t, test, None, net[:-1], 5, lambda *_: None)


def test_the_network_script_uses_the_same_cut_offs():
    text = (Path(__file__).parents[1] / "scripts" / "tape_net.py").read_text()
    numbers = {int(v.replace("_", "")) for v in re.findall(r"\b1_7\d\d_\d{3}_\d{3}\b", text)}
    want = {S[k] for k in ("dev_val", "unseen_from", "forward_val", "forward_test")}
    assert numbers == want | {config.WINDOW_BOUNDS["election_2024"][1]}
