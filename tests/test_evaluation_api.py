"""The evaluation route: a file as it is, or a 404 that says how to make it."""

from __future__ import annotations

import json

import pytest

from undercurrent import config
from undercurrent.api.evaluation import FILES


@pytest.mark.parametrize("name", FILES)
def test_a_file_is_served_as_it_is(client, name):
    file, command = FILES[name]
    missing = client.get(f"/api/eval/{name}")
    assert missing.status_code == 404 and command in missing.json()["detail"]
    path = config.eval_path(file)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps({"window": "autumn_2026"}))
    assert client.get(f"/api/eval/{name}").json() == {"window": "autumn_2026"}
    path.write_text("{broken")
    assert client.get(f"/api/eval/{name}").status_code == 404


def test_only_known_names(client):
    assert client.get("/api/eval/nope").status_code == 404
