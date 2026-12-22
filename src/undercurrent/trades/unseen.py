"""The one look at the unseen weeks: every locked recipe against its rivals (decision 0016).

What: two tests of the pre-move model and of the easier "is a move coming?" question.
* `frozen`: models fitted on the original training period, scored on 4 September to 14 October
  2026, which lies before it. Nobody had looked at these weeks, but it is not a forecast.
* `forward`: the same recipes fitted on 2024 and 1 to 22 September, scored on 1 to 14 October.

Why a module of its own: the rules were fixed before any result existed. Keeping the test in code,
with nothing to choose while it runs, is what makes that checkable. The same function runs on a
stand-in split of the old data (`rehearse`), so bugs could be found without touching the new weeks.
"""

from __future__ import annotations

import time
from datetime import UTC, datetime

import joblib
import numpy as np

from undercurrent import config
from undercurrent.live.retrain import bootstrap_difference
from undercurrent.trades import context, model, recipe
from undercurrent.trades.core import FEATURES_B
from undercurrent.trades.evaluate import (
    Ranked,
    calibration_table,
    curve_metrics,
    within_group_auc,
)

DAY = 86_400
GAP = 6 * 3600
SPLITS = {
    "dev_val": 1_794_182_400, "dev_test": 1_795_651_200,  # the original cut-offs
    "unseen_from": config._unix("2026-09-04"),  # wallet inputs are blank for three days
    "forward_val": config._unix("2026-09-23"), "forward_test": config._unix("2026-10-01"),
}
N_BOOT = 400
MIN_POSITIVES = 60


def _day(ts: int) -> str:
    return datetime.fromtimestamp(int(ts), UTC).strftime("%Y-%m-%d")


def _best_f1(p: np.ndarray, y: np.ndarray) -> float:
    """The cut-off with the best F1 (chosen on calibration orders, used unchanged on the test)."""
    order = np.argsort(-p, kind="stable")
    tp = np.cumsum(y[order])
    f1 = 2 * tp / (np.arange(1, len(y) + 1) + y.sum())
    return float(p[order][int(np.argmax(f1))])


def _at(p: np.ndarray, y: np.ndarray, cut: float) -> dict:
    flag = p >= cut
    tp = int((flag & (y == 1)).sum())
    fp, fn = int(flag.sum()) - tp, int(y.sum()) - tp
    return {"cut": cut, "precision": tp / max(tp + fp, 1), "recall": tp / max(tp + fn, 1),
            "f1": 2 * tp / max(2 * tp + fp + fn, 1), "accuracy": 1 - (fp + fn) / len(y),
            "flagged_share": float(flag.mean())}


def compare(scores: dict[str, np.ndarray], y: np.ndarray, market: np.ndarray, ours: str,
            n_boot: int = N_BOOT) -> dict:
    """Every score on the same orders, and the lead of `ours` over each, resampling markets."""
    market = np.unique(market, return_inverse=True)[1]  # codes: faster than text to group by
    out: dict = {"orders": len(y), "positives": int(y.sum()), "base_rate": float(y.mean()),
                 "markets": int(len(np.unique(market))), "scores": {}, "lead": {}}
    for name, p in scores.items():
        m = curve_metrics(Ranked.from_scores(p), y)
        top = p >= np.quantile(p, 0.99)
        auc = within_group_auc(p, y, market)
        out["scores"][name] = {**{k: float(m[k]) for k in ("pr_auc", "roc_auc")},
                               "precision_top_1pct": float(y[top].mean()),
                               "within_market_auc": auc}
    for name, p in scores.items():
        if name == ours:
            continue
        d = bootstrap_difference(p, scores[ours], y, market, n_boot)
        out["lead"][name] = d["difference"]
        out["scores"][name]["pr_auc_ci95"] = d["current"]["pr_auc_ci95"]
        out["scores"][ours]["pr_auc_ci95"] = d["challenger"]["pr_auc_ci95"]
    return out


def _part(scores: dict, y: np.ndarray, market: np.ndarray, rows: np.ndarray,
          n_boot: int) -> dict | None:
    """The same comparison on some of the orders, or None when they hold too few positives."""
    if y[rows].sum() < MIN_POSITIVES:
        return None
    return compare({k: v[rows] for k, v in scores.items()}, y[rows], market[rows], "v2", n_boot)


def _question(t_fit: recipe.Table, fit: np.ndarray, t_cal: recipe.Table, cal: np.ndarray,
              t_test: recipe.Table, test: np.ndarray, website: model.TradeModels | None,
              network: np.ndarray | None, n_boot: int, log) -> tuple[dict, recipe.ModelV2]:
    """Fit all recipes on `fit`, correct probabilities on `cal`, compare on `test`."""
    y_fit, y_cal, y = t_fit.y[fit], t_cal.y[cal], t_test.y[test]
    t0 = time.time()
    v2 = recipe.fit(t_fit.x[fit], y_fit, t_fit.market[fit], recipe.FEATURES_V2)
    recipe.calibrate(v2, t_cal.x[cal], y_cal)
    mk_cols = recipe.FEATURES_V2_MARKET
    only_market = recipe.fit(t_fit.cols(mk_cols)[fit], y_fit, t_fit.market[fit], mk_cols)
    old_fit, old_cal, old_test = (t.cols(FEATURES_B)[r] for t, r in
                                  ((t_fit, fit), (t_cal, cal), (t_test, test)))
    if website is None:  # the first recipe, refitted: trees chosen on the calibration period
        hgb, best, _ = model.fit_model_b(old_fit, y_fit, old_cal, y_cal)
        original = hgb.predict_proba(old_test)[:, 1]
    else:
        best, original = website.best_iter, website.raw_b(old_test)
    scores = {"v2": v2.raw(t_test.x[test]), "original": original,
              "v2_market_only": only_market.raw(t_test.cols(mk_cols)[test])}
    if network is not None:  # log-odds from scripts/tape_net.py, on the same orders
        if len(network) != len(y):
            raise ValueError(f"network has {len(network)} scores for {len(y)} orders")
        scores["network"] = network
        scores["blend"] = (np.log(scores["v2"] / (1 - scores["v2"])) + network) / 2
    market = t_test.market[test]
    known = np.isin(market, np.unique(t_fit.market[fit]))
    out = {"fit_orders": int(fit.sum()), "fit_positives": int(y_fit.sum()),
           "fit_markets": int(len(np.unique(t_fit.market[fit]))), "original_trees": int(best),
           "calibration_orders": int(cal.sum()),
           "from": _day(t_test.ts[test].min()), "to": _day(t_test.ts[test].max()),
           "all": compare(scores, y, market, "v2", n_boot),
           "new_markets": _part(scores, y, market, ~known, n_boot)}
    log(f"  order model fitted and compared in {time.time() - t0:.0f} s")
    prob_cal, prob = v2.probability(t_cal.x[cal]), v2.probability(t_test.x[test])
    out["v2_alarm"] = _at(prob, y, _best_f1(prob_cal, y_cal))
    out["calibration"] = calibration_table(prob, y)
    out["groups"] = []
    for code, name in enumerate(context.CATEGORY_NAMES):
        g = t_test.category[test] == code
        if y[g].sum() >= MIN_POSITIVES:
            out["groups"].append({
                "group": name, "orders": int(g.sum()), "base_rate": float(y[g].mean()),
                **{k: float(curve_metrics(Ranked.from_scores(p[g]), y[g])["pr_auc"])
                   for k, p in scores.items()}})
    week = (t_test.ts[test] - t_test.ts[test].min()) // (7 * DAY)
    out["weeks"] = [{"from": _day(t_test.ts[test][week == w].min()),
                     "base_rate": float(y[week == w].mean()), "orders": int((week == w).sum()),
                     **{k: float(curve_metrics(Ranked.from_scores(p[week == w]), y[week == w])
                                 ["pr_auc"]) for k, p in scores.items()}}
                    for w in np.unique(week) if y[week == w].sum() >= MIN_POSITIVES]
    return out, v2


def _timing(t_fit, fit, t_cal, cal, t_test, test, n_boot: int, log) -> tuple[dict, recipe.ModelV2]:
    """The easier question: does a move of any kind start in this market within 6 hours?"""
    fit = fit & t_fit.uniform  # the extra positives of the other question would skew this one
    y_fit, y_cal, y = t_fit.y_any[fit], t_cal.y_any[cal], t_test.y_any[test]
    t0 = time.time()
    names = recipe.FEATURES_V2
    v2 = recipe.fit(t_fit.x[fit], y_fit, t_fit.market[fit], names)
    recipe.calibrate(v2, t_cal.x[cal], y_cal)
    old = recipe.fit(t_fit.cols(FEATURES_B)[fit], y_fit, t_fit.market[fit], FEATURES_B)
    scores = {"v2": v2.raw(t_test.x[test]),
              "original_inputs": old.raw(t_test.cols(FEATURES_B)[test]),
              "busy_rule": t_test.cols(["log_orders_1h"])[test][:, 0].astype(np.float64)}
    prob_cal, prob = v2.probability(t_cal.x[cal]), v2.probability(t_test.x[test])
    market = t_test.market[test]
    known = np.isin(market, np.unique(t_fit.market[fit]))
    out = {"all": compare(scores, y, market, "v2", n_boot),
           "new_markets": _part(scores, y, market, ~known, n_boot),
           "v2_alarm": _at(prob, y, _best_f1(prob_cal, y_cal)),
           "calibration": calibration_table(prob, y)}
    log(f"  timing question fitted and compared in {time.time() - t0:.0f} s")
    return out, v2


def _both(t_fit, fit, t_cal, cal, t_test, test, website, network, n_boot, log):
    a, m_order = _question(t_fit, fit, t_cal, cal, t_test, test, website, network, n_boot, log)
    b, m_time = _timing(t_fit, fit, t_cal, cal, t_test, test, n_boot, log)
    a["move_coming"] = b
    return a, m_order, m_time


def rehearse(dev: recipe.Table, log=print, n_boot: int = 50) -> dict:
    """The same code on old data only (fit before 30 October, test on 9 to 25 November)."""
    s, lab = SPLITS, dev.y >= 0
    first = s["dev_val"] - 9 * DAY
    fit = lab & (dev.ts < first - GAP)
    cal = lab & dev.uniform & (dev.ts >= first) & (dev.ts < s["dev_val"] - GAP)
    test = lab & dev.uniform & (dev.ts >= s["dev_val"]) & (dev.ts < s["dev_test"] - GAP)
    return _both(dev, fit, dev, cal, dev, test, None, None, n_boot, log)[0]


def run(
    dev: recipe.Table, new: recipe.Table, network: dict[str, np.ndarray] | None = None,
    log=print, n_boot: int = N_BOOT,
) -> tuple[dict, recipe.ModelV2, recipe.ModelV2]:
    """Both tests on the unseen window: the results, and the two frozen models that were tested."""
    s, lab, lab_new = SPLITS, dev.y >= 0, new.y >= 0
    network = network or {}
    website = joblib.load(config.models_dir() / "trade_models.joblib")
    log("frozen test")
    fit = lab & (dev.ts < s["dev_val"] - GAP)
    cal = lab & dev.uniform & (dev.ts >= s["dev_val"]) & (dev.ts < s["dev_test"] - GAP)
    test = lab_new & new.uniform & (new.ts >= s["unseen_from"])
    frozen, m_order, m_time = _both(dev, fit, dev, cal, new, test, website,
                                    network.get("frozen"), n_boot, log)

    log("forward test")
    old = lab & (dev.ts < config.WINDOW_BOUNDS["election_2024"][1])
    past = lab_new & (new.ts < s["forward_val"] - GAP)
    both = recipe.concat(dev, old, new, past)
    cal = (lab_new & new.uniform & (new.ts >= s["forward_val"])
           & (new.ts < s["forward_test"] - GAP))
    test = lab_new & new.uniform & (new.ts >= s["forward_test"])
    forward, _, _ = _both(both, np.ones(len(both.y), bool), new, cal, new, test, None,
                          network.get("forward"), n_boot, log)

    gain = [r["all"]["lead"]["original"]["ci95"][0] for r in (frozen, forward)]
    return {"generated_at": datetime.now(UTC).isoformat(timespec="seconds"),
            "rules": "docs/decisions/0016-an-untouched-test.md",
            "window": "autumn_2026", "bootstrap": n_boot,
            "recipe": {"inputs": len(recipe.FEATURES_V2), "settings": recipe.PARAMS,
                       "seeds": list(recipe.SEEDS), "weight_power": recipe.WEIGHT_POWER},
            "frozen": frozen, "forward": forward,
            "v2_is_better": bool(min(gain) > 0)}, m_order, m_time
