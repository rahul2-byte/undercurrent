"""Move endpoints against fixture derived data (parquet written in code), plus the pipeline
pieces that touch DuckDB. Nothing here reads the real data directory."""

from __future__ import annotations

import json

import pyarrow as pa
import pyarrow.parquet as pq
import pytest
from conftest import B

from undercurrent import config
from undercurrent.moves import run
from undercurrent.moves.core import MoveParams


def move(move_id, market_id, **kw):
    base = {
        "move_id": move_id, "market_id": market_id, "window": "election_2024",
        "direction": "up", "kind": "information",
        "start_ts": B + 10, "start_block": (B + 10) // 2, "start_log_index": 1,
        "end_ts": B + 310, "p_before": 0.40, "p_end": 0.70, "delta_pp": 30.0,
        "delta_logit": 1.2, "z": 9.0, "horizon_min": 30, "usd_volume": 240.0, "n_trades": 4,
        "n_wallets": 4, "p_1h": 0.68, "p_6h": 0.66, "p_6h_observed": True, "retained": 0.87,
        "start_method": "band",
    }
    base.update(kw)
    return base


MOVES = [
    move("aaaa000000000001", "m1"),
    move("aaaa000000000002", "m1", direction="down", kind="reverted", delta_pp=-12.0, z=7.5,
         start_ts=B + 5000, start_block=(B + 5000) // 2, end_ts=B + 5600, retained=0.1),
    move("aaaa000000000003", "m2", kind="resolution", delta_pp=45.0, z=20.0,
         window="recent_2026", start_ts=B + 9000, start_block=(B + 9000) // 2, end_ts=B + 9100),
]


def write_moves(rows=MOVES):
    cols = run.MOVE_COLUMNS
    path = config.table_path("moves")
    path.parent.mkdir(parents=True, exist_ok=True)
    pq.write_table(pa.Table.from_pylist(rows, schema=pa.schema(cols)), path)


@pytest.fixture
def moves_client(client):
    write_moves()
    return client


def test_everything_works_without_derived_files(client):
    assert not config.table_path("moves").exists()
    page = client.get("/api/moves").json()
    assert page["total"] == 0 and page["items"] == []
    assert client.get("/api/markets/m1/moves").json() == {"market_id": "m1", "moves": []}
    assert client.get("/api/moves/aaaa000000000001").status_code == 404
    assert client.get("/api/eval/moves").status_code == 404
    assert client.get("/api/markets/nope/moves").status_code == 404


def test_feed_sorts_filters_and_pages(moves_client):
    c = moves_client
    page = c.get("/api/moves").json()
    assert page["total"] == 3
    assert [m["move_id"][-1] for m in page["items"]] == ["3", "1", "2"]  # by |delta_pp|
    assert page["items"][1]["question"] == "Will Alice win the 100% race?"
    assert [m["move_id"][-1] for m in c.get("/api/moves?sort=recent").json()["items"]] == \
        ["3", "2", "1"]
    assert [m["move_id"][-1] for m in c.get("/api/moves?sort=z").json()["items"]] == \
        ["3", "1", "2"]
    assert c.get("/api/moves?kind=reverted").json()["total"] == 1
    assert c.get("/api/moves?direction=down").json()["total"] == 1
    assert c.get("/api/moves?min_pp=20").json()["total"] == 2
    assert c.get("/api/moves?window=recent_2026").json()["total"] == 1
    assert c.get("/api/moves?q=BOB").json()["total"] == 1  # question of m2, case-insensitive
    assert c.get("/api/moves?q=100%25").json()["total"] == 2  # '%' is matched literally
    assert c.get("/api/moves?q=%25%25").json()["total"] == 0
    p2 = c.get("/api/moves?limit=1&offset=1").json()
    assert p2["total"] == 3 and len(p2["items"]) == 1 and p2["items"][0]["move_id"][-1] == "1"
    assert c.get("/api/moves?kind=bogus").status_code == 422
    assert c.get("/api/moves?limit=0").status_code == 422


def test_market_moves(moves_client):
    r = moves_client.get("/api/markets/m1/moves").json()
    assert [m["move_id"][-1] for m in r["moves"]] == ["1", "2"]  # chronological
    assert moves_client.get("/api/markets/m3/moves").json()["moves"] == []


def test_move_detail_wallets_trades_and_series(moves_client):
    d = moves_client.get("/api/moves/aaaa000000000001").json()
    assert d["move"]["start_log_index"] == 1 and d["market"]["id"] == "m1"
    assert d["total_usd"] == pytest.approx(240.0)
    w = d["top_wallets"]
    # a2: 120 + 30 USD, a1: 40 + 50 + 30, b2: 120, b1: 40 + 50 (ties broken by wallet name)
    assert [x["wallet"] for x in w] == ["0xa2", "0xa1", "0xb2", "0xb1"]
    assert w[0]["usd_volume"] == pytest.approx(150.0)
    assert w[0]["share"] == pytest.approx(150 / 240)
    net = {x["wallet"]: x["net_yes_tokens"] for x in w}
    assert net == {"0xa2": -100.0, "0xa1": -300.0, "0xb2": 200.0, "0xb1": 200.0}
    # every trade has a maker and a taker, so net YES over all wallets cancels out
    assert sum(net.values()) == pytest.approx(0.0)
    trades = d["first_trades"]
    assert [t["timestamp"] for t in trades] == [B + 10, B + 100, B + 200, B + 310]
    assert trades[0]["transaction_hash"].startswith("0xtx") and trades[0]["log_index"] == 1
    assert len(d["series"]) == 4 and d["series"][0]["t"] == ((B + 10) // 60) * 60
    assert all(0 < p["p"] < 1 for p in d["series"])
    assert moves_client.get("/api/moves/doesnotexist").status_code == 404


def test_detail_starts_at_the_exact_trade(moves_client):
    # Start trade = second trade of m1: the first one must not be counted.
    write_moves([move("bbbb000000000001", "m1", start_ts=B + 100, start_block=(B + 100) // 2)])
    d = moves_client.get("/api/moves/bbbb000000000001").json()
    assert d["total_usd"] == pytest.approx(200.0)
    assert d["first_trades"][0]["timestamp"] == B + 100


def test_eval_endpoint(moves_client):
    path = config.eval_path("moves_eval")
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps({"seed": 1, "injection": {"n_injections": 5}}))
    assert moves_client.get("/api/eval/moves").json()["injection"]["n_injections"] == 5


def test_universe_chunks_and_move_ids(warehouse, data_dir):
    prm = MoveParams(min_trades=3, min_usd=100.0)
    con = run.open_reader()
    pairs = run.universe(con, prm)
    con.close()
    # m1 has 4 trades / 240 USD in the election window; the other markets are too small
    assert [(p["market_id"], p["win"], p["n"]) for p in pairs] == [("m1", "election_2024", 4)]
    assert len(run.make_chunks(pairs * 3, max_trades=5)) == 3
    con = run.open_reader()
    tr = run.load_trades(con, pairs)[0]
    con.close()
    assert list(tr.ts) == [B + 10, B + 100, B + 200, B + 310]
    assert tr.p[1] == pytest.approx(0.5)  # a NO trade at 0.50 is a YES trade at 0.50
    assert run.move_id("m1", "w", 5, 7, "up") == run.move_id("m1", "w", 5, 7, "up")
    assert run.move_id("m1", "w", 5, 7, "up") != run.move_id("m1", "w", 5, 7, "down")


def test_disk_guard_refuses_to_start(warehouse, data_dir, monkeypatch):
    monkeypatch.setattr(run, "MIN_FREE_GB", 10**9)
    with pytest.raises(RuntimeError, match="free"):
        run.detect_moves(workers=1, log=lambda *_: None)


def test_detect_moves_leaves_the_warehouse_alone(warehouse, data_dir, monkeypatch):
    monkeypatch.setattr(run, "MIN_FREE_GB", 0)  # the test dir may be on a small tmpfs
    before = config.warehouse_path().stat().st_mtime_ns
    summary = run.detect_moves(workers=1, prm=MoveParams(min_trades=3, min_usd=100.0),
                               log=lambda *_: None)
    assert summary["pairs"] == 1 and summary["moves"] == 0  # four trades are no move
    assert config.table_path("moves").exists()  # an empty but valid file
    assert pq.read_table(config.table_path("moves")).num_rows == 0
    assert config.warehouse_path().stat().st_mtime_ns == before
