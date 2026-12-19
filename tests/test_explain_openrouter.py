"""OpenRouter provider against a fake HTTP transport: request shape, success, truncation,
refusal, 401 / 402 / 429, the money cap, resume, and where the key comes from. No network."""

from __future__ import annotations

import json

import pyarrow as pa
import pyarrow.parquet as pq
import pytest
from explain_fixtures import START, article, order, pack

from undercurrent import config
from undercurrent.explain import llm, openrouter

SECRET = "sk-or-test-not-a-real-key"


def good_output() -> dict:
    return {"summary": "YES rose after unusual buying [order:880:1].", "driver": "flow",
            "confidence": "low",
            "timeline": [{"ts": START, "claim": "start", "evidence_ids": ["trade:900:5"]}],
            "caveats": []}


def reply(content=None, finish="stop", cost=0.001, **message):
    msg = {"content": json.dumps(good_output()) if content is None else content, **message}
    data = {"id": "gen-1", "model": openrouter.MODEL,
            "choices": [{"finish_reason": finish, "message": msg}],
            "usage": {"prompt_tokens": 3000, "completion_tokens": 300, "cost": cost}}
    return 200, {}, json.dumps(data).encode()


def failure(status, headers=None, **error):
    return status, headers or {}, json.dumps({"error": {"code": status, "message": "nope",
                                                        **error}}).encode()


class Fake:
    def __init__(self, *replies):
        self.replies = list(replies)
        self.calls: list[tuple] = []
        self.sleeps: list[float] = []

    def __call__(self, url, headers, body):
        self.calls.append((url, headers, json.loads(body)))
        r = self.replies.pop(0) if len(self.replies) > 1 else self.replies[0]
        if isinstance(r, Exception):
            raise r
        return r


def client_for(fake):
    return openrouter.OpenRouterClient(SECRET, transport=fake, sleep=fake.sleeps.append)


@pytest.fixture
def p():
    return pack(orders=[order()], items=[article(1, 45 * 60)])


def test_request_shape_and_successful_record(p):
    fake = Fake(reply())
    rec = client_for(fake).call_one(p)
    url, headers, body = fake.calls[0]
    assert url == openrouter.URL and headers["Authorization"] == f"Bearer {SECRET}"
    assert body["model"] == "anthropic/claude-haiku-5.5" and body["max_tokens"] == 2000
    assert body["response_format"]["type"] == "json_schema"
    schema = body["response_format"]["json_schema"]["schema"]
    assert schema["additionalProperties"] is False
    assert body["provider"] == {"require_parameters": True,
                                "max_price": {"prompt": 0.10, "completion": 0.50}}
    assert body["messages"][0]["content"][0]["text"] == llm.SYSTEM_PROMPT
    assert "news:0000000001" in body["messages"][1]["content"]
    assert not {"temperature", "top_p", "top_k"} & set(body)
    assert rec["status"] == "ok" and rec["output"]["driver"] == "flow"
    assert rec["grounding"]["ok"] and rec["usage"]["cost_usd"] == 0.001
    assert SECRET not in json.dumps(rec) and SECRET not in repr(client_for(fake))


def test_truncated_refused_and_invalid_replies(p):
    assert client_for(Fake(reply('{"summary": "cu', "length"))).call_one(p)["status"] == \
        "max_tokens"
    assert client_for(Fake(reply("", "content_filter"))).call_one(p)["status"] == "refusal"
    r = client_for(Fake(reply("", "stop", refusal="I will not"))).call_one(p)
    assert (r["status"], r["error"]) == ("refusal", "I will not")
    assert client_for(Fake(reply("not json"))).call_one(p)["status"] == "parse_error"
    r = client_for(Fake(failure(403, metadata={"error_type": "refusal"}))).call_one(p)
    assert r["status"] == "refusal"


@pytest.mark.parametrize(("status", "words"), [(401, "rejected the key"), (402, "no credit"),
                                               (403, "refused the request")])
def test_key_credit_and_budget_errors_stop_the_run(p, status, words):
    fake = Fake(failure(status))
    with pytest.raises(llm.StopRun, match=words):
        client_for(fake).call_one(p)
    assert len(fake.calls) == 1


def test_429_waits_for_retry_after_then_succeeds_or_stops(p):
    fake = Fake(failure(429, {"Retry-After": "7"}), failure(402, {"retry-after": "3"}), reply())
    assert client_for(fake).call_one(p)["status"] == "ok" and fake.sleeps == [7.0, 3.0]
    fake = Fake(failure(429))
    with pytest.raises(llm.StopRun, match="rate limited"):
        client_for(fake).call_one(p)
    assert len(fake.calls) == openrouter.MAX_ATTEMPTS


def test_server_and_network_errors_are_recorded_per_move(p):
    r = client_for(Fake(failure(500))).call_one(p)
    assert r["status"] == "api_error" and "500" in r["error"]
    assert client_for(Fake(OSError("down"))).call_one(p)["status"] == "connection_error"
    r = client_for(Fake(failure(400))).call_one(p)
    assert r["status"] == "api_error" and r["model"] == openrouter.MODEL
    inside = (200, {}, json.dumps({"error": {"code": 502, "message": "upstream"}}).encode())
    assert client_for(Fake(inside, reply())).call_one(p)["status"] == "ok"


def test_attempts_without_a_cost_report_count_at_their_maximum(p):
    worst = openrouter.reserve_usd(p)
    rec = client_for(Fake(OSError("timed out"), failure(502), reply(cost=0.001))).call_one(p)
    assert rec["status"] == "ok"
    assert llm.message_cost(rec) == pytest.approx(0.001 + 2 * worst)
    rec = client_for(Fake(OSError(f"bad header {SECRET}"))).call_one(p)
    assert llm.message_cost(rec) == pytest.approx(openrouter.MAX_ATTEMPTS * worst)
    assert SECRET not in json.dumps(rec)


def test_worst_case_spending_stays_under_the_cap(data_dir):
    packs = packs_on_disk(40)
    worst = max(openrouter.reserve_usd(x) for x in packs)
    cap = 10 * openrouter.MAX_ATTEMPTS * worst
    fake = Fake(OSError("timed out"))  # every attempt of every move is lost, perhaps billed
    code, _ = run(fake, max_usd=cap)
    assert code == 2 and 0 < len(fake.calls) * worst <= cap * (1 + 1e-9)
    fake = Fake(reply(cost=worst))  # failed moves are tried again, at the dearest price
    code, _ = run(fake, max_usd=20 * worst)
    assert code == 2 and 0 < len(fake.calls) * worst <= 20 * worst * (1 + 1e-9)


def packs_on_disk(n=20):
    packs = [pack(orders=[order()], items=[article(1, 45 * 60)], move_id=f"mv{i:014d}")
             for i in range(n)]
    config.explain_dir().mkdir(parents=True)
    pq.write_table(pa.table({"move_id": [p["move_id"] for p in packs],
                             "pack_json": [json.dumps(p) for p in packs]}),
                   config.explain_dir() / "packs.parquet")
    return packs


def run(fake, limit=None, max_usd=5.0):
    lines: list[str] = []
    code = llm.cli_explain_moves(limit, False, False, None, client=client_for(fake),
                                 log=lines.append, provider="openrouter", max_usd=max_usd)
    return code, "\n".join(lines)


def test_run_resumes_and_respects_the_money_cap(data_dir):
    packs_on_disk()
    code, log = run(Fake(reply()), limit=5)
    assert code == 0 and len(llm.read_outputs()) == 5
    fake = Fake(reply(cost=0.01))
    code, log = run(fake, max_usd=0.1)  # 0.01 a call: stops before the 15 moves left
    assert code == 2 and "--max-usd" in log
    assert 8 <= len(fake.calls) <= 10 and len(llm.read_outputs()) == 5 + len(fake.calls)
    fake = Fake(reply())
    code, _ = run(fake)
    assert code == 0 and len(llm.read_outputs()) == 20
    fake = Fake(reply())
    assert run(fake)[0] == 0 and fake.calls == []  # nothing left


def test_a_stop_keeps_what_was_finished(data_dir):
    packs_on_disk(12)
    fake = Fake(reply(), reply(), failure(402))
    code, log = run(fake)
    assert code == 2 and "no credit" in log
    assert len(llm.read_outputs()) == 2 and SECRET not in log


def test_key_comes_from_env_or_dotenv(tmp_path, monkeypatch, data_dir):
    monkeypatch.delenv("OPENROUTER_API_KEY", raising=False)
    env = tmp_path / ".env"
    assert openrouter.find_key(env) is None
    env.write_text('# comment\nexport OPENROUTER_API_KEY="abc"\n')
    assert openrouter.find_key(env) == "abc"
    monkeypatch.setenv("OPENROUTER_API_KEY", "from-env")
    assert openrouter.find_key(env) == "from-env"
    assert llm.default_provider() == "openrouter"
    monkeypatch.delenv("OPENROUTER_API_KEY")
    monkeypatch.setattr(openrouter, "ENV_FILE", tmp_path / "none")
    assert llm.default_provider() == "anthropic"
    packs_on_disk(1)
    lines: list[str] = []
    assert llm.cli_explain_moves(1, False, False, None, log=lines.append,
                                 provider="openrouter") == 2
    assert "OPENROUTER_API_KEY" in lines[0]
