"""Explainer endpoints against fixture packs written in code; the pipeline's assemble and
evaluation steps are exercised on the same fixtures. Nothing reads the real data directory."""

from __future__ import annotations

import json

import pyarrow as pa
import pyarrow.parquet as pq
import pytest
from explain_fixtures import article, order, pack

from undercurrent import config
from undercurrent.explain import evaluate as ev
from undercurrent.explain.run import flat_row

PACKS = [
    pack(orders=[order()], items=[article(1, 45 * 60)], move_id="aa00000000000001"),  # flow
    pack(items=[article(2, -3600)], move_id="aa00000000000002"),  # news
    pack(coverage="not_searched", move_id="aa00000000000003"),  # unclear, no coverage
    pack(items=[article(3, 7200)], move_id="aa00000000000004"),  # unclear, no flow
]


def write_fixture(packs=PACKS):
    d = config.explain_dir()
    d.mkdir(parents=True, exist_ok=True)
    pq.write_table(pa.table({"move_id": [p["move_id"] for p in packs],
                             "pack_json": [json.dumps(p) for p in packs]}), d / "packs.parquet")


@pytest.fixture
def explain_client(client):
    write_fixture()
    return client


def test_everything_works_without_explainer_files(client):
    assert client.get("/api/moves/aa00000000000001/explanation").status_code == 404


def test_one_move_has_timeline_and_rule_explanation(explain_client):
    r = explain_client.get("/api/moves/aa00000000000001/explanation")
    assert r.status_code == 200
    body = r.json()
    assert body["rule_explanation"]["driver"] == "flow"
    assert body["headline"]["claim"] is True
    kinds = [e["kind"] for e in body["timeline"]]
    assert kinds.count("move_start") == 1 and "news" in kinds and "order" in kinds
    news_ev = next(e for e in body["timeline"] if e["kind"] == "news")
    assert news_ev["url"].startswith("http") and news_ev["uncertainty_s"] == 900
    assert body["news"]["items"][0]["lead_s"] == 45 * 60
    assert explain_client.get("/api/moves/nope/explanation").status_code == 404


def test_evaluation_numbers_on_fixtures(data_dir):
    rows = [flat_row(p) for p in PACKS]
    out = ev.evaluate(rows, PACKS)
    assert out["driver_distribution"]["all"] == {"flow": 1, "news": 1, "unclear": 2}
    cov = out["news_coverage"]
    assert cov["n_searched"] == 3 and cov["share_with_relevant_news"] == 1.0
    lt = out["lead_time"]
    # moves 1 and 4
    assert lt["share_trading_clearly_before_news"] == pytest.approx(2 / 3, abs=1e-3)
    assert lt["minutes_all_with_news"]["median"] == 45.0
    g = out["grounding_rule_based"]
    assert g["citation_validity"] == 1.0 and g["timestamp_grounding"] == 1.0
    assert g["driver_consistent"] == 1.0
