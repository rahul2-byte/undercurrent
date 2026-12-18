"""Explainer endpoints against fixture packs written in code; the pipeline's assemble and
evaluation steps are exercised on the same fixtures. Nothing reads the real data directory."""

from __future__ import annotations

import csv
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
    pack(coverage="out_of_range", move_id="aa00000000000003"),  # unclear, no coverage
    pack(items=[article(3, 7200)], move_id="aa00000000000004"),  # unclear, no flow
]


def write_fixture(packs=PACKS):
    d = config.explain_dir()
    d.mkdir(parents=True, exist_ok=True)
    pq.write_table(pa.table({"move_id": [p["move_id"] for p in packs],
                             "pack_json": [json.dumps(p) for p in packs]}), d / "packs.parquet")
    pq.write_table(pa.Table.from_pylist([flat_row(p) for p in packs]), d / "explanations.parquet")


@pytest.fixture
def explain_client(client):
    write_fixture()
    return client


def test_everything_works_without_explainer_files(client):
    assert client.get("/api/explanations").json()["items"] == []
    assert client.get("/api/moves/aa00000000000001/explanation").status_code == 404
    assert client.get("/api/eval/explainer").status_code == 404


def test_one_move_has_timeline_rule_explanation_and_llm_placeholder(explain_client):
    r = explain_client.get("/api/moves/aa00000000000001/explanation")
    assert r.status_code == 200
    body = r.json()
    assert body["rule_explanation"]["driver"] == "flow"
    assert body["headline"]["claim"] is True
    kinds = [e["kind"] for e in body["timeline"]]
    assert kinds.count("move_start") == 1 and "news" in kinds and "order" in kinds
    news_ev = next(e for e in body["timeline"] if e["kind"] == "news")
    assert news_ev["url"].startswith("http") and news_ev["uncertainty_s"] == 900
    assert body["llm"]["status"] == "not_generated" and "not generated" in body["llm"]["note"]
    assert body["news"]["items"][0]["lead_s"] == 45 * 60
    assert explain_client.get("/api/moves/nope/explanation").status_code == 404


def test_llm_output_is_served_when_present(explain_client):
    rec = {"move_id": "aa00000000000001", "status": "ok", "model": "claude-haiku-5-5",
           "via": "sync", "created_at": 1,
           "output": {"summary": "s [move:mv0000000000001]", "driver": "flow",
                      "confidence": "low", "timeline": [], "caveats": []},
           "grounding": {"ok": True, "flags": []}}
    (config.explain_dir() / "llm_explanations.jsonl").write_text(json.dumps(rec) + "\n")
    body = explain_client.get("/api/moves/aa00000000000001/explanation").json()
    assert body["llm"]["status"] == "ok" and body["llm"]["explanation"]["driver"] == "flow"
    assert body["llm"]["explanation"]["grounding"]["ok"] is True
    feed = explain_client.get("/api/explanations?driver=flow").json()
    assert feed["items"][0]["llm_driver"] == "flow"


def test_feed_filters(explain_client):
    def ids(qs):
        r = explain_client.get("/api/explanations" + qs).json()
        return r["total"], {i["move_id"][-1] for i in r["items"]}

    assert ids("") == (4, {"1", "2", "3", "4"})
    assert ids("?driver=flow") == (1, {"1"})
    assert ids("?driver=unclear") == (2, {"3", "4"})
    assert ids("?has_news=true") == (3, {"1", "2", "4"})
    assert ids("?trading_before_news=true") == (2, {"1", "4"})
    assert ids("?min_lead_min=30") == (2, {"1", "4"})
    assert ids("?max_lead_min=0") == (1, {"2"})
    assert ids("?window=election_2024") == (0, set())
    assert ids("?q=powell")[0] == 4 and ids("?q=zzz")[0] == 0
    assert explain_client.get("/api/explanations?sort=lead").json()["items"][0]["lead_min"] == -60
    assert explain_client.get("/api/explanations?driver=bogus").status_code == 422


def test_eval_endpoint(explain_client):
    rows = [flat_row(p) for p in PACKS]
    res = ev.evaluate(rows, PACKS)
    ev.write_eval(res)
    body = explain_client.get("/api/eval/explainer").json()
    assert body["driver_distribution"]["all"] == {"flow": 1, "news": 1, "unclear": 2}
    assert body["llm"]["status"].startswith("pending credentials")


def test_evaluation_numbers_on_fixtures(data_dir):
    rows = [flat_row(p) for p in PACKS]
    out = ev.evaluate(rows, PACKS)
    cov = out["news_coverage"]
    assert cov["n_searched"] == 3 and cov["share_with_relevant_news"] == 1.0
    lt = out["lead_time"]
    # moves 1 and 4
    assert lt["share_trading_clearly_before_news"] == pytest.approx(2 / 3, abs=1e-3)
    assert lt["minutes_all_with_news"]["median"] == 45.0
    g = out["grounding_rule_based"]
    assert g["citation_validity"] == 1.0 and g["timestamp_grounding"] == 1.0
    assert g["driver_consistent"] == 1.0


def test_review_export_and_label_scoring(tmp_path):
    path = tmp_path / "review.csv"
    info = ev.export_review(PACKS, path, n=3)
    assert info["n"] == 3
    with open(path, newline="") as f:
        rows = list(csv.DictReader(f))
    assert {r["label_driver"] for r in rows} == {""}
    assert {"evidence_summary", "rule_driver", "rule_summary", "label_notes"} <= set(rows[0])
    assert ev.score_labels(path)["status"].startswith("pending labels")
    for r in rows:
        r["label_driver"] = r["rule_driver"]
    rows[0]["label_driver"] = "unclear" if rows[0]["rule_driver"] != "unclear" else "news"
    with open(path, "w", newline="") as f:
        w = csv.DictWriter(f, list(rows[0]))
        w.writeheader()
        w.writerows(rows)
    s = ev.score_labels(path)
    assert s["n_labeled"] == 3 and s["rules_accuracy"] == pytest.approx(2 / 3, abs=1e-3)
    assert s["llm_accuracy"] == "pending credentials"
