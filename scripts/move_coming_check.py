"""What does the "a move is coming" model really know? A check made AFTER the unseen test.

  uv run scripts/move_coming_check.py             writes derived/eval/move_coming_check.json
  uv run scripts/move_coming_check.py snapshot    adds both tests without any snapshot input

The locked test (decision 0016) gave this model a very high score. Over half of the moves it is
asked about are a market ending, and an ending is often on a timetable. So this script asks three
questions on the same orders: how far does the timetable alone get, does the model still work
without it, and how well are the moves found that are not the market ending? It looks at the unseen
weeks a second time, so its numbers describe the model; they did not choose anything.

The planned end comes from a later snapshot of the market list, and although it is only used when it
fits the date in the market's name, a rescheduled match could still leak. So the main order question
is also repeated without it. The `snapshot` step goes further, after a reviewer asked: it leaves out
the planned end and `neg_risk` (both read from that later list) and repeats the frozen and the
forward test of the order model and of the forecast.
"""

from __future__ import annotations

import json
import os
import sys
from datetime import UTC, datetime
from pathlib import Path

import duckdb
import joblib
import numpy as np

from undercurrent import config
from undercurrent.live import feature_sample
from undercurrent.trades import recipe, unseen
from undercurrent.trades.core import HORIZON_S

HOURS = ["h_to_end"]
HOURS_PRICE = ["h_to_end", "side_price_logit"]
NO_SNAPSHOT = [c for c in recipe.FEATURES_V2 if c not in ("h_to_end", "neg_risk")]
NO_HOURS = [c for c in recipe.FEATURES_V2 if c != "h_to_end"]


def folder(data: str) -> tuple[recipe.Table, np.ndarray, dict]:
    """The orders of one data folder, and 1 when a move other than the market ending is near."""
    os.environ["UNDERCURRENT_DATA"] = data
    sample = sorted(feature_sample.cache_dir().glob("sample-*.parquet"))[0]
    t = recipe.load_table(sample, config.moves_path())
    moves = Path(config.moves_path())
    con = duckdb.connect(config={"memory_limit": "2GB", "threads": 6})
    near = con.sql(f"""
        WITH m AS (SELECT market_id, start_ts FROM '{moves}' WHERE kind <> 'resolution')
        SELECT s.ts, m.start_ts - s.ts AS wait
        FROM '{sample}' s ASOF LEFT JOIN m ON s.market_id = m.market_id AND s.ts < m.start_ts
        ORDER BY s.ts, s.block, s.first_log""").fetchnumpy()
    if not np.array_equal(near["ts"], t.ts):
        raise ValueError("the orders are not in the same order as the table")
    kinds = dict(con.sql(f"SELECT kind, count(*) FROM '{moves}' GROUP BY 1").fetchall())
    con.close()
    wait = np.ma.filled(near["wait"].astype(np.float64), np.inf)
    return t, (np.nan_to_num(wait, nan=np.inf) <= HORIZON_S).astype(np.int8), kinds


def without_snapshot() -> dict:
    """PR-AUC of the recipe with and without the inputs that come from the later market list."""
    main_dir, unseen_dir = str(config.data_dir()), str(config.unseen_dir())
    new, dev = folder(unseen_dir)[0], folder(main_dir)[0]
    s, gap = unseen.SPLITS, unseen.GAP
    old = (dev.y >= 0) & (dev.ts < config.WINDOW_BOUNDS["election_2024"][1])
    past = (new.y >= 0) & (new.ts < s["forward_val"] - gap)
    fits = {"frozen": (dev, (dev.y >= 0) & (dev.ts < s["dev_val"] - gap), s["unseen_from"])}
    both = recipe.concat(dev, old, new, past)
    fits["forward"] = (both, np.ones(len(both.y), bool), s["forward_test"])
    out: dict = {}
    for name, (t, fit, start) in fits.items():
        test = (new.y >= 0) & new.uniform & (new.ts >= start)
        for question, extra in (("order", True), ("any_move", False)):
            rows = fit if extra else fit & t.uniform
            y = t.y if extra else t.y_any
            scores = {}
            for label, names in (("v2", recipe.FEATURES_V2), ("without_snapshot", NO_SNAPSHOT)):
                m = recipe.fit(t.cols(names)[rows], y[rows], t.market[rows], names)
                scores[label] = m.raw(new.cols(names)[test])
            y_test = (new.y if extra else new.y_any)[test]
            r = unseen.compare(scores, y_test, new.market[test], "v2", 200)
            out.setdefault(name, {})[question] = r
            print(name, question, {k: (round(v["pr_auc"], 4), [round(x, 4) for x in
                  v["pr_auc_ci95"]]) for k, v in r["scores"].items()}, flush=True)
    return out


def main() -> None:
    path = config.derived_dir() / "eval" / "move_coming_check.json"
    if sys.argv[1:] == ["snapshot"]:
        found = without_snapshot()
        path.write_text(json.dumps({**json.loads(path.read_text()), "snapshot": found}, indent=1))
        return
    main_dir, unseen_dir = str(config.data_dir()), str(config.unseen_dir())
    new, new_jump, kinds = folder(unseen_dir)
    dev, dev_jump, _ = folder(main_dir)
    s = unseen.SPLITS
    fit = (dev.y >= 0) & dev.uniform & (dev.ts < s["dev_val"] - unseen.GAP)
    test = (new.y >= 0) & new.uniform & (new.ts >= s["unseen_from"])
    market = new.market[test]

    def trees(names: list[str], y: np.ndarray) -> np.ndarray:
        m = recipe.fit(dev.cols(names)[fit], y[fit], dev.market[fit], names, seeds=(0,))
        return m.raw(new.cols(names)[test])

    saved = joblib.load(config.models_dir() / "trade_models_v2.joblib")
    v2, order = saved["move_coming"].raw(new.x[test]), saved["order"].raw(new.x[test])
    # the order question also learns from the extra positives, as in decision 0016
    every = (dev.y >= 0) & (dev.ts < s["dev_val"] - unseen.GAP)
    blind = recipe.fit(dev.cols(NO_HOURS)[every], dev.y[every], dev.market[every], NO_HOURS)
    y_any, y_jump, y_last = new.y_any[test], new_jump[test], new.y_lasting[test]
    known = np.isfinite(new.cols(HOURS)[test][:, 0])
    old = recipe.FEATURES_B
    out = {
        "generated_at": datetime.now(UTC).isoformat(timespec="seconds"),
        "note": "Made after the unseen test, on the same weeks: it describes, it did not choose.",
        "moves_by_kind": kinds,
        "planned_end_known": float(known.mean()),
        # one question per block; every score on the same orders
        "any_move": unseen.compare({
            "v2": v2, "timetable": trees(HOURS, dev.y_any),
            "timetable_and_price": trees(HOURS_PRICE, dev.y_any),
            "without_timetable": trees(NO_HOURS, dev.y_any),
        }, y_any, market, "v2", 200),
        "not_the_ending": unseen.compare({
            "v2": trees(recipe.FEATURES_V2, dev_jump), "any_move_model": v2,
            "original_inputs": trees(old, dev_jump), "timetable_and_price":
            trees(HOURS_PRICE, dev_jump),
        }, y_jump, market, "v2", 200),
        "lasting": unseen.compare({
            "v2": trees(recipe.FEATURES_V2, dev.y_lasting), "any_move_model": v2,
            "original_inputs": trees(old, dev.y_lasting),
        }, y_last, market, "v2", 200),
        "order": unseen.compare({
            "v2": order, "without_timetable": blind.raw(new.cols(NO_HOURS)[test]),
        }, new.y[test], market, "v2", 200),
    }
    path.write_text(json.dumps(out, indent=1))
    for q in ("any_move", "not_the_ending", "lasting", "order"):
        print(q, f"base {out[q]['base_rate']:.3f}")
        for name, r in out[q]["scores"].items():
            lo, hi = r["pr_auc_ci95"]
            print(f"  {name:20s} PR-AUC {r['pr_auc']:.3f} [{lo:.3f}, {hi:.3f}] "
                  f"ROC {r['roc_auc']:.3f} within market {r['within_market_auc']['mean']:.3f}")
    print(path)


if __name__ == "__main__":
    main()
