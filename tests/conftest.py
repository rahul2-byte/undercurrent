"""Test fixtures: a tiny fake dataset written as parquet, and a warehouse built from it.

Why: tests must never read the real 5 GB download, and must be fast. The numbers below are
chosen so expected bars, winners and wallet counts can be worked out by hand (see the
comments next to each trade).
"""

from __future__ import annotations

from datetime import datetime

import numpy as np
import pyarrow as pa
import pyarrow.parquet as pq
import pytest
from fastapi.testclient import TestClient

from undercurrent import config
from undercurrent.warehouse.build import build_warehouse

# 5-minute bucket start inside the election window (1730000100 is a multiple of 300).
B = 1_730_000_100
HOUR = (B // 3600) * 3600
R0 = config.WINDOW_BOUNDS["recent_2026"][0] + 1_000  # a moment inside the recent window

MARKET_COLS = [
    "id", "question", "slug", "condition_id", "token1", "token2", "answer1", "answer2",
    "closed", "active", "archived", "outcome_prices", "volume", "event_id", "event_slug",
    "event_title", "created_at", "end_date", "updated_at", "neg_risk",
]


def _market(id, question, slug, event_slug, event_title, closed=0, prices='["0.6","0.4"]',
            a1="Yes", a2="No"):
    ts = datetime(2024, 9, 1)
    return {
        "id": id, "question": question, "slug": slug, "condition_id": f"0xc{id}",
        "token1": f"t1-{id}", "token2": f"t2-{id}", "answer1": a1, "answer2": a2,
        "closed": closed, "active": 1 - closed, "archived": 0, "outcome_prices": prices,
        "volume": 1000.0, "event_id": f"e{id}", "event_slug": event_slug,
        "event_title": event_title, "created_at": ts, "end_date": ts, "updated_at": ts,
        "neg_risk": 0,
    }


def _trade(ts, market_id, maker, taker, side, price, usd, tokens, direction="BUY", log_index=1):
    return {
        "timestamp": ts, "block_number": ts // 2, "transaction_hash": f"0xtx{ts}{log_index}",
        "log_index": log_index, "contract": "CTF_EXCHANGE", "market_id": market_id,
        "condition_id": f"0xc{market_id}", "event_id": f"e{market_id}", "maker": maker,
        "taker": taker, "price": price, "usd_amount": usd, "token_amount": tokens,
        "maker_direction": "SELL" if direction == "BUY" else "BUY",
        "taker_direction": direction, "nonusdc_side": side, "asset_id": f"t-{market_id}-{side}",
    }


MARKETS = [
    # m1: normal open market, election window. Title has odd characters for the search test.
    _market("m1", "Will Alice win the 100% race?", "alice-wins", "race-2024", "Race 2024"),
    # m2: closed, answer1 ("Yes") won.
    _market("m2", "Will Bob resign?", "bob-resigns", "bob-2024", "Bob 2024",
            closed=1, prices='["1","0"]'),
    # m3: closed, answer2 ("No") won.
    _market("m3", "Will Carol run?", "carol-runs", "carol-2024", "Carol 2024",
            closed=1, prices="['0', '1']"),
    # m4: crypto 5-minute Up or Down market: must NOT be a focus market.
    _market("m4", "Bitcoin Up or Down - December 1, 5:00AM-5:05AM ET",
            "btc-updown-5m-1764583200", "btc-updown-5m-1764583200",
            "Bitcoin Up or Down - December 1, 5:00AM-5:05AM ET", a1="Up", a2="Down"),
    # m5: a normal market in the recent window.
    _market("m5", "Will it snow in July?", "snow-july", "weather-2026", "Weather 2026"),
    # m6: has no trades at all, so it must not appear in the warehouse.
    _market("m6", "Untraded market", "untraded", "none", "None"),
]

TRADES = [
    # m1, bucket B: yes-price path .40 (token1), .50 (token2 -> yes .50), .60 (token1)
    _trade(B + 10, "m1", "0xa1", "0xb1", "token1", 0.40, 40.0, 100.0),
    _trade(B + 100, "m1", "0xa1", "0xb1", "token2", 0.50, 50.0, 100.0, "SELL"),
    _trade(B + 200, "m1", "0xa2", "0xb2", "token1", 0.60, 120.0, 200.0),
    # m1, next bucket: token2 trade at 0.30 -> yes_price 0.70
    _trade(B + 310, "m1", "0xa2", "0xa1", "token2", 0.30, 30.0, 100.0),
    # m2 and m3: a couple of trades each
    _trade(B + 20, "m2", "0xa1", "0xb1", "token1", 0.90, 90.0, 100.0),
    _trade(B + 40, "m2", "0xa1", "0xb1", "token1", 0.95, 95.0, 100.0),
    _trade(B + 30, "m3", "0xa3", "0xb3", "token2", 0.80, 80.0, 100.0),
    # m4 (crypto up/down): 5 trades in the recent window
    *[_trade(R0 + i, "m4", "0xc1", "0xc2", "token1", 0.5, 10.0, 20.0, log_index=i)
      for i in range(5)],
    # m5: recent window
    _trade(R0, "m5", "0xa1", "0xb1", "token1", 0.20, 20.0, 100.0),
    _trade(R0 + 60, "m5", "0xa2", "0xb1", "token2", 0.70, 70.0, 100.0),
    # a row outside both windows must be ignored by the warehouse
    _trade(1_600_000_000, "m5", "0xzz", "0xzz", "token1", 0.5, 999.0, 999.0),
]


def _write(path, rows, columns=None):
    path.parent.mkdir(parents=True, exist_ok=True)
    table = pa.Table.from_pylist(rows, schema=None)
    pq.write_table(table, path)


@pytest.fixture
def data_dir(tmp_path, monkeypatch):
    """Fake data directory; UNDERCURRENT_DATA points at it for the whole test."""
    monkeypatch.setenv("UNDERCURRENT_DATA", str(tmp_path))
    # The test dir may be on a small tmpfs; the real 25 GB guard is tested separately.
    monkeypatch.setattr("undercurrent.warehouse.build.MIN_FREE_GB", 0)
    _write(tmp_path / "raw" / "markets.parquet", MARKETS)
    half = len(TRADES) // 2  # two parts, so the glob over several files is exercised
    _write(tmp_path / "raw" / "trades" / "part-00001.parquet", TRADES[:half])
    _write(tmp_path / "raw" / "trades" / "part-00002.parquet", TRADES[half:])
    return tmp_path


@pytest.fixture
def warehouse(data_dir):
    return build_warehouse()


@pytest.fixture
def client(warehouse):
    from undercurrent.api.main import create_app

    with TestClient(create_app()) as c:
        yield c


def weighted_mean_and_cluster_se(
    values: np.ndarray, weights: np.ndarray, clusters: np.ndarray
) -> tuple[float, float, float]:
    """The reference the vectorised wallet statistics are held to: USD-weighted mean, cluster-robust
    standard error and t, for one wallet's orders.

    theta = sum(w x) / sum(w). With cluster scores u_c = sum_{i in c} w_i (x_i - theta), the
    CR1 estimator is Var(theta) = G/(G-1) * sum_c u_c^2 / (sum w)^2, G = number of clusters.
    Returns (theta, se, t); se and t are NaN when there is a single cluster.
    """
    values = np.asarray(values, dtype=np.float64)
    weights = np.asarray(weights, dtype=np.float64)
    _, inv = np.unique(clusters, return_inverse=True)
    w_tot = weights.sum()
    theta = float((weights * values).sum() / w_tot)
    u = np.bincount(inv, weights=weights * (values - theta))
    g = len(u)
    if g < 2:
        return theta, float("nan"), float("nan")
    se = float(np.sqrt(g / (g - 1) * (u ** 2).sum()) / w_tot)
    return theta, se, (theta / se if se > 0 else float("nan"))
