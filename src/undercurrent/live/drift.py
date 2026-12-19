"""Has the live stream moved away from what the models were trained on? `check-drift`.

What: compares a run's recorded orders (features and scores as the engine computed them) with
the training period: the population stability index (PSI) of every model feature and both
scores, the category mix of markets, and the rates of order and move alerts. Writes
data/derived/eval/drift.json.

Why this way: PSI is one number per feature that reads the same for all of them and needs no
labels. The usual rule of thumb (above 0.1 is a change) would alarm every week here, because
ordinary weeks already differ by more. So the same measures are computed for every "normal"
window of the same length in the warehouse after the training period, and a measure is flagged
only above the largest of those (and above a floor of 0.1). Even then some measure out of many
passes its threshold by chance, so the verdict is "drifted" only when more are flagged than any
normal window had when held against the others.
"""

from __future__ import annotations

import contextlib
import json
import math
import sqlite3
from datetime import UTC, datetime
from pathlib import Path

import duckdb
import joblib
import numpy as np
import pyarrow as pa
import pyarrow.parquet as pq

from undercurrent import config
from undercurrent.live import feature_sample, runner
from undercurrent.live.engine_warm import ORDER_USD_FLOOR
from undercurrent.trades.core import FEATURES_B
from undercurrent.trades.evaluate import categorize
from undercurrent.trades.stages import Splits

DAY = 86_400
PSI_FLOOR = 0.1
RATE_FLOOR = math.log(1.25)  # an alert rate within 25% of normal is never flagged
MIN_WINDOWS = 3
MIN_ORDERS = 2_000
CATEGORIES = ["sports", "crypto", "economy", "politics", "geopolitics", "other"]


def drift_path() -> Path:
    return config.derived_dir() / "eval" / "drift.json"


# --- the measure ---------------------------------------------------------------------------------


def bin_edges(reference: np.ndarray, bins: int = 10) -> np.ndarray:
    """Inner edges at the reference's quantiles (fewer when values repeat)."""
    x = reference[~np.isnan(reference)]
    if not len(x):
        return np.zeros(0)
    edges = np.unique(np.quantile(x, np.linspace(0, 1, bins + 1)[1:-1]))
    if len(np.unique(x)) <= bins:  # a flag or a small count: one bin per value
        values = np.unique(x)
        edges = (values[1:] + values[:-1]) / 2
    return edges


def shares(x: np.ndarray, edges: np.ndarray) -> np.ndarray:
    """Share of rows per bin, with one more bin for undefined values."""
    nan = np.isnan(x)
    counts = np.bincount(np.searchsorted(edges, x[~nan], side="right"), minlength=len(edges) + 1)
    return np.append(counts, nan.sum()) / max(len(x), 1)


def psi(p: np.ndarray, q: np.ndarray, floor: float = 1e-4) -> float:
    """Population stability index of two share vectors; empty bins count as `floor`."""
    p, q = np.maximum(p, floor), np.maximum(q, floor)
    return float(np.sum((q - p) * np.log(q / p)))


def judge(value: float, normal: list[float], floor: float) -> tuple[float, bool]:
    """(threshold, flagged) against the values normal windows reached."""
    threshold = max([floor, *normal])
    return threshold, value > threshold


def normal_flag_counts(table: np.ndarray, floors: np.ndarray) -> list[int]:
    """For each normal window (row), how many measures it would flag judged by the others."""
    out = []
    for i in range(len(table)):
        rest = np.delete(table, i, axis=0)
        limit = np.maximum(floors, rest.max(axis=0) if len(rest) else 0)
        out.append(int((table[i] > limit).sum()))
    return out


# --- the data ------------------------------------------------------------------------------------


def _newest_run() -> str:
    found = [(max(f.stat().st_mtime for f in files), d.name)
             for d in config.live_dir().iterdir() if d.is_dir() and not d.name.startswith("_")
             if (files := list(d.glob("record/orders-*.parquet")))]
    if not found:
        raise RuntimeError("no run has recorded orders: run `undercurrent live`, or "
                           "`undercurrent replay ... --record`")
    return max(found)[1]


def _recorded(run: str, days: float) -> pa.Table:
    files = sorted((runner.run_dir(run) / "record").glob("orders-*.parquet"))
    if not files:
        raise RuntimeError(f"run '{run}' has no recorded orders (replay needs --record)")
    last = max(pq.read_table(f, columns=["ts"])["ts"].to_numpy().max() for f in files[-3:])
    since = int(last - days * DAY)
    columns = ["market_id", "ts", "block", "log_index", "usd", "score_a", "prob_b", *FEATURES_B]
    columns = list(dict.fromkeys(columns))
    tables = []
    for f in files:
        with contextlib.suppress(ValueError, IndexError):
            if int(f.stem.split("-")[1]) + 3600 < since:
                continue
        t = pq.read_table(f, columns=columns)
        keep = (t["ts"].to_numpy() >= since) & feature_sample.uniform(
            t["block"].to_numpy(), t["log_index"].to_numpy())
        tables.append(t.filter(pa.array(keep)))
    out = pa.concat_tables(tables)
    if out.num_rows < MIN_ORDERS:
        raise RuntimeError(f"only {out.num_rows:,} recorded orders in the window; "
                           f"{MIN_ORDERS:,} are needed to compare distributions")
    return out


def _column(t: pa.Table, name: str) -> np.ndarray:
    return t[name].to_numpy(zero_copy_only=False).astype(np.float32)


def _categories(ids: list[str]) -> dict[str, str]:
    con = duckdb.connect(str(config.warehouse_path()), read_only=True,
                         config={"memory_limit": "500MB", "threads": 2})
    try:
        con.register("ids", pa.table({"id": pa.array(ids, pa.string())}))
        found = con.execute(
            "SELECT m.id, concat_ws(' ', m.event_title, m.question) FROM markets m "
            "SEMI JOIN ids ON ids.id = m.id").fetchall()
    finally:
        con.close()
    out = {i: categorize(text) for i, text in found}
    missing = set(ids) - out.keys()
    if missing:
        names = feature_sample.live_names()
        out.update({i: categorize(names[i]) for i in missing if i in names})
    return out


def _category_codes(markets: pa.Array, lookup: dict[str, str]) -> np.ndarray:
    d = markets.combine_chunks().dictionary_encode()
    codes = np.array([CATEGORIES.index(lookup.get(i, "other")) for i in d.dictionary.to_pylist()],
                     np.float32)
    return codes[d.indices.to_numpy()]


def _order_rate(score: np.ndarray, usd: np.ndarray, threshold: float) -> float:
    """Share of scored orders that would raise an unusual-order alert."""
    return float(((score >= np.float32(threshold)) & (usd >= ORDER_USD_FLOOR)).mean())


def _moves_per_day(lo: int, hi: int) -> float:
    con = duckdb.connect()
    path = str(config.moves_path()).replace("'", "''")
    n = con.execute(f"SELECT count(*) FROM read_parquet('{path}') WHERE start_ts >= ? AND "
                    "start_ts < ?", [lo, hi]).fetchone()[0]
    con.close()
    return n / max((hi - lo) / DAY, 1e-9)


def _run_info(run: str, lo: int, hi: int) -> dict:
    """What the run's database says: move alerts per day, the order threshold, any gap."""
    directory = runner.run_dir(run)
    meta = runner.read_meta(directory)
    with contextlib.closing(sqlite3.connect(
            f"{(directory / 'live.db').resolve().as_uri()}?mode=ro", uri=True)) as db:
        moves = db.execute(
            "SELECT count(*) FROM alerts WHERE type='move' AND status!='withdrawn' AND "
            "event_ts >= ? AND event_ts < ?", [lo, hi]).fetchone()[0]
        threshold = db.execute(
            "SELECT json_extract(payload, '$.threshold') FROM alerts WHERE type='order' "
            "ORDER BY created_ts DESC LIMIT 1").fetchone()
    return {"moves_per_day": moves / max((hi - lo) / DAY, 1e-9),
            "threshold": threshold[0] if threshold else None,
            "source": "live" if meta.get("source") == "polygon" else "replay",
            "gap": meta.get("full_history_ts") is not None}


# --- the check -----------------------------------------------------------------------------------


def check_drift(run: str | None = None, days: float = 7, *, sample: Path | None = None,
                log=print) -> dict:
    run = run or _newest_run()
    recent = _recorded(run, days)
    ts = recent["ts"].to_numpy()
    lo, hi = int(ts.min()), int(ts.max()) + 1
    length = max(1, round((hi - lo) / DAY))
    log(f"run '{run}': {recent.num_rows:,} recorded orders over {(hi - lo) / DAY:.1f} days")

    models = joblib.load(config.models_dir() / "trade_models.joblib")
    models.set_threads(2)
    path = sample or feature_sample.build(log=log)
    t = pq.read_table(path, columns=["market_id", "ts", "usd", "uniform", *FEATURES_B])
    t = t.filter(t["uniform"])
    when = t["ts"].to_numpy()
    splits = Splits()
    reference = np.flatnonzero(when < splits.val_start - splits.embargo_s)
    end = min(lo, int(when.max()) + 1)
    windows = [np.flatnonzero((when >= a) & (when < a + length * DAY))
               for a in range(splits.val_start, end - length * DAY + 1, length * DAY)]
    windows = [w for w in windows if len(w) >= MIN_ORDERS]
    used = np.concatenate([reference, *windows])
    log(f"reference {len(reference):,} training-period orders; "
        f"{len(windows)} normal windows of {length} day(s)")

    x = np.column_stack([_column(t, c)[used] for c in FEATURES_B])
    score_a = np.concatenate([models.score_a(x[a:a + 400_000]) for a in range(0, len(x), 400_000)])
    prob_b = np.concatenate([models.calibrate(models.raw_b(x[a:a + 400_000]))
                             for a in range(0, len(x), 400_000)])
    cuts = np.cumsum([len(reference), *[len(w) for w in windows]])
    parts = [slice(a, b) for a, b in zip([0, *cuts[:-1]], cuts, strict=True)]  # ref, windows
    ref_values = {**{c: x[parts[0], i] for i, c in enumerate(FEATURES_B)},
                  "score_a": score_a[parts[0]], "prob_b": prob_b[parts[0]]}

    lookup = _categories(sorted(set(t["market_id"].unique().to_pylist())
                                | set(recent["market_id"].unique().to_pylist())))
    codes = _category_codes(t["market_id"], lookup)
    ref_values["market_category"] = codes[used][parts[0]]
    recent_values = {c: _column(recent, c) for c in [*FEATURES_B, "score_a", "prob_b"]}
    recent_values["market_category"] = _category_codes(recent["market_id"], lookup)

    def window_values(name: str, part: slice) -> np.ndarray:
        if name == "score_a":
            return score_a[part]
        if name == "prob_b":
            return prob_b[part]
        if name == "market_category":
            return codes[used][part]
        return x[part, FEATURES_B.index(name)]

    measures: list[dict] = []
    normal: list[list[float]] = []
    for name, ref in ref_values.items():
        edges = np.arange(len(CATEGORIES) - 1) + 0.5 if name == "market_category" \
            else bin_edges(ref)
        base = shares(ref, edges)
        value = psi(base, shares(recent_values[name], edges))
        seen = [psi(base, shares(window_values(name, p), edges)) for p in parts[1:]]
        group = "score" if name in ("score_a", "prob_b") else \
            "market mix" if name == "market_category" else "feature"
        measures.append(_measure(name, group, "psi", value, seen, PSI_FLOOR,
                                 _mean(ref), _mean(recent_values[name])))
        normal.append(seen)

    info = _run_info(run, lo, hi)
    usd = _column(t, "usd")[used]
    threshold = info["threshold"] or float(np.quantile(
        score_a[parts[0]][usd[parts[0]] >= ORDER_USD_FLOOR], 0.995))
    for name, now, seen in (
        ("order_alert_share",
         _order_rate(recent_values["score_a"], _column(recent, "usd"), threshold),
         [_order_rate(score_a[p], usd[p], threshold) for p in parts[1:]]),
        ("move_alerts_per_day", info["moves_per_day"],
         [_moves_per_day(int(when[w].min()), int(when[w].max()) + 1) for w in windows]),
    ):
        middle = float(np.median(seen)) if seen else now
        distance = lambda v, m=middle: abs(math.log(max(v, 1e-9) / max(m, 1e-9)))  # noqa: E731
        measures.append(_measure(name, "alert rate", "log_ratio", distance(now),
                                 [distance(v) for v in seen], RATE_FLOOR, middle, now))
        normal.append([distance(v) for v in seen])

    enough = len(windows) >= MIN_WINDOWS
    floors = np.array([RATE_FLOOR if m["measure"] == "log_ratio" else PSI_FLOOR
                       for m in measures])
    counts = normal_flag_counts(np.array(normal).T, floors) if enough else []
    flagged = sum(m["flagged"] for m in measures)
    mix = lambda v: [float((v == i).mean()) for i in range(len(CATEGORIES))]  # noqa: E731
    out = {
        "generated_at": datetime.now(UTC).isoformat(timespec="seconds"),
        "run": run, "source": info["source"],
        "recent": {"from_ts": lo, "to_ts": hi, "days": round((hi - lo) / DAY, 2),
                   "orders": recent.num_rows},
        "reference": {"what": "training period of the trade models", "orders": len(reference),
                      "to_ts": splits.val_start - splits.embargo_s},
        "normal": {"windows": len(windows), "window_days": length,
                   "from_ts": splits.val_start, "to_ts": end,
                   "flag_counts": counts},
        "rule": (f"A measure is flagged above the largest value of the normal windows, and never "
                 f"below PSI {PSI_FLOOR} (alert rates: within 25% of the normal median is never "
                 "flagged). Drifted: more measures flagged than any normal window had."),
        "metrics": measures,
        "market_mix": [{"category": c, "reference": a, "recent": b} for c, a, b in zip(
            CATEGORIES, mix(ref_values["market_category"]),
            mix(recent_values["market_category"]), strict=True)],
        "verdict": {"drifted": bool(flagged > max(counts)) if counts else None,
                    "flagged": flagged, "metrics_checked": len(measures),
                    "normal_max": max(counts) if counts else None},
        "limits": _limits(info, len(windows), length, (hi - lo) / DAY),
    }
    drift_path().parent.mkdir(parents=True, exist_ok=True)
    tmp = drift_path().with_suffix(".json.tmp")
    tmp.write_text(json.dumps(out, indent=2))
    tmp.replace(drift_path())
    top = sorted(measures, key=lambda m: -m["value"] / m["threshold"])[:8]
    for m in top:
        log(f"  {m['name']:<22} {m['measure']:<9} {m['value']:.3f} (threshold "
            f"{m['threshold']:.3f}){' FLAGGED' if m['flagged'] else ''}")
    v = out["verdict"]
    log(f"{v['flagged']} of {v['metrics_checked']} measures flagged; normal windows had at most "
        f"{v['normal_max']}; drifted: {v['drifted']}. Written to {drift_path()}")
    return out


def _mean(x: np.ndarray) -> float | None:
    return None if np.isnan(x).all() else float(np.nanmean(x))


def _measure(name, group, measure, value, seen, floor, ref_mean, recent_mean) -> dict:
    threshold, flagged = judge(value, seen, floor)
    return {"name": name, "group": group, "measure": measure, "value": value,
            "threshold": threshold, "normal_max": max(seen) if seen else None,
            "flagged": flagged, "reference": ref_mean, "recent": recent_mean}


def _limits(info: dict, windows: int, length: int, days: float) -> list[str]:
    out = [
        f"Only {windows} normal windows of {length} day(s) exist, all from November and early "
        "December 2026, so the thresholds are rough.",
        "The normal windows come from the archive's batch features; the recent orders from the "
        "engine, which matches them except for a few features (docs/methods/live-engine.md).",
        "One order in ten is compared, among markets above the size minimum.",
        "PSI says a distribution moved, not why, and not that a model got worse.",
    ]
    if days < 7:
        out.append(f"The recent window is {days:.1f} days long, so weekday effects are in it.")
    if info["gap"]:
        out.append("This run started at the head of the chain with a gap after the archive, so "
                   "wallet features are biased: wallets first seen in the gap look new.")
    return out
