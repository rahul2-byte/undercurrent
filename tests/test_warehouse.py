"""Warehouse build tests: stats, yes_price, focus rule, winners, bars."""

from __future__ import annotations

import duckdb
import pytest
from conftest import B

from undercurrent import config


@pytest.fixture
def con(warehouse):
    c = duckdb.connect(str(config.warehouse_path()), read_only=True)
    yield c
    c.close()


def test_summary_counts(warehouse):
    assert warehouse["markets"] == 5  # m6 never traded; out-of-window row ignored
    assert warehouse["focus_markets"] == 4
    assert warehouse["trades"] == 4 + 2 + 1 + 5 + 2
    assert warehouse["bars_5m"] > 0


def test_yes_price_flips_token2(con):
    rows = dict(con.execute(
        "SELECT timestamp, yes_price FROM trades WHERE market_id = 'm1'").fetchall())
    assert rows[B + 10] == pytest.approx(0.40)  # token1: unchanged
    assert rows[B + 100] == pytest.approx(0.50)  # token2 at 0.50 -> 0.50
    assert rows[B + 310] == pytest.approx(0.70)  # token2 at 0.30 -> 0.70


def test_window_tag(con):
    got = dict(con.execute('SELECT market_id, "window" FROM market_stats').fetchall())
    assert got["m1"] == "election_2024"
    assert got["m5"] == "recent_2026"
    assert con.execute('SELECT count(*) FROM trades WHERE "window" IS NULL').fetchone()[0] == 1


def test_focus_rule_excludes_updown(con):
    focus = dict(con.execute("SELECT id, is_focus FROM markets").fetchall())
    assert focus["m4"] is False
    assert all(focus[m] for m in ("m1", "m2", "m3", "m5"))


def test_winner_parsing(con):
    winners = dict(con.execute("SELECT id, winner FROM markets").fetchall())
    assert winners["m2"] == "Yes"
    assert winners["m3"] == "No"
    assert winners["m1"] is None  # still open, prices 0.6/0.4


def test_market_stats(con):
    s = con.execute("SELECT * FROM market_stats WHERE market_id = 'm1'").fetchone()
    cols = [d[0] for d in con.description]
    s = dict(zip(cols, s, strict=True))
    assert s["n_trades"] == 4
    assert s["usd_volume"] == pytest.approx(240.0)
    assert s["first_ts"] == B + 10 and s["last_ts"] == B + 310
    assert s["n_unique_wallets"] == 4  # a1, a2, b1, b2
    assert s["last_yes_price"] == pytest.approx(0.70)


def test_bars_5m(con):
    bars = con.execute(
        "SELECT bucket_ts, open, high, low, close, vwap, usd_volume, n_trades "
        "FROM bars WHERE market_id = 'm1' ORDER BY bucket_ts").fetchall()
    assert len(bars) == 2
    t, o, h, lo, c, vwap, usd, n = bars[0]
    assert t == B and (o, h, lo, c) == (pytest.approx(0.4), 0.6, 0.4, pytest.approx(0.6))
    assert vwap == pytest.approx((40 + 50 + 120) / 400) and usd == 210 and n == 3
    assert bars[1][0] == B + 300 and bars[1][4] == pytest.approx(0.70)


def test_bars_exclude_non_focus(con):
    assert con.execute("SELECT count(*) FROM bars WHERE market_id = 'm4'").fetchone()[0] == 0


def test_rebuild_is_repeatable(data_dir):
    from undercurrent.warehouse.build import build_warehouse

    first = build_warehouse()
    second = build_warehouse()
    assert first["trades"] == second["trades"]


def test_build_refuses_when_disk_is_low(data_dir, monkeypatch):
    from undercurrent.warehouse import build

    monkeypatch.setattr(build, "MIN_FREE_GB", 10**9)
    with pytest.raises(RuntimeError, match="free on"):
        build.build_warehouse()
    assert not config.warehouse_path().exists()


def test_failed_build_cleans_up(data_dir, monkeypatch):
    from undercurrent.warehouse import build

    def boom(con, spill):
        (spill / "spill.tmp").write_text("x")
        raise KeyboardInterrupt  # like Ctrl-C in the middle of a build

    monkeypatch.setattr(build, "_build", boom)
    with pytest.raises(KeyboardInterrupt):
        build.build_warehouse()
    assert not (data_dir / "duckdb_tmp").exists()
    assert not list(data_dir.glob("*.building*"))
    assert not config.warehouse_path().exists()
