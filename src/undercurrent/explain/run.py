"""Assemble final packs: news + timeline + rule-based explanation + grounding, for every move.

Inputs: packs_base.jsonl (pack.py) and the title-index matches (news/match.py).
Outputs in derived/explain:
  packs.parquet         move_id, pack_json  (sorted by move_id, small row groups, so the API can
                        read one pack without decoding the rest)
  explanations.parquet  one flat row per move, for the evaluation
The news block of a pack says how well the move was searched:
  coverage  gdelt         the window was searched in GDELT's raw 15-minute files
            not_searched  the title index does not cover the move
            no_query      the question gave no usable keywords
            too_general   the question has too few keywords for the title rule
  truncated files are missing around the move, so "no article seen" is not evidence
  items     up to 8 relevant headlines, always including the first one seen
  placebo   whether the rule also fires in windows unrelated to the move (news/assembly.py)
Why rules and not a language model: every sentence can be traced to a fact in the pack, and the
grounding check proves it. Cheap and deterministic, so it can be rerun at any time.
"""

from __future__ import annotations

import json

import pyarrow as pa
import pyarrow.parquet as pq

from undercurrent import config
from undercurrent.explain import grounding, rules
from undercurrent.explain.evaluate import evaluate
from undercurrent.explain.pack import build_base_packs, read_base_packs, write_base_packs
from undercurrent.explain.timeline import build_timeline, headline
from undercurrent.news.match import match_news, read_matches
from undercurrent.news.queries import build_query

ROW_GROUP = 200


def news_block(pack: dict, matches: dict[str, dict]) -> dict:
    """The matched news of a move, or why there is none."""
    if pack["move_id"] in matches:
        return matches[pack["move_id"]]
    mv = pack["move"]
    known = build_query(mv["question"], mv["event_title"]) is not None
    return {"coverage": "not_searched" if known else "no_query", "items": []}


def finish_pack(base: dict, news: dict) -> dict:
    """News block, timeline, headline, rules, grounding."""
    pack = {**base, "news": news}
    pack["timeline"] = build_timeline(pack)
    pack["headline"] = headline(pack)
    expl = rules.explain(pack)
    g = grounding.check(expl, pack)
    expl["grounding"] = {k: v for k, v in g.items() if k != "clean_timeline"}
    pack["rule_explanation"] = expl
    return pack


def flat_row(pack: dict) -> dict:
    mv, e = pack["move"], pack["rule_explanation"]
    f = e["facts"]
    g = e["grounding"]
    return {
        "move_id": pack["move_id"], "market_id": mv["market_id"], "window": mv["window"],
        "kind": mv["kind"], "direction": mv["direction"], "question": mv["question"],
        "event_title": mv["event_title"], "start_ts": mv["start_ts"],
        "delta_pp": mv["delta_pp"], "usd_volume": mv["usd_volume"],
        "driver": e["driver"], "rule": e["rule"], "coverage": pack["news"]["coverage"],
        "has_news": bool(f["has_relevant"]), "n_relevant": int(f["n_relevant"]),
        "lead_min": f["lead_min"], "trading_before_news": bool(f["trading_before_news"]),
        "flow_signal": bool(f["flow_signal"]), "n_unusual": int(f["n_unusual"]),
        "in_play": bool(f["in_play"]), "is_match": mv.get("match_start_ts") is not None,
        "unusual_usd": float(f["unusual_usd"]), "flow_ratio": float(f["flow_ratio"]),
        "truncated": bool(f["truncated"]),
        "news_source": pack["news"].get("source"),
        "citation_validity": g["citation_validity"],
        "timestamp_grounding": g["timestamp_grounding"],
        "driver_consistent": bool(g["driver_consistent"]),
        "n_citations": g["n_citations"], "n_timeline": g["n_timeline"],
        "n_timeline_grounded": g["n_timeline_grounded"],
    }


def assemble_all(bases: list[dict], matches: dict[str, dict], log=print) -> dict:
    packs = [finish_pack(b, news_block(b, matches))
             for b in sorted(bases, key=lambda p: p["move_id"])]
    d = config.explain_dir()
    d.mkdir(parents=True, exist_ok=True)
    tbl = pa.table({"move_id": [p["move_id"] for p in packs],
                    "pack_json": [json.dumps(p, separators=(",", ":")) for p in packs]})
    pq.write_table(tbl, d / "packs.parquet", row_group_size=ROW_GROUP, compression="zstd")
    rows = [flat_row(p) for p in packs]
    pq.write_table(pa.Table.from_pylist(rows), d / "explanations.parquet", compression="zstd")
    log(f"wrote {len(packs)} packs and explanations to {d}")
    return {"n": len(packs), "rows": rows, "packs": packs}


def explain_moves(log=print) -> dict:
    """The whole explainer: evidence from the warehouse, news, rules, checks, evaluation."""
    write_base_packs(build_base_packs())
    log(json.dumps(match_news(log=log)))
    res = assemble_all(read_base_packs(), read_matches(), log)
    out = evaluate(res["rows"], res["packs"])
    path = config.eval_path("explainer_eval")
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(out, indent=1))
    return {"eval": str(path), "drivers": out["driver_distribution"]["all"]}
