"""The LLM layer against a fake client: success, refusal, max_tokens, a hallucinated id caught by
the grounding checker, API errors, a shuffled batch, the dry run and the no-credentials message."""

from __future__ import annotations

import json
import random
from types import SimpleNamespace as NS

import anthropic
import httpx2
import pytest
from explain_fixtures import START, article, order, pack

from undercurrent import config
from undercurrent.explain import llm


def good_output(**kw) -> dict:
    out = {"summary": "YES rose after unusual buying [order:880:1]; news came later "
                      "[news:0000000001].",
           "driver": "flow", "confidence": "medium",
           "timeline": [{"ts": START, "claim": "The move starts.", "evidence_ids": ["trade:900:5"]},
                        {"ts": START - 1200, "claim": "A large unusual order.",
                         "evidence_ids": ["order:880:1"]}],
           "caveats": ["GDELT titles only."]}
    return {**out, **kw}


def msg(text=None, stop="end_turn", **kw):
    block = NS(type="text", text=text if text is not None else json.dumps(good_output()))
    return NS(content=[block], stop_reason=stop, model=llm.MODEL, _request_id="req_1",
              usage=NS(input_tokens=1500, output_tokens=300, cache_read_input_tokens=0,
                       cache_creation_input_tokens=1200), stop_details=kw.get("details"))


class FakeMessages:
    def __init__(self, replies):
        self.replies = list(replies)
        self.calls = []

    def create(self, **kw):
        self.calls.append(kw)
        r = self.replies.pop(0)
        if isinstance(r, Exception):
            raise r
        return r


def status_error(cls, code):
    req = httpx2.Request("POST", "https://api.anthropic.com/v1/messages")
    return cls("boom", response=httpx2.Response(code, request=req), body=None)


@pytest.fixture
def p():
    return pack(orders=[order()], items=[article(1, 45 * 60)])


def test_request_follows_the_model_rules(p):
    prm = llm.build_params(p)
    assert prm["model"] == "claude-haiku-5-5" and prm["max_tokens"] == 2000
    assert not {"temperature", "top_p", "top_k"} & set(prm)
    assert prm["messages"][-1]["role"] == "user"  # no assistant prefill
    assert prm["system"][0]["cache_control"] == {"type": "ephemeral"}
    assert prm["output_config"]["effort"] == "low"
    assert prm["output_config"]["format"]["type"] == "json_schema"
    assert "news:0000000001" in prm["messages"][0]["content"]  # ids are in the evidence
    assert json.dumps(prm)  # serialisable: the dry run and batch write it as JSON


def test_success_is_validated_and_grounded(p):
    client = NS(messages=FakeMessages([msg()]))
    rec = llm.call_one(client, p)
    assert rec["status"] == "ok" and rec["output"]["driver"] == "flow"
    assert rec["grounding"]["ok"] and rec["usage"]["output_tokens"] == 300
    assert rec["request_id"] == "req_1"


def test_refusal_and_max_tokens_are_checked_before_parsing(p):
    client = NS(messages=FakeMessages([
        msg(text="", stop="refusal", details=NS(category="cyber")),
        msg(text='{"summary": "cut off', stop="max_tokens")]))
    r1, r2 = llm.call_one(client, p), llm.call_one(client, p)
    assert (r1["status"], r1["error"], r1["output"]) == ("refusal", "cyber", None)
    assert (r2["status"], r2["output"]) == ("max_tokens", None)


def test_invalid_json_is_a_parse_error_not_a_crash(p):
    rec = llm.call_one(NS(messages=FakeMessages([msg(text='{"driver": "maybe"}')])), p)
    assert rec["status"] == "parse_error" and rec["output"] is None


def test_hallucinated_evidence_id_and_wrong_driver_are_flagged(p):
    bad = good_output(
        summary="Because of [news:9999999999].", driver="news",
        timeline=[{"ts": START, "claim": "ghost", "evidence_ids": ["news:9999999999"]},
                  {"ts": START, "claim": "real", "evidence_ids": ["trade:900:5"]}])
    rec = llm.call_one(NS(messages=FakeMessages([msg(text=json.dumps(bad))])), p)
    g = rec["grounding"]
    assert rec["status"] == "ok" and not g["ok"]
    assert g["n_valid_citations"] == 1 and g["n_citations"] == 3
    assert any("unknown evidence id" in f for f in g["flags"])
    assert not g["driver_consistent"]  # news claimed, but the article came 45 min after the start
    assert [t["claim"] for t in rec["output"]["timeline"]] == ["real"]  # ungrounded entry dropped


def test_error_chain_specific_to_general(p):
    with pytest.raises(llm.StopRun, match="ant auth login"):
        llm.call_one(NS(messages=FakeMessages([status_error(anthropic.AuthenticationError, 401)])),
                     p)
    with pytest.raises(llm.StopRun, match="Rate limited"):
        llm.call_one(NS(messages=FakeMessages([status_error(anthropic.RateLimitError, 429)])), p)
    rec = llm.call_one(NS(messages=FakeMessages([status_error(anthropic.InternalServerError,
                                                              500)])), p)
    assert rec["status"] == "api_error" and "500" in rec["error"]
    conn = anthropic.APIConnectionError(request=httpx2.Request("POST", "https://x"))
    assert llm.call_one(NS(messages=FakeMessages([conn])), p)["status"] == "connection_error"


def test_run_sync_saves_each_record(p):
    saved = []
    client = NS(messages=FakeMessages([msg(), msg()]))
    out = llm.run_sync(client, [p, p], save=saved.append, log=lambda m: None)
    assert len(out) == len(saved) == 2


class FakeBatches:
    def __init__(self, entries, status="ended"):
        self.entries, self.status, self.created = entries, status, None

    def create(self, requests):
        self.created = requests
        return NS(id="msgbatch_1")

    def retrieve(self, bid):
        return NS(processing_status=self.status)

    def results(self, bid):
        return iter(self.entries)


def test_batch_results_in_shuffled_order_are_matched_by_custom_id():
    packs = [pack(orders=[order()], items=[article(1, 45 * 60)], move_id=f"mv{i:014d}")
             for i in range(5)]
    entries = []
    for i, pk in enumerate(packs):
        # the claim differs per move so a mix-up by position would be visible
        out = good_output(summary=f"Move number {i} [trade:900:5]")
        entries.append(NS(custom_id=pk["move_id"], result=NS(type="succeeded",
                                                             message=msg(json.dumps(out)))))
    entries.append(NS(custom_id=packs[0]["move_id"].replace("0", "1"), result=NS(type="expired")))
    random.Random(7).shuffle(entries)
    client = NS(messages=NS(batches=FakeBatches(entries)))
    bid = llm.submit_batch(client, packs)
    sent = client.messages.batches.created
    assert bid == "msgbatch_1" and [r["custom_id"] for r in sent] == [p["move_id"] for p in packs]
    recs = llm.collect_batch(client, bid, {p["move_id"]: p for p in packs})
    by_id = {r["move_id"]: r for r in recs}
    assert len(by_id) == 5
    for i, pk in enumerate(packs):
        assert by_id[pk["move_id"]]["output"]["summary"] == f"Move number {i} [trade:900:5]"
        assert by_id[pk["move_id"]]["via"] == "batch"


def test_batch_not_finished_returns_none_and_failed_entries_are_recorded():
    pk = pack(move_id="mv00000000000001")
    c = NS(messages=NS(batches=FakeBatches([], status="in_progress")))
    assert llm.collect_batch(c, "b", {pk["move_id"]: pk}) is None
    err = NS(custom_id=pk["move_id"], result=NS(type="errored", error=NS(error=NS(message="bad"))))
    c = NS(messages=NS(batches=FakeBatches([err])))
    (rec,) = llm.collect_batch(c, "b", {pk["move_id"]: pk})
    assert rec["status"] == "batch_errored" and rec["error"] == "bad"


def test_cost_estimate_and_dry_run_write_payloads(data_dir, p):
    est = llm.estimate_cost([llm.build_params(p)] * 10)
    assert est["n_requests"] == 10
    assert est["usd_batch"] == pytest.approx(est["usd_sync"] / 2, abs=1e-4)  # 4-place rounding
    assert est["est_input_tokens"] > 10 * 800
    out = llm.dry_run([p])
    lines = (config.explain_dir() / "llm_dry_run" / "payloads.jsonl").read_text().splitlines()
    assert json.loads(lines[0])["custom_id"] == p["move_id"] and out["n_requests"] == 1


def test_cli_without_credentials_stops_with_a_clear_message(data_dir, p, monkeypatch):
    import pyarrow as pa
    import pyarrow.parquet as pq

    config.explain_dir().mkdir(parents=True)
    pq.write_table(pa.table({"move_id": [p["move_id"]], "pack_json": [json.dumps(p)]}),
                   config.explain_dir() / "packs.parquet")

    def no_client():
        raise llm.CredentialsError(llm.NO_CREDENTIALS)

    monkeypatch.setattr(llm, "make_client", no_client)
    monkeypatch.setattr(llm, "default_provider", lambda: "anthropic")
    lines: list[str] = []
    assert llm.cli_explain_moves(5, False, False, None, log=lines.append) == 2
    assert "ant auth login" in lines[0] and "ANTHROPIC_API_KEY" in lines[0]
    assert not (config.explain_dir() / "llm_explanations.jsonl").exists()
    # --dry-run needs no credentials at all
    assert llm.cli_explain_moves(5, False, True, None, log=lines.append) == 0
