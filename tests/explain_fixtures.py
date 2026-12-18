"""Shared builders for the explainer tests: a synthetic evidence pack and news blocks."""

from __future__ import annotations

from undercurrent.explain.run import finish_pack

START = 1_793_700_000  # inside recent_2026
END = START + 1_800


def base_pack(orders=None, move_id="mv0000000000001", usd=10_000.0, retained=0.8) -> dict:
    return {
        "schema": 1, "move_id": move_id,
        "move": {"id": f"move:{move_id}", "market_id": "m1", "question": "Will Jerome Powell "
                 "resign?", "event_title": "Fed", "window": "recent_2026", "kind": "information",
                 "direction": "up", "start_ts": START, "end_ts": END, "p_before": 0.10,
                 "p_end": 0.35, "delta_pp": 25.0, "z": 9.0, "horizon_min": 30,
                 "usd_volume": usd, "n_trades": 80, "n_wallets": 30, "p_1h": 0.34, "p_6h": 0.30,
                 "p_6h_observed": True, "retained": retained, "market_wash_share": 0.0},
        "start_trade": {"id": "trade:900:5", "ts": START, "block": 900, "log_index": 5,
                        "method": "band"},
        "price_path": [[START - 600, 0.1], [START, 0.1], [END, 0.35]],
        "wallets": [{"id": "wallet:0xaaa", "wallet": "0xaaa", "usd_volume": 3000.0, "n_trades": 5,
                     "net_yes_tokens": 100.0, "share": 0.3, "n_orders": 40, "edge": 0.1,
                     "edge_lo": 0.0, "edge_hi": 0.2, "q_value": 0.5, "anomaly_pct": 0.95,
                     "reasons": [], "wash_share": 0.0, "cluster_id": None}],
        "orders": orders if orders is not None else [],
        "related_moves": [],
    }


def order(i=1, usd=4000.0, score_a=0.999, minutes_before=20.0):
    ts = START - int(minutes_before * 60)
    return {"id": f"order:880:{i}", "ts": ts, "block": 880, "log_index": i, "taker": "0xaaa",
            "usd": usd, "price": 0.11, "score_a": score_a, "prob_b": 0.2,
            "reasons": ["order size in the top 1%"], "minutes_before": minutes_before}


def article(i, lead_s, match="strong", title=None):
    return {"id": f"news:{i:010d}", "url": f"http://x/{i}", "title": title or f"Powell resigns {i}",
            "domain": "x.com", "seen_ts": START + lead_s, "lead_s": lead_s, "score": 0.9,
            "match": match, "matched": ["powell"]}


def news(items, coverage="gdelt", truncated=False):
    if coverage != "gdelt":
        return {"coverage": coverage, "items": []}
    items = sorted(items, key=lambda a: a["seen_ts"])
    strong = next((a for a in items if a["match"] == "strong"), None)
    return {"coverage": "gdelt", "query": "Powell resign", "window": [START - 86400, START + 21600],
            "n_articles": len(items), "truncated": truncated, "n_relevant_in_frame": len(items),
            "n_relevant_background": 0, "first_relevant": items[0] if items else None,
            "first_strong": strong, "items": items}


def pack(orders=None, items=(), coverage="gdelt", truncated=False, **kw) -> dict:
    return finish_pack(base_pack(orders, **kw), news(list(items), coverage, truncated))
