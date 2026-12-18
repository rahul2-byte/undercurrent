"""`explain-rules` / `eval-explainer`: assemble packs, evaluate, export the hand-label CSV."""

from __future__ import annotations

import json

from undercurrent.explain import evaluate as ev
from undercurrent.explain.llm import read_outputs
from undercurrent.explain.run import assemble_all


def _has_labels(path) -> bool:
    import csv

    if not path.exists():
        return False
    with open(path, newline="") as f:
        return any(r.get("label_driver", "").strip() for r in csv.DictReader(f))


def explain_rules(log=print) -> str:
    res = assemble_all(log)
    csv_path = ev.config_review_csv()
    if _has_labels(csv_path):
        log(f"{csv_path} already has labels: not overwritten")
        review = {"path": str(csv_path), "kept_existing": True}
    else:
        review = ev.export_review(res["packs"])
    out = ev.evaluate(res["rows"], res["packs"], read_outputs())
    path = ev.write_eval(out)
    return json.dumps({"eval": str(path), "review_csv": review,
                       "driver_distribution": out["driver_distribution"]["all"]}, indent=1)


def rescore() -> str:
    """Re-read the CSV labels and LLM outputs into explainer_eval.json (packs unchanged)."""
    p = ev.config.explainer_eval_path()
    out = json.loads(p.read_text())
    out["llm"] = ev.llm_summary(read_outputs())
    out["hand_labels"] = ev.score_labels(ev.config_review_csv(), read_outputs())
    ev.write_eval(out)
    return json.dumps(out["hand_labels"], indent=1)
