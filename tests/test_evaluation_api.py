"""The evaluation index endpoint, with fixture JSON files and with the files missing."""

from __future__ import annotations

import json

import pytest

from undercurrent import config


def _by_key(client):
    r = client.get("/api/eval")
    assert r.status_code == 200
    return {i["key"]: i for i in r.json()["items"]}


def test_all_missing(client):
    items = _by_key(client)
    assert list(items) == ["moves", "trade-anomaly", "traders", "wash"]
    assert all(not i["available"] and i["generated_at"] is None for i in items.values())
    assert items["wash"]["endpoint"] == "/api/eval/wash"
    assert items["moves"]["command"] == "undercurrent detect-moves"


def test_some_present_some_broken(client):
    path = config.moves_eval_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps({"generated_at": "2026-12-17T16:48:50+00:00"}))
    config.wash_eval_path().write_text("{not json")  # unreadable: reported as unavailable
    config.traders_eval_path().write_text(json.dumps({"no_timestamp": 1}))
    config.trade_eval_path().write_text(json.dumps([1, 2]))  # not an object
    items = _by_key(client)
    assert items["moves"]["available"] and items["moves"]["generated_at"].startswith("2026-12-17")
    assert not items["wash"]["available"]
    assert not items["traders"]["available"]
    assert not items["trade-anomaly"]["available"]
    # the individual endpoints still serve their files
    assert client.get("/api/eval/moves").json()["generated_at"].startswith("2026-12-17")


@pytest.mark.parametrize(("name", "file"), [
    ("unseen", "unseen_eval"), ("move-coming", "move_coming_check"),
    ("move-variant", "move_variant_eval"),
])
def test_results_made_by_scripts(client, name, file):
    missing = client.get(f"/api/eval/{name}")
    assert missing.status_code == 404 and "uv run scripts/" in missing.json()["detail"]
    path = config.derived_dir() / "eval" / f"{file}.json"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps({"window": "autumn_2026"}))
    assert client.get(f"/api/eval/{name}").json() == {"window": "autumn_2026"}
