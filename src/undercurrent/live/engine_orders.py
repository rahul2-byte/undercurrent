"""Live order scoring: group fills into taker orders and score them with the saved trade models.

What: `group_orders` does in numpy what `trades.stages.fetch_orders` does in SQL (one taker, one
block, one market, one direction on the YES scale); `Scorer` computes the order features with
`trades.core.market_features` and `trades.stages.wallet_features`, scores them with the saved
`trade_models.joblib` and writes the reasons with `trades.core.build_reasons`.

Why this way: the live score must be the batch score. So every feature, model and reason comes
from the batch code, and only the grouping (which the batch job does in the database) is repeated
here; a test holds the two to the same result. Orders are scored once a minute rather than one by
one, because a scikit-learn call costs the same few milliseconds for 1 row or 5,000.

What the score means: `score_a` says how *unusual* an order is among training-period orders. It
does not predict a price move (docs/methods/trade-anomaly.md).
"""

from __future__ import annotations

import numpy as np

from undercurrent.live.engine_state import Market, window_of
from undercurrent.trades import core, stages
from undercurrent.trades.core import FEATURES_B, Orders
from undercurrent.trades.run import reason_inputs

NOTE = ("Unusual order: far from typical orders in size, timing or wallet history. "
        "The score does not predict price moves and says nothing about intent.")


def group_orders(
    market: np.ndarray, block: np.ndarray, taker: np.ndarray, ydir: np.ndarray, ts: np.ndarray,
    log: np.ndarray, price: np.ndarray, usd: np.ndarray, tok: np.ndarray, buys: np.ndarray,
) -> dict[str, np.ndarray]:
    """Fills of whole blocks into taker orders, sorted by (block, first log index).

    `row` is the index of one fill of each order, to look up strings such as the taker address."""
    order = np.lexsort((log, ydir, taker, market, block))
    m, b, t, d = market[order], block[order], taker[order], ydir[order]
    new = np.ones(len(order), bool)
    new[1:] = (m[1:] != m[:-1]) | (b[1:] != b[:-1]) | (t[1:] != t[:-1]) | (d[1:] != d[:-1])
    start = np.flatnonzero(new)
    n_fills = np.diff(np.append(start, len(order)))
    p, u, q = price[order], usd[order], tok[order]
    add = lambda x: np.add.reduceat(x, start)  # noqa: E731
    tok_sum = add(q)
    with np.errstate(invalid="ignore", divide="ignore"):
        vwap = np.where(tok_sum != 0, add(p * q) / tok_sum, add(p) / n_fills)
    total = add(u)
    out = {
        "market": m[start], "block": b[start], "taker": t[start], "direction": d[start],
        "ts": np.minimum.reduceat(ts[order], start), "first_log": log[order][start],
        "usd": total, "n_fills": n_fills, "vwap": vwap,
        "last_price": p[start + n_fills - 1],  # fills are sorted by log index inside an order
        "is_buy": 2 * add(np.where(buys[order], u, 0.0)) > total,
        "row": order[start],
    }
    by_chain = np.lexsort((out["first_log"], out["block"]))
    return {k: v[by_chain] for k, v in out.items()}


class Scorer:
    """Features and scores of the not yet scored orders of many markets in one go."""

    def __init__(self, models) -> None:
        self.models = models
        if models is not None:
            models.set_threads(1)

    def score(self, markets: list[Market]) -> dict | None:
        """Score every pending order of `markets`. Each market's pending orders are the newest
        rows of its order buffer. Returns one array per column, or None if there is nothing."""
        markets = [m for m in markets if m.pending]
        if not markets:
            return None
        feats: dict[str, list[np.ndarray]] = {}
        meta: list[tuple] = []
        owners: list[Market] = []
        for m in markets:
            o = m.orders.view()
            n = len(m.pending)
            first = len(o) - n
            ts64 = o["ts"].astype(np.int64)
            f = core.market_features(Orders(
                ts=ts64, okey=ts64,  # the order key only matters for the weak label
                usd=o["usd"], vwap=o["vwap"], last_price=o["last"],
                n_fills=o["nf"], direction=o["dir"], is_buy=o["buy"]), first=first)
            for name in (*stages.MARKET_FEATURES, *stages.HELPERS):
                feats.setdefault(name, []).append(f[name][first:])
            feats.setdefault("usd", []).append(o["usd"][first:].copy())
            feats.setdefault("vwap", []).append(o["vwap"][first:].copy())
            feats.setdefault("n_fills", []).append(o["nf"][first:].copy())
            feats.setdefault("direction", []).append(o["dir"][first:].copy())
            meta += m.pending
            owners += [m] * n
        # the same number types as the batch feature files, so the models see the same bits
        cols = {name: np.concatenate(v) for name, v in feats.items()}
        for name in (*stages.MARKET_FEATURES, *stages.HELPERS):
            cols[name] = cols[name].astype(np.float32)
        ts, block, first_log, prior_orders, prior_usd, prior_mkts, prior_here, age, taker = (
            list(x) for x in zip(*meta, strict=True))
        ts = np.array(ts, np.int64)
        windows = np.array([window_of(int(t)) for t in ts], dtype=object)
        num = lambda x: np.array(x, np.float64)  # noqa: E731
        wf = stages.wallet_features(windows, ts, num(prior_orders), num(prior_usd),
                                    num(prior_mkts), num(prior_here), num(age))
        cols.update(wf)
        cols["prior_orders"] = num(prior_orders).astype(np.float32)
        cols["age_s"] = num(age).astype(np.float32)
        x = np.column_stack([cols[c].astype(np.float32) for c in FEATURES_B])
        if self.models is None:
            score_a = prob_b = np.full(len(x), np.nan, np.float32)
        else:
            score_a = self.models.score_a(x)
            prob_b = self.models.calibrate(self.models.raw_b(x), "platt")
        offsets, values = core.build_reasons(reason_inputs(
            lambda name: cols[name].astype(np.float64), cols["wallet_known"]))
        cols.update(
            ts=ts, block=np.array(block, np.int64), log_index=np.array(first_log, np.int64),
            score_a=score_a, prob_b=prob_b)
        return {"cols": cols, "markets": owners, "taker": taker,
                "reasons": [values[offsets[i]:offsets[i + 1]] for i in range(len(ts))]}


def alert_of(res: dict, i: int, threshold: float, trader: dict | None) -> dict:
    """Payload, id and severity of the alert for row `i` of a scoring result."""
    c, m = res["cols"], res["markets"][i]
    usd, block, log = float(c["usd"][i]), int(c["block"][i]), int(c["log_index"][i])
    up = int(c["direction"][i]) > 0
    vwap = float(c["vwap"][i])
    return {
        "id": f"order:{m.mid}:{block}:{log}",
        "severity": 1 if usd < 5_000 else 2 if usd < 25_000 else 3,
        "payload": {
            "market_id": m.mid, "question": m.question, "ts": int(c["ts"][i]),
            "block_number": block, "log_index": log, "taker": res["taker"][i],
            "direction": "yes_up" if up else "yes_down", "usd": round(usd, 2),
            "yes_price": round(vwap, 4), "n_fills": int(c["n_fills"][i]),
            "unusual_score": round(float(c["score_a"][i]), 6), "threshold": round(threshold, 6),
            "pre_move_model_prob": round(float(c["prob_b"][i]), 5),
            "reasons": res["reasons"][i], "trader_score": trader, "note": NOTE,
        },
    }
