"""Assemble final packs: news + timeline + rule-based explanation + grounding, for every move.

Inputs: packs_base.jsonl (pack.py), the title-index matches (news/match.py) and the DOC cache.
Outputs in derived/explain:
  packs.parquet         move_id, pack_json  (sorted by move_id, small row groups, so the API can
                        read one pack without decoding the rest)
  explanations.parquet  one flat row per move for the feed, filters and the evaluation
Cheap and deterministic: rerun it after every GDELT pass.
"""

from __future__ import annotations

import json

import pyarrow as pa
import pyarrow.parquet as pq

from undercurrent import config
from undercurrent.explain import grounding, rules
from undercurrent.explain.assemble import build_news_block
from undercurrent.explain.facts import all_facts
from undercurrent.explain.pack import read_base_packs
from undercurrent.explain.timeline import build_timeline, headline
from undercurrent.news.match import read_matches

ROW_GROUP = 200


def finish_pack(base: dict, news: dict | None = None) -> dict:
    """News block (from the DOC cache unless given), timeline, headline, rules, grounding."""
    pack = {**base, "news": news if news is not None else build_news_block(base)}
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


def assemble_all(log=print) -> dict:
    bases = read_base_packs()
    matches = read_matches()
    packs = [finish_pack(b, build_news_block(b, matches))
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


__all__ = ["assemble_all", "finish_pack", "flat_row", "all_facts"]
