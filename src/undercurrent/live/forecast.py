"""The live forecast: how likely is it that this market's price starts to move within 6 hours?

What: a boosted-tree model that sees only what the live engine has in memory for one market: its
trading pace, price swings, money, price level, time since its last move, topic and hour. `fit`
trains it on the research data, `Forecaster` asks it for many markets at once and says why.

Why a model of its own, next to the one of decision 0016:
* That model has 65 inputs. Some need things the live engine does not have (the planned end, related
  markets by event, every wallet's finished orders). These 21 come from the market's own trades of
  the last day, so they are complete 24 hours after a start and equal to the research values.
* It is asked about a market, not about an order: inputs that depend on which side an order took
  are used without their sign.
* The inputs come from the research functions themselves (`trades.context.market_context` and the
  engine's order features). A test holds live and research values together.
* The correction that turns scores into probabilities learns from one order per market and hour,
  outside moves. The board speaks once per market, but orders come in thousands from a few busy
  markets: corrected on all orders, "80%" came true 78% of the time on the board's own terms, with
  92% of the orders behind it right. One row per market-hour makes 80% mean 80%.

"Moves" means any move the detector would report, and about half of those are a market ending. The
forecast says when, never which way.
"""

from __future__ import annotations

import json
from datetime import UTC, datetime

import duckdb
import joblib
import numpy as np
import pyarrow as pa
from sklearn.metrics import average_precision_score, roc_auc_score

from undercurrent import config
from undercurrent.trades import context, recipe
from undercurrent.trades.core import HORIZON_S, V2_FROM_TS
from undercurrent.trades.evaluate import categorize

ORDER_INPUTS = ["vol_1h", "abs_chg_1h", "log_mins_prev", "log_orders_1h", "log_vol_24h"]
CONTEXT_INPUTS = ["vol_10m", "vol_6h", "vol_24h", "abs_chg_10m", "chg_6h", "abs_chg_24h",
                  "log_n_10m", "log_n_6h", "log_n_24h", "burst_10m", "burst_1h", "log_usd_1h",
                  "log_h_since_move"]
FEATURES = [*ORDER_INPUTS, "side_price_logit", *CONTEXT_INPUTS, "category", "hour"]
UNSIGNED = ("side_price_logit", "chg_6h")  # their sign is the order's side, not the market's
# The engine remembers moves for 5 days; one counts from 6 hours after it ended.
SINCE_MOVE_MAX = float(np.log1p(114))
FIT_UNTIL, CORRECT_FROM, CORRECT_UNTIL = 1_794_160_800, 1_794_182_400, 1_795_629_600
SPEAK_AT = 0.80  # a forecast is published at this probability; set in advance, not tuned
MOVING_S = 1800  # a market whose move ended this recently is still in it
RULES = ("log_usd_1h", "log_n_10m", "vol_1h")  # simple rules to beat: speak when this is high
PARAMS = {"max_iter": 300, "learning_rate": 0.05, "max_features": 0.4}

# What a reader is told: inputs that say the same thing are switched off together.
WHY = {
    "pace": ["log_n_10m", "log_n_6h", "log_n_24h", "burst_10m", "burst_1h", "log_orders_1h",
             "log_mins_prev"],
    "swings": ["vol_10m", "vol_1h", "vol_6h", "vol_24h", "abs_chg_10m", "abs_chg_1h", "chg_6h",
               "abs_chg_24h"],
    "money": ["log_usd_1h", "log_vol_24h"],
    "price": ["side_price_logit"],
    "earlier_move": ["log_h_since_move"],
    "topic": ["category"],
    "hour": ["hour"],
}


def path():
    return config.models_dir() / "live_forecast.joblib"


def topic(question: str | None) -> int:
    """The market's topic from its question alone (the chain gives no other name)."""
    return context.CATEGORY_NAMES.index(categorize(question or ""))


def tidy(x: np.ndarray) -> np.ndarray:
    """The same small corrections for research and live rows, in place."""
    for name in UNSIGNED:
        i = FEATURES.index(name)
        x[:, i] = np.abs(x[:, i])
    i = FEATURES.index("log_h_since_move")
    x[x[:, i] > SINCE_MOVE_MAX, i] = np.nan
    return x


# --- research side: training ---------------------------------------------------------------------


def training_table(sample, moves) -> dict[str, np.ndarray]:
    """Inputs and outcomes of the 1-in-10 order sample."""
    side = sample.with_name(sample.name.replace("sample-", "context2-"))
    pick = [f"s.{c}" for c in (*ORDER_INPUTS, "side_price_logit")]
    pick += [f"c.{c}" for c in (*CONTEXT_INPUTS, "hour")]
    con = duckdb.connect(config={"memory_limit": "2GB", "threads": 5})
    con.execute("SET enable_progress_bar = false")
    con.execute(f"ATTACH '{config.warehouse_path()}' AS w (READ_ONLY)")
    names = con.execute("SELECT id, question FROM w.markets WHERE is_focus").fetchall()
    con.register("topics", pa.table({"market_id": [n[0] for n in names],
                                   "category": [topic(n[1]) for n in names]}))
    t = con.execute(f"""
        WITH m AS (SELECT market_id, start_ts FROM '{moves}'),
        e AS (SELECT market_id, start_ts, end_ts FROM '{moves}'),
        j AS (SELECT s.market_id, s.ts, s.label, t.category, {", ".join(pick)}
              FROM '{sample}' s JOIN '{side}' c USING (block, first_log)
              JOIN topics t ON t.market_id = s.market_id
              WHERE s.uniform AND s.label >= 0)
        SELECT j.*, m.start_ts - j.ts AS to_move,
               coalesce(j.ts < e.end_ts + {MOVING_S}, false) AS moving
        FROM j ASOF LEFT JOIN m ON j.market_id = m.market_id AND j.ts < m.start_ts
               ASOF LEFT JOIN e ON j.market_id = e.market_id AND j.ts >= e.start_ts
        ORDER BY j.ts, j.market_id""").fetchnumpy()
    con.close()
    col = lambda n: np.ma.filled(t[n].astype(np.float64), np.nan)  # noqa: E731
    x = np.column_stack([col(f) for f in FEATURES]).astype(np.float32)
    return {"x": tidy(x), "y": (np.nan_to_num(col("to_move"), nan=np.inf) <= HORIZON_S).astype(int),
            "ts": t["ts"].astype(np.int64), "market": np.asarray(t["market_id"]).astype(str),
            "moving": np.asarray(t["moving"]).astype(bool)}


def one_per_hour(ts: np.ndarray, market: np.ndarray, moving: np.ndarray) -> np.ndarray:
    """The first order of every market and hour outside a move: what the board can speak about."""
    seen: set[tuple[str, int]] = set()
    out = np.zeros(len(ts), bool)
    for i in np.flatnonzero(~moving):  # rows are in time order
        key = (market[i], int(ts[i]) // 3600)
        if key not in seen:
            seen.add(key)
            out[i] = True
    return out


def first_times(p, y, ts, market, moving) -> np.ndarray:
    """Outcomes of the forecasts the board would have written: one per market until it is settled
    and an hour has passed. The hour of a hit is not known here, so three hours stand for it."""
    free: dict[str, int] = {}
    out = []
    for i in np.flatnonzero((p >= SPEAK_AT) & ~moving):
        if ts[i] >= free.get(market[i], 0):
            out.append(y[i])
            free[market[i]] = ts[i] + (3 * 3600 if y[i] else HORIZON_S + 3600)
    return np.array(out, int)


def report(p, y, ts, market, moving, hour, x, cut: dict[str, float]) -> dict:
    """How the forecast does on orders it never saw, on the board's own terms."""
    said, first = hour & (p >= SPEAK_AT), first_times(p, y, ts, market, moving)
    edges = [0, 0.05, 0.2, 0.4, 0.6, 0.8, 1.0001]
    bins = [hour & (p >= a) & (p < b) for a, b in zip(edges, edges[1:], strict=False)]
    rules = {f: hour & (np.nan_to_num(x[:, FEATURES.index(f)], nan=-9) > c) for f, c in cut.items()}
    return {
        "from_ts": int(ts.min()), "to_ts": int(ts.max()), "orders": len(y),
        "market_hours": int(hour.sum()), "base_rate": float(y[hour].mean()),
        "pr_auc": float(average_precision_score(y[hour], p[hour])),
        "roc_auc": float(roc_auc_score(y[hour], p[hour])),
        "said": int(said.sum()), "right_when_said": float(y[said].mean()),
        "first_times": len(first), "first_times_right": float(first.mean()),
        "bins": [{"n": int(b.sum()), "said": float(p[b].mean()), "happened": float(y[b].mean())}
                 for b in bins if b.any()],
        "rules": {f: {"said": int(r.sum()), "right": float(y[r].mean())} for f, r in rules.items()}}


def fit(log=print) -> dict:
    """Train on orders before 8 November, correct on 9 to 25 November, report on later ones."""
    from undercurrent.trades import feature_sample

    samples = sorted(feature_sample.cache_dir().glob("sample-*.parquet"))
    if not samples:
        raise SystemExit("no feature sample: run scripts/unseen_test.py inputs first")
    d = training_table(samples[0], config.table_path("moves"))
    x, y, ts, market = d["x"], d["y"], d["ts"], d["market"]
    old = ts < FIT_UNTIL
    model = recipe.fit(x[old], y[old], market[old], FEATURES, **PARAMS)
    moving = d["moving"]
    hour = one_per_hour(ts, market, moving)
    middle = (ts >= CORRECT_FROM) & (ts < CORRECT_UNTIL) & hour
    recipe.calibrate(model, x[middle], y[middle])
    late = ts >= V2_FROM_TS
    # Each simple rule may speak as often as the model did on the correction days.
    quiet = 1 - float((model.probability(x[middle]) >= SPEAK_AT).mean())
    cut = {f: float(np.quantile(np.nan_to_num(x[middle, FEATURES.index(f)], nan=-9), quiet))
           for f in RULES}
    model.info = {
        "generated_at": datetime.now(UTC).isoformat(timespec="seconds"),
        "fit_orders": int(old.sum()), "fit_until": FIT_UNTIL,
        "corrected_on": [CORRECT_FROM, CORRECT_UNTIL], "speak_at": SPEAK_AT,
        "later": report(model.probability(x[late]), y[late], ts[late], market[late], moving[late],
                        hour[late], x[late], cut),
        "typical": [float(v) for v in np.nanmedian(x[old], axis=0)]}
    path().parent.mkdir(parents=True, exist_ok=True)
    tmp = path().with_suffix(".tmp")
    joblib.dump(model, tmp)
    tmp.replace(path())
    config.eval_path("live_forecast_eval").write_text(json.dumps(
        {k: v for k, v in model.info.items() if k != "typical"}, indent=1))
    log(json.dumps(model.info, indent=1))
    return model.info


# --- live side -----------------------------------------------------------------------------------


def minute_table(fills: np.ndarray) -> dict[str, np.ndarray]:
    """One row per traded minute from fills in chain order: last price, dollars, trades."""
    minute = fills["ts"].astype(np.int64) // 60
    first = np.flatnonzero(np.r_[True, np.diff(minute) != 0])
    last = np.r_[first[1:], len(minute)] - 1
    return {"minute": minute[first], "price": fills["p"][last].astype(np.float64),
            "usd": np.add.reduceat(fills["usd"].astype(np.float64), first),
            "n": np.diff(np.r_[first, len(minute)]).astype(np.float64)}


def live_row(order: dict[str, float], ts: int, fills: np.ndarray, move_ends: np.ndarray,
             question: str | None) -> np.ndarray:
    """The inputs for one market at the time of its newest order. `order` holds that order's
    engine features; the rest comes from the market's own trades before that minute."""
    m = minute_table(fills)
    f = context.market_context(
        np.array([ts]), np.array([1]), m["minute"], m["price"], m["usd"], m["n"],
        np.zeros(len(m["minute"])), move_ends, np.nan)
    row = [order[c] for c in (*ORDER_INPUTS, "side_price_logit")]
    row += [float(f[c][0]) for c in CONTEXT_INPUTS]
    return np.array([*row, topic(question), (ts % 86_400) / 3600], np.float32)


class Forecaster:
    """The saved model, asked about many markets at once."""

    def __init__(self, model: recipe.ModelV2) -> None:
        self.model = model
        self.typical = np.array(model.info["typical"], np.float32)

    @classmethod
    def load(cls) -> Forecaster | None:
        return cls(joblib.load(path())) if path().exists() else None

    def probability(self, rows: list[np.ndarray]) -> np.ndarray:
        return self.model.probability(tidy(np.array(rows, np.float32)))

    def why(self, row: np.ndarray) -> list[list]:
        """What lifts this forecast: [reason, points of probability lost without it], largest
        first. "Without" means the inputs of that reason are set to their typical value."""
        x = np.repeat(tidy(np.array([row], np.float32)), len(WHY) + 1, axis=0)
        for k, names in enumerate(WHY.values(), 1):
            for n in names:
                x[k, FEATURES.index(n)] = self.typical[FEATURES.index(n)]
        p = self.model.probability(x)
        drop = [(key, float(p[0] - p[k])) for k, key in enumerate(WHY, 1)]
        return [[k, round(v, 3)] for k, v in sorted(drop, key=lambda d: -d[1]) if v >= 0.02][:3]


def facts(row: np.ndarray) -> dict:
    """The readable numbers behind a row: trades and dollars lately, and how much it swings."""
    v = dict(zip(FEATURES, row.astype(float).tolist(), strict=True))
    n24, n10 = np.expm1(v["log_n_24h"]), np.expm1(v["log_n_10m"])
    return {"trades_10m": round(n10), "trades_usual_10m": round(n24 / 144, 1),
            "usd_1h": round(float(np.expm1(v["log_usd_1h"]))),
            "swing_1h": round(v["vol_1h"], 3), "swing_24h": round(v["vol_24h"], 3)}

