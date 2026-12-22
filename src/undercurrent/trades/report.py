"""Evaluation report for `score-trades`: test-split metrics, baselines, breakdowns, case studies.

What: reads the scored chunk files, takes the TEST split (labelled orders only), and writes
data/derived/eval/trade_anomaly_eval.json with every number the write-up and the website show.
Why separate from run.py: the pipeline code is about moving data; this file is about being honest
with it. Nothing here changes a model or a threshold.
"""

from __future__ import annotations

import json
import math
import time
from datetime import UTC, datetime
from pathlib import Path

import duckdb
import numpy as np
import pyarrow as pa
import pyarrow.compute as pc
import pyarrow.dataset as pds

from undercurrent import config
from undercurrent.moves.core import MoveParams
from undercurrent.trades import evaluate as ev
from undercurrent.trades import model
from undercurrent.trades.core import FEATURES_B, HORIZON_S
from undercurrent.trades.stages import SPLIT_NAMES, Splits

KS = (100, 1000, 10000)
N_BOOT = 200
IMPORTANCE_ROWS = 1_500_000


def _clean(o):
    """JSON-safe copy: numpy scalars to Python, NaN/inf to None."""
    if isinstance(o, dict):
        return {str(k): _clean(v) for k, v in o.items()}
    if isinstance(o, (list, tuple)):
        return [_clean(v) for v in o]
    if isinstance(o, np.ndarray):
        return _clean(o.tolist())
    if isinstance(o, np.generic):
        return _clean(o.item())
    if isinstance(o, float) and not math.isfinite(o):
        return None
    return o


def _iso(ts: int) -> str:
    return datetime.fromtimestamp(int(ts), UTC).strftime("%Y-%m-%d %H:%M UTC")


def _market_info(ids: list[str]) -> dict[str, dict]:
    path = config.warehouse_path()
    con = duckdb.connect(str(path), read_only=True)
    try:
        con.register("ids", pa.table({"id": pa.array(sorted(set(ids)))}))
        res = con.execute(
            "SELECT m.id, m.question, m.event_title FROM markets m JOIN ids USING (id)"
        ).fetchall()
    finally:
        con.close()
    return {r[0]: {"question": r[1], "event_title": r[2]} for r in res}


def _case_rows(dset: pds.Dataset, okeys: list[int]) -> dict[int, dict]:
    t = dset.to_table(
        columns=["market_id", "window", "ts", "okey", "direction", "usd", "vwap", "taker", "label",
                 "score_a", "prob_b", "reasons", "is_buy", "n_fills", "split"],
        filter=pc.field("okey").isin(okeys),
    )
    return {r["okey"]: r for r in t.to_pylist()}


def _case(r: dict, info: dict) -> dict:
    mk = info.get(r["market_id"], {})
    return {
        "market_id": r["market_id"], "question": mk.get("question"),
        "event_title": mk.get("event_title"), "window": r["window"], "time": _iso(r["ts"]),
        "ts": r["ts"], "okey": r["okey"], "wallet": r["taker"],
        "side": ("pushes YES up" if r["direction"] > 0 else "pushes YES down")
                + (" (buy)" if r["is_buy"] else " (sell)"),
        "usd": round(r["usd"], 2), "price": round(r["vwap"], 4), "n_fills": r["n_fills"],
        "score_a_pct": round(r["score_a"], 6), "prob_b": round(r["prob_b"], 5),
        "label": None if r["label"] < 0 else r["label"], "split": SPLIT_NAMES[r["split"]],
        "reasons": r["reasons"],
    }


def _topk(score: np.ndarray, k: int) -> np.ndarray:
    idx = np.argpartition(-score, k)[:k]
    return idx[np.argsort(-score[idx], kind="stable")]


def evaluate_run(
    work: Path, n_chunks: int, models: model.TradeModels, splits: Splits, prm: MoveParams,
    summary: dict, log=print, n_boot: int = N_BOOT, importance_rows: int = IMPORTANCE_ROWS,
) -> dict:
    t0 = time.time()
    files = [str(work / f"scored-{k:04d}.parquet") for k in range(n_chunks)]
    dset = pds.dataset(files, format="parquet")
    test_filter = (pc.field("split") == SPLIT_NAMES.index("test")) & (pc.field("label") >= 0)

    # --- label bookkeeping on every split -----------------------------------------------------
    sl = dset.to_table(columns=["split", "label", "window"]).group_by(
        ["split", "label", "window"]).aggregate([([], "count_all")])
    cnt = [(int(a), int(b), str(c), int(d)) for a, b, c, d in zip(
        sl.column("split").to_pylist(), sl.column("label").to_pylist(),
        sl.column("window").to_pylist(), sl.column("count_all").to_pylist(), strict=True)]
    labels = {}
    for i, name in enumerate(SPLIT_NAMES):
        rows = [(lb, c) for sp, lb, w, c in cnt if sp == i]
        total = sum(c for _, c in rows)
        pos = sum(c for lb, c in rows if lb == 1)
        undefined = sum(c for lb, c in rows if lb < 0)
        labelled = total - undefined
        labels[name] = {"orders": total, "labelled": labelled, "positives": pos,
                        "undefined": undefined, "base_rate": pos / max(labelled, 1)}
    by_window = {}
    for w in sorted({c[2] for c in cnt}):
        rows = [(lb, c) for sp, lb, ww, c in cnt if ww == w]
        by_window[w] = {"orders": sum(c for _, c in rows),
                        "positives": sum(c for lb, c in rows if lb == 1),
                        "undefined": sum(c for lb, c in rows if lb < 0)}
    del sl

    # --- test arrays --------------------------------------------------------------------------
    light = dset.to_table(
        columns=["market_id", "window", "ts", "okey", "label", "score_a", "raw_b", "prob_b",
                 "prob_b_iso", "size_ratio_p99", "raw_market", "usd"], filter=test_filter)
    n = light.num_rows
    y = light.column("label").to_numpy().astype(np.int8)
    base = float(y.mean()) if n else float("nan")
    log(f"  test: {n:,} labelled orders, {int(y.sum()):,} positive ({base:.4%})")
    mk = light.column("market_id").combine_chunks().dictionary_encode()
    market_code = mk.indices.to_numpy()
    market_ids = np.array(mk.dictionary.to_pylist(), dtype=object)
    raw_b = light.column("raw_b").to_numpy()
    score_a = light.column("score_a").to_numpy()
    big = np.nan_to_num(light.column("size_ratio_p99").to_numpy(), nan=0.0)
    prob_b = light.column("prob_b").to_numpy().astype(np.float64)
    prob_iso = light.column("prob_b_iso").to_numpy().astype(np.float64)
    ts = light.column("ts").to_numpy()
    okey = light.column("okey").to_numpy()
    wcol = light.column("window").combine_chunks().dictionary_encode()
    window_names = np.array(wcol.dictionary.to_pylist(), dtype=object)
    window = window_names[wcol.indices.to_numpy()] if n else np.array([], dtype=object)

    # --- headline metrics with market-bootstrap CIs ---------------------------------------------
    scores = {"model_b": raw_b, "model_a": score_a, "big_trade_rule": big,
              "market_state_only": light.column("raw_market").to_numpy()}
    boot = ev.bootstrap_by_group(scores, y, market_code, n_boot=n_boot, ks=KS)
    log(f"  bootstrap done ({n_boot} resamples of {len(market_ids):,} markets); "
        f"elapsed {time.time() - t0:.0f} s")
    ranked = {k: ev.Ranked.from_scores(v) for k, v in scores.items()}
    for k in scores:
        boot[k]["lift_at"] = ev.lift_at(ranked[k], y, KS)
    within = {k: ev.within_group_auc(v, y, market_code) for k, v in scores.items()}
    flagged = big >= 1.0
    rule = {
        "n_flagged": int(flagged.sum()),
        "precision": float(y[flagged].mean()) if flagged.any() else None,
        "recall": float(y[flagged].sum() / max(y.sum(), 1)),
        "lift": float(y[flagged].mean() / base) if flagged.any() and base > 0 else None,
    }
    boot["base_rate"] = {"pr_auc": {"value": base}, "roc_auc": {"value": 0.5},
                         **{f"p_at_{k}": {"value": base} for k in KS}}

    # --- breakdowns ---------------------------------------------------------------------------
    def breakdown(mask: np.ndarray) -> dict:
        out = {"orders": int(mask.sum()), "positives": int(y[mask].sum()),
               "markets": int(len(np.unique(market_code[mask]))),
               "base_rate": float(y[mask].mean()) if mask.any() else None}
        if y[mask].sum() >= 5 and (y[mask] == 0).any():
            for name, s in scores.items():
                m = ev.curve_metrics(ev.Ranked.from_scores(s[mask]), y[mask])
                out[name] = {"pr_auc": m["pr_auc"], "roc_auc": m["roc_auc"],
                             "lift_pr_auc": m["pr_auc"] / out["base_rate"]}
        return out

    per_window = {str(w): breakdown(window == w) for w in window_names}
    info = _market_info([str(m) for m in market_ids])
    cat_of_market = np.array([
        ev.categorize(f"{info.get(str(m), {}).get('event_title') or ''} "
                      f"{info.get(str(m), {}).get('question') or ''}") for m in market_ids])
    cat = cat_of_market[market_code]
    per_category = {str(c): breakdown(cat == c) for c in np.unique(cat)}
    log(f"  breakdowns done; elapsed {time.time() - t0:.0f} s")

    # --- calibration --------------------------------------------------------------------------
    calib = {"platt": ev.calibration_table(prob_b, y.astype(np.float64)),
             "isotonic": ev.calibration_table(prob_iso, y.astype(np.float64))}

    # --- permutation importance on a random sample of test orders ----------------------------
    rng = np.random.default_rng(1)
    take = np.sort(rng.choice(n, size=min(importance_rows, n), replace=False))
    ft = dset.to_table(columns=["okey", *FEATURES_B], filter=test_filter)
    assert np.array_equal(ft.column("okey").to_numpy(), okey), "row order differs between reads"
    x = np.column_stack([ft.column(c).to_numpy(zero_copy_only=False).astype(np.float32)
                         for c in FEATURES_B])[take]
    del ft
    importance = ev.permutation_importance(
        lambda a: models.hgb.predict_proba(a)[:, 1], x, y[take], FEATURES_B)
    log(f"  permutation importance done; elapsed {time.time() - t0:.0f} s")
    del x

    # --- case studies -------------------------------------------------------------------------
    k = min(10, n)
    top_b, top_a = _topk(raw_b, k), _topk(score_a, k)
    big_enough = np.flatnonzero(light.column("usd").to_numpy() >= 100)  # the website's default
    top_b100 = big_enough[_topk(raw_b[big_enough], min(k, len(big_enough)))]
    wanted = [int(okey[i]) for i in np.concatenate([top_b, top_a, top_b100])]
    rows = _case_rows(dset, wanted)
    case_info = _market_info([r["market_id"] for r in rows.values()])
    cases = {
        "test_top_model_b": [_case(rows[int(okey[i])], case_info) for i in top_b],
        "test_top_model_a": [_case(rows[int(okey[i])], case_info) for i in top_a],
        "test_top_model_b_min_100_usd": [_case(rows[int(okey[i])], case_info) for i in top_b100],
    }
    election = _election_case(dset)
    if election:
        cases["election_2024"] = election
    # --- assemble -----------------------------------------------------------------------------
    result = {
        "generated_at": datetime.now(UTC).isoformat(timespec="seconds"),
        "design": {
            "unit": "taker order: fills grouped by (market, block, taker, direction on YES scale)",
            "label": (f"1 if an `information` move in the same YES direction starts within "
                      f"({HORIZON_S // 3600} h) after the order; undefined (-1) inside any move's "
                      f"[start, end] and in the last 6 h of each window"),
            "features_a": models.features_a, "features_b": models.features_b,
            "windows_trailing": {"orders": 500, "days": 7, "min_history": 20},
            "end_date_feature": "not used: end_date comes from a later snapshot (see docs)",
        },
        "params": {"move_universe": prm.as_dict(), "isolation_forest": model.IF_PARAMS,
                   "hist_gradient_boosting": {**model.HGB_PARAMS, "max_iter": model.MAX_ITER,
                                              "best_iter": models.best_iter},
                   "bootstrap": {"resamples": n_boot, "unit": "market", "seed": 20260101},
                   "calibration": "Platt on validation (isotonic reported for comparison)"},
        "splits": {
            "train": "election_2024 (all) + recent_2026 before "
                     f"{_iso(splits.val_start - splits.embargo_s)}",
            "embargo_1": f"{_iso(splits.val_start - splits.embargo_s)} to {_iso(splits.val_start)}",
            "validation": f"{_iso(splits.val_start)} to "
                          f"{_iso(splits.test_start - splits.embargo_s)}",
            "embargo_2": f"{_iso(splits.test_start - splits.embargo_s)} to "
                         f"{_iso(splits.test_start)}",
            "test": f"{_iso(splits.test_start)} to the end of the data (last 6 h unlabelled)",
            "embargo_hours": splits.embargo_s / 3600,
            "val_start_ts": splits.val_start, "test_start_ts": splits.test_start,
        },
        "data": {**{k2: summary[k2] for k2 in ("pairs", "fills", "orders", "orders_by_split",
                                               "orders_with_reasons",
                                               "orders_without_wallet_history", "fit")},
                 "labels_by_split": labels, "by_window": by_window},
        "test": {
            "orders": n, "positives": int(y.sum()), "base_rate": base,
            "markets": int(len(market_ids)),
            "metrics": boot, "big_trade_rule_at_threshold": rule, "within_market_auc": within,
            "per_window": per_window, "per_category": per_category,
            "calibration": calib, "permutation_importance": importance,
            "time_range": [_iso(int(ts.min())), _iso(int(ts.max()))] if n else None,
        },
        "model_info": models.info,
        "case_studies": cases,
        "runtime": round(time.time() - t0, 1),
    }
    out = config.eval_path("trade_anomaly_eval")
    out.parent.mkdir(parents=True, exist_ok=True)
    tmp = out.with_suffix(".json.tmp")
    tmp.write_text(json.dumps(_clean(result), indent=2))
    tmp.replace(out)
    log(f"  evaluation written to {out}; {time.time() - t0:.0f} s")
    return result


def _election_case(dset: pds.Dataset) -> dict | None:
    """The most unusual orders in the biggest 2024 election market (by USD volume)."""
    con = duckdb.connect(str(config.warehouse_path()), read_only=True)
    try:
        row = con.execute("""
            SELECT m.id, m.question, m.event_title, s.usd_volume
            FROM markets m JOIN market_stats s ON s.market_id = m.id
            WHERE s."window" = 'election_2024' AND m.is_focus AND s.n_trades >= 200
              AND (m.event_title ILIKE '%presidential election%' OR m.question ILIKE '%election%')
            ORDER BY s.usd_volume DESC LIMIT 1""").fetchone()
    finally:
        con.close()
    if row is None:
        return None
    mid = row[0]
    t = dset.to_table(columns=["okey", "score_a", "prob_b", "ts"],
                      filter=pc.field("market_id") == mid)
    if t.num_rows == 0:
        return None
    sa, pb, ok = (t.column(c).to_numpy() for c in ("score_a", "prob_b", "okey"))
    k = min(10, len(sa))
    top_a, top_b = _topk(sa, k), _topk(pb, k)
    rows = _case_rows(dset, [int(ok[i]) for i in np.concatenate([top_a, top_b])])
    info = {mid: {"question": row[1], "event_title": row[2]}}
    return {
        "market": {"id": mid, "question": row[1], "event_title": row[2], "usd_volume": row[3],
                   "orders": t.num_rows},
        "note": "election_2024 is the training period: scores are in-sample for the fitted "
                "models, so this is an illustration, not a test result",
        "top_model_a": [_case(rows[int(ok[i])], info) for i in top_a],
        "top_model_b": [_case(rows[int(ok[i])], info) for i in top_b],
    }
