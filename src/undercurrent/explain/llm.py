"""The LLM layer: Claude Haiku 5.5 writes the explanation from the evidence pack, under checks.

Complete and tested with a fake client, but not run for real (no credentials yet). Design:

* Structured output. The reply must match the `LLMExplanation` JSON schema (output_config.format),
  so there is no free-text parsing. We call `messages.create` and validate the text ourselves
  instead of `messages.parse`, because `parse` validates inside the call: a reply cut off at
  max_tokens raises before we can read `stop_reason`. Our order is: stop_reason first
  (refusal, max_tokens), then validation. The same code handles synchronous and batch results.
* Citations are evidence ids inside the JSON, not the API's citations feature (which cannot be
  combined with structured outputs). grounding.py checks them on every output.
* No temperature/top_p/top_k (non-default values are rejected by this model) and no prefill.
* effort "low": the model gets pre-computed lead-time and flow facts and only has to write 2-3
  grounded sentences and choose among three labels; extra reasoning budget buys little there,
  and the grounding checker, not the model's care, is what we rely on. The default is medium;
  raise it only if hand labels show low-effort drivers disagreeing with the facts.
* Prompt caching: the stable instructions are the `system` block with cache_control. The block
  is about 0.75k tokens (2.9k characters); the docs list a 512-token minimum for this model
  family, so it should qualify, but that is unverified until a real call shows
  cache_read_input_tokens > 0. The per-move evidence (user message) is never cached, since
  each move's differs.
* Batch (50% cheaper) for the full run, synchronous calls for `--limit` trials. Batch results
  arrive in any order and are matched by custom_id = move_id.
* Errors, specific to general: AuthenticationError (stop, tell the user how to log in),
  RateLimitError (stop; the SDK already retried), APIStatusError (record, continue),
  APIConnectionError (record, continue).
"""

from __future__ import annotations

import json
import time
from collections.abc import Iterable
from typing import Literal

from pydantic import BaseModel, Field

from undercurrent import config
from undercurrent.explain import grounding

MODEL = "claude-haiku-5-5"
EFFORT = "low"
MAX_TOKENS = 2000
PRICE_IN_PER_M = 0.10  # USD per million input tokens (prompts up to 100k tokens)
PRICE_OUT_PER_M = 0.50
BATCH_DISCOUNT = 0.5
CHARS_PER_TOKEN = 4.0  # rough: English + JSON
EXPECTED_OUT_TOKENS = 600  # the schema's output is a short JSON; thinking at low effort is small
NO_CREDENTIALS = ("No Anthropic credentials found. Run `ant auth login` (browser sign-in) or "
                  "set ANTHROPIC_API_KEY, then rerun. Use --dry-run to see the requests and "
                  "cost estimate without credentials.")


class TimelineItem(BaseModel):
    ts: int = Field(description="Unix seconds UTC, copied from an evidence item's timestamp")
    claim: str = Field(description="One short factual sentence")
    evidence_ids: list[str] = Field(description="Ids from the evidence that support this claim")


class LLMExplanation(BaseModel):
    summary: str = Field(description="At most 3 sentences; cite evidence ids as [id]")
    driver: Literal["news", "flow", "unclear"]
    confidence: Literal["low", "medium", "high"]
    timeline: list[TimelineItem]
    caveats: list[str]


SYSTEM_PROMPT = """\
You explain why one prediction-market price moved, using only the evidence pack the user gives you.
The pack comes from public trade data and the GDELT news index. You are an analyst writing a short,
careful, checkable note; you are not guessing at hidden motives.

Evidence ids. Every item in the pack has an `id` (move:..., trade:..., order:..., wallet:...,
news:..., persist:...). Cite only ids that appear in the pack, written as [id] in the summary and
listed in `evidence_ids` of each timeline entry. Never invent an id, a URL, an outlet or a number.

Driver. Choose exactly one:
- "news": a relevant article was seen before the move started, or within the timing margin after
  it (see `facts.trading_before_news` = false and `facts.has_relevant` = true), and its title
  plausibly concerns the market's question.
- "flow": trading clearly started before the first relevant article GDELT saw
  (`facts.trading_before_news` = true), or no relevant article was seen at all, AND there were
  unusual same-direction orders before the move (`facts.flow_signal` = true).
- "unclear": anything else. Choose "unclear" whenever the evidence does not clearly support news
  or flow: no news coverage (`news.coverage` is not "gdelt"), only weak or off-topic titles,
  little pre-move flow, or conflicting signals. "unclear" is a correct, valued answer.
Use the pre-computed `facts` for lead time and flow; do not recompute them. `facts.lead_min` is
minutes from the move's start trade to the first relevant article seen (positive = article later).

Time. Trade and order times are exact (UTC seconds, block and log index). News times are GDELT
`seen` times: quantised to 15 minutes and at or after publication, so they carry about +/- 15
minutes of uncertainty, and an article may have been published earlier than it was seen. State
"before" or "after" in relation to news only when the gap clearly exceeds that.

Timeline. 2 to 6 entries in time order. Each `ts` must be copied from the timestamp of an
evidence item you cite in that entry (a trade, order, news item, or the move's start or end).
Do not give a timestamp for an entry that cites only wallets.

Summary. At most 3 sentences: what moved and when, what the evidence says about the driver, and
how much of the move held. Plain wording.

Confidence. "high" only with a strong title match, a clear time order and a persistent move;
"low" when the evidence is thin; otherwise "medium".

Wording rules. The words "unusual" and "anomalous" describe orders and wallets; never use
"insider" or any accusation about a wallet or person. A statistical edge or an unusual score is
not proof of anything; say so in `caveats` when you rely on one. Wallet evidence is limited to
each wallet's share and USD volume in the move. Mention the main limits of the
evidence in `caveats` (for example: GDELT coverage, keyword matching on titles, a single
article), at most 3 short items.

Reply only with the JSON object that matches the required schema."""


def evidence_for_llm(pack: dict) -> dict:
    """The compact, id-bearing view of a pack that the model sees (no free text it can't cite)."""
    mv, e = pack["move"], pack["rule_explanation"]
    news = pack["news"]
    path = pack["price_path"]
    step = max(1, len(path) // 48)
    return {
        "move": {k: mv[k] for k in ("id", "question", "event_title", "kind", "direction",
                                    "start_ts", "end_ts", "p_before", "p_end", "delta_pp", "z",
                                    "horizon_min", "usd_volume", "n_trades", "n_wallets",
                                    "p_1h", "p_6h", "p_6h_observed", "retained")},
        "start_trade": pack["start_trade"],
        "persistence_ids": [f"persist:{pack['move_id']}:1h", f"persist:{pack['move_id']}:6h"],
        "price_path_ts_p": path[::step],
        "news": {"coverage": news["coverage"], "query": news.get("query"),
                 "items": [{k: i[k] for k in ("id", "seen_ts", "lead_s", "title", "domain",
                                              "match", "score")} for i in news["items"]]},
        "facts": {k: v for k, v in e["facts"].items()},
        "pre_move_orders": [{k: o[k] for k in ("id", "ts", "usd", "price", "score_a", "prob_b",
                                               "minutes_before", "reasons")}
                            for o in pack["orders"]],
        # Only what was observable in the move itself. Trader scores (edge, q, unusual
        # percentile) and wash share are computed over whole periods, so they carry hindsight;
        # they stay on the website with a caveat but are not given to the model.
        "top_wallets": [{k: w[k] for k in ("id", "share", "usd_volume")}
                        for w in pack["wallets"]],
        "related_moves": pack["related_moves"],
    }


def build_params(pack: dict) -> dict:
    """The exact request body (also what a batch entry and the dry-run payload contain)."""
    user = ("Evidence pack (JSON). Timestamps are unix seconds UTC.\n"
            + json.dumps(evidence_for_llm(pack), separators=(",", ":"), sort_keys=True))
    return {
        "model": MODEL,
        "max_tokens": MAX_TOKENS,
        "system": [{"type": "text", "text": SYSTEM_PROMPT,
                    "cache_control": {"type": "ephemeral"}}],
        "messages": [{"role": "user", "content": user}],
        "output_config": {"effort": EFFORT, "format": {"type": "json_schema",
                                                       "schema": response_schema()}},
    }


def response_schema() -> dict:
    try:  # the SDK's own transform makes the schema acceptable to structured outputs
        from anthropic.lib._parse._transform import transform_schema

        return transform_schema(LLMExplanation)
    except Exception:  # pragma: no cover - private helper moved: fall back to plain pydantic
        s = LLMExplanation.model_json_schema()
        s["additionalProperties"] = False
        return s


def estimate_cost(params_list: Iterable[dict]) -> dict:
    n, chars = 0, 0
    for p in params_list:
        n += 1
        chars += sum(len(b["text"]) for b in p["system"]) + sum(
            len(m["content"]) for m in p["messages"]) + len(json.dumps(p["output_config"]))
    in_tok = chars / CHARS_PER_TOKEN
    out_tok = n * EXPECTED_OUT_TOKENS
    sync = in_tok / 1e6 * PRICE_IN_PER_M + out_tok / 1e6 * PRICE_OUT_PER_M
    return {"n_requests": n, "est_input_tokens": round(in_tok), "est_output_tokens": round(out_tok),
            "usd_sync": round(sync, 4), "usd_batch": round(sync * BATCH_DISCOUNT, 4),
            "usd_per_move_sync": round(sync / n, 6) if n else None,
            "assumptions": f"{CHARS_PER_TOKEN:g} chars/token, {EXPECTED_OUT_TOKENS} output "
                           f"tokens/move, ${PRICE_IN_PER_M}/${PRICE_OUT_PER_M} per million "
                           "in/out, no cache hits (caching would lower the input side)"}


# ---- calling ---------------------------------------------------------------------------------

class CredentialsError(RuntimeError):
    pass


class StopRun(RuntimeError):
    """A failure that makes continuing pointless (bad credentials, rate limit)."""


def make_client():
    import anthropic

    try:
        return anthropic.Anthropic()
    except (anthropic.AnthropicError, TypeError) as e:
        raise CredentialsError(NO_CREDENTIALS) from e


def _usage(msg) -> dict:
    u = getattr(msg, "usage", None)
    return {k: getattr(u, k, None) for k in ("input_tokens", "output_tokens",
                                            "cache_read_input_tokens",
                                            "cache_creation_input_tokens")} if u else {}


def record_from_message(msg, pack: dict, via: str) -> dict:
    """Message -> stored record. stop_reason is checked before the text is validated."""
    rec = {"move_id": pack["move_id"], "model": getattr(msg, "model", MODEL), "via": via,
           "created_at": int(time.time()), "stop_reason": getattr(msg, "stop_reason", None),
           "request_id": getattr(msg, "_request_id", None), "usage": _usage(msg),
           "output": None, "grounding": None, "status": "ok"}
    if rec["stop_reason"] == "refusal":
        rec["status"] = "refusal"
        det = getattr(msg, "stop_details", None)
        rec["error"] = getattr(det, "category", None) or "refusal"
        return rec
    if rec["stop_reason"] == "max_tokens":
        rec["status"] = "max_tokens"
        return rec
    text = "".join(b.text for b in msg.content if getattr(b, "type", None) == "text")
    try:
        out = LLMExplanation.model_validate_json(text)
    except ValueError as e:  # pydantic.ValidationError is a ValueError
        rec["status"] = "parse_error"
        rec["error"] = str(e)[:300]
        return rec
    expl = out.model_dump()
    g = grounding.check(expl, pack)
    rec["output"] = {**expl, "timeline": g["clean_timeline"]}  # ungrounded entries dropped
    rec["output_raw_timeline_len"] = len(out.timeline)
    rec["grounding"] = {k: v for k, v in g.items() if k != "clean_timeline"}
    if len([s for s in out.summary.replace("?", ".").split(".") if s.strip()]) > 3:
        rec["grounding"]["flags"].append("summary longer than 3 sentences")
        rec["grounding"]["ok"] = False
    return rec


def call_one(client, pack: dict) -> dict:
    import anthropic

    try:
        msg = client.messages.create(**build_params(pack))
    except anthropic.AuthenticationError as e:
        raise StopRun(NO_CREDENTIALS) from e
    except anthropic.RateLimitError as e:
        raise StopRun("Rate limited even after the SDK's retries; wait and rerun "
                      "(finished moves are kept).") from e
    except anthropic.APIStatusError as e:
        return _error_record(pack, "api_error", f"HTTP {e.status_code}: {e.message}")
    except anthropic.APIConnectionError as e:
        return _error_record(pack, "connection_error", str(e))
    return record_from_message(msg, pack, "sync")


def _error_record(pack: dict, status: str, error: str, via: str = "sync") -> dict:
    return {"move_id": pack["move_id"], "model": MODEL, "via": via, "status": status,
            "error": error[:300], "created_at": int(time.time()), "output": None,
            "grounding": None, "usage": {}, "stop_reason": None, "request_id": None}


def run_sync(client, packs: list[dict], save=None, log=print) -> list[dict]:
    out = []
    for i, p in enumerate(packs, 1):
        rec = call_one(client, p)
        out.append(rec)
        if save:
            save(rec)
        log(f"{i}/{len(packs)} {p['move_id']} {rec['status']}")
    return out


def submit_batch(client, packs: list[dict]) -> str:
    """One batch request per move; custom_id = move_id (results come back in any order)."""
    batch = client.messages.batches.create(
        requests=[{"custom_id": p["move_id"], "params": build_params(p)} for p in packs])
    return batch.id


def collect_batch(client, batch_id: str, packs_by_id: dict[str, dict]) -> list[dict] | None:
    """Records for a finished batch, or None while it is still processing."""
    b = client.messages.batches.retrieve(batch_id)
    if b.processing_status != "ended":
        return None
    out: dict[str, dict] = {}
    for entry in client.messages.batches.results(batch_id):
        pack = packs_by_id.get(entry.custom_id)
        if pack is None:
            continue
        r = entry.result
        if r.type == "succeeded":
            out[entry.custom_id] = record_from_message(r.message, pack, "batch")
        else:
            detail = getattr(getattr(r, "error", None), "error", None)
            out[entry.custom_id] = _error_record(
                pack, f"batch_{r.type}", str(getattr(detail, "message", r.type)), "batch")
    return [out[k] for k in sorted(out)]


# ---- storage and CLI -------------------------------------------------------------------------

def outputs_path():
    return config.explain_dir() / "llm_explanations.jsonl"


def read_outputs() -> list[dict]:
    p = outputs_path()
    if not p.exists():
        return []
    latest: dict[str, dict] = {}
    for line in p.read_text().splitlines():
        if line.strip():
            r = json.loads(line)
            latest[r["move_id"]] = r
    return list(latest.values())


def append_output(rec: dict) -> None:
    p = outputs_path()
    p.parent.mkdir(parents=True, exist_ok=True)
    with open(p, "a") as f:
        f.write(json.dumps(rec) + "\n")


def load_packs() -> list[dict]:
    import pyarrow.parquet as pq

    p = config.explain_dir() / "packs.parquet"
    if not p.exists():
        raise SystemExit("no packs yet: run `undercurrent explain-rules` first")
    return [json.loads(s) for s in pq.read_table(p).column("pack_json").to_pylist()]


def pick_packs(packs: list[dict], limit: int | None) -> list[dict]:
    """Moves with a GDELT search first (the explanation has news to weigh), biggest first."""
    ordered = sorted(packs, key=lambda p: (p["news"]["coverage"] != "gdelt",
                                           -p["move"]["usd_volume"], p["move_id"]))
    return ordered[:limit] if limit else ordered


def dry_run(packs: list[dict]) -> dict:
    d = config.explain_dir() / "llm_dry_run"
    d.mkdir(parents=True, exist_ok=True)
    params = [build_params(p) for p in packs]
    with open(d / "payloads.jsonl", "w") as f:
        for p, pr in zip(packs, params, strict=True):
            f.write(json.dumps({"custom_id": p["move_id"], "params": pr}) + "\n")
    est = estimate_cost(params)
    (d / "cost_estimate.json").write_text(json.dumps(est, indent=1))
    return {**est, "payloads": str(d / "payloads.jsonl")}


def cli_explain_moves(limit: int | None, batch: bool, dry: bool, collect: str | None,
                      client=None, log=print) -> int:
    packs = pick_packs(load_packs(), limit)
    if dry:
        log(json.dumps(dry_run(packs), indent=1))
        return 0
    try:
        client = client or make_client()
        by_id = {p["move_id"]: p for p in load_packs()}
        if collect:
            recs = collect_batch(client, collect, by_id)
            if recs is None:
                log(f"batch {collect} is still processing; rerun --collect later")
                return 0
            for r in recs:
                append_output(r)
            log(f"stored {len(recs)} results from batch {collect}")
        elif batch:
            bid = submit_batch(client, packs)
            (config.explain_dir() / "llm_batch.json").write_text(
                json.dumps({"batch_id": bid, "n": len(packs), "submitted_at": int(time.time())}))
            log(f"submitted batch {bid} ({len(packs)} moves); collect with "
                f"`undercurrent explain-moves --collect {bid}`")
        else:
            run_sync(client, packs, save=append_output, log=log)
    except (CredentialsError, StopRun) as e:
        log(str(e))
        return 2
    return 0
