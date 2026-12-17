"""API tests through FastAPI's TestClient against a warehouse built from the fixtures."""

from __future__ import annotations

import pytest
from conftest import HOUR, B


def test_health(client):
    r = client.get("/api/health")
    assert r.status_code == 200 and r.json()["status"] == "ok"


def test_overview(client):
    o = client.get("/api/overview").json()
    assert o["n_trades"] == 14
    assert o["n_markets"] == 5 and o["n_focus_markets"] == 4
    assert o["n_wallets"] >= 4
    assert {w["window"] for w in o["windows"]} == {"election_2024", "recent_2026"}
    assert o["top_markets"][0]["id"] == "m1"  # 240 USD, the most traded focus market
    assert all(m["is_focus"] for m in o["top_markets"])
    volumes = [m["usd_volume"] for m in o["top_markets"]]
    assert volumes == sorted(volumes, reverse=True)


def test_markets_default_hides_non_focus(client):
    page = client.get("/api/markets").json()
    ids = {m["id"] for m in page["items"]}
    assert page["total"] == 4 and "m4" not in ids


def test_markets_focus_false_shows_all(client):
    assert client.get("/api/markets?focus=false").json()["total"] == 5


def test_markets_search_is_case_insensitive_and_checks_event_title(client):
    by_question = client.get("/api/markets?q=ALICE").json()
    assert [m["id"] for m in by_question["items"]] == ["m1"]
    by_event = client.get("/api/markets?q=weather").json()
    assert [m["id"] for m in by_event["items"]] == ["m5"]


def test_markets_search_treats_percent_literally(client):
    assert client.get("/api/markets?q=100%25").json()["total"] == 1
    assert client.get("/api/markets?q=%25").json()["total"] == 1  # only m1 contains a '%'


def test_markets_window_filter(client):
    page = client.get("/api/markets?window=recent_2026").json()
    assert [m["id"] for m in page["items"]] == ["m5"]
    assert client.get("/api/markets?window=bogus").status_code == 422


def test_markets_sort_and_pagination(client):
    first = client.get("/api/markets?sort=volume&limit=2&offset=0").json()
    second = client.get("/api/markets?sort=volume&limit=2&offset=2").json()
    assert first["total"] == second["total"] == 4
    assert len(first["items"]) == 2 and len(second["items"]) == 2
    ids = [m["id"] for m in first["items"] + second["items"]]
    assert len(set(ids)) == 4  # no overlap between pages
    vols = [m["usd_volume"] for m in first["items"] + second["items"]]
    assert vols == sorted(vols, reverse=True)
    recent = client.get("/api/markets?sort=recent").json()["items"]
    assert recent[0]["id"] == "m5"  # latest last_ts
    by_trades = client.get("/api/markets?sort=trades").json()["items"]
    assert by_trades[0]["id"] == "m1"


def test_market_detail(client):
    m = client.get("/api/markets/m2").json()
    assert m["winner"] == "Yes" and m["closed"] is True
    assert m["n_trades"] == 2 and m["event_title"] == "Bob 2024"
    assert client.get("/api/markets/m1").json()["winner"] is None


def test_unknown_market_is_404(client):
    for path in ("", "/bars", "/trades"):
        assert client.get(f"/api/markets/nope{path}").status_code == 404


def test_bars_5m(client):
    r = client.get("/api/markets/m1/bars?interval=5m").json()
    assert r["interval"] == "5m" and [b["t"] for b in r["bars"]] == [B, B + 300]
    assert r["bars"][0]["vwap"] == pytest.approx(0.525)


def test_bars_1h_aggregates_5m(client):
    bars = client.get("/api/markets/m1/bars?interval=1h").json()["bars"]
    assert len(bars) == 1
    b = bars[0]
    assert b["t"] == HOUR
    assert (b["open"], b["close"]) == (pytest.approx(0.4), pytest.approx(0.7))
    assert (b["high"], b["low"]) == (pytest.approx(0.7), pytest.approx(0.4))
    assert b["usd_volume"] == pytest.approx(240) and b["n_trades"] == 4
    assert b["vwap"] == pytest.approx((40 + 50 + 120 + 70) / 500)


def test_bars_bad_interval(client):
    assert client.get("/api/markets/m1/bars?interval=1d").status_code == 422


def test_trades_newest_first_with_sides(client):
    r = client.get("/api/markets/m1/trades").json()
    ts = [t["timestamp"] for t in r["trades"]]
    assert ts == sorted(ts, reverse=True) and len(ts) == 4
    newest = r["trades"][0]
    assert newest["side"] == "NO" and newest["price"] == pytest.approx(0.30)
    assert newest["yes_price"] == pytest.approx(0.70)
    assert r["next_cursor"] is None  # fewer rows than limit: nothing older


def test_trades_pagination_across_a_shared_second(data_dir):
    """Many trades in one second, split over pages: no gaps, no repeats."""
    from conftest import _trade, _write
    from fastapi.testclient import TestClient

    from undercurrent.api.main import create_app
    from undercurrent.warehouse.build import build_warehouse

    # 7 trades in the same second (distinct log indexes), plus one older and one newer.
    extra = [_trade(B + 500, "m1", "0xa1", "0xb1", "token1", 0.5, 5.0, 10.0, log_index=i)
             for i in range(7)]
    extra += [_trade(B + 400, "m1", "0xa1", "0xb1", "token1", 0.5, 5.0, 10.0, log_index=1),
              _trade(B + 600, "m1", "0xa1", "0xb1", "token1", 0.5, 5.0, 10.0, log_index=1)]
    _write(data_dir / "raw" / "trades" / "part-00003.parquet", extra)
    build_warehouse()

    seen, cursor = [], None
    with TestClient(create_app()) as c:
        for _ in range(20):
            url = "/api/markets/m1/trades?limit=3" + (f"&cursor={cursor}" if cursor else "")
            page = c.get(url).json()
            seen += [(t["timestamp"], t["log_index"], t["transaction_hash"])
                     for t in page["trades"]]
            cursor = page["next_cursor"]
            if cursor is None:
                break
        assert c.get("/api/markets/m1/trades?cursor=garbage").status_code == 422
    assert len(seen) == len(set(seen)) == 4 + 9  # every m1 trade exactly once
    keys = [(t, i) for t, i, _ in seen]
    assert keys == sorted(keys, reverse=True)  # newest first, consistent order
