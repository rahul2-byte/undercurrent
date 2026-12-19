"""Offline tests of the RPC client and checkpoint, with a fake node.

What: range cutting, shrinking, rate limits, lagging and archive-limited nodes, and the
second-node audit of trade logs. Why: these paths
rarely happen on demand against real nodes, yet a gap or overlap would corrupt the trades.
"""

import gzip
import json
import threading
import time

import pytest

from undercurrent.live.chain import (
    Checkpoint,
    FairLock,
    HttpTransport,
    Node,
    RpcClient,
    RpcError,
)


def logs(low, high):
    return [{"blockNumber": hex(n), "logIndex": "0x0", "blockHash": f"h{n}"}
            for n in range(low, high + 1)]


class Fake:
    """Two nodes holding one log per block; `rules` can make either of them fail."""

    def __init__(self, head=1000):
        self.head = {"a": head, "b": head}
        self.calls: list[tuple] = []
        self.rules = {}

    def __call__(self, url, payload, timeout):
        request = json.loads(payload)
        method, params = request["method"], request["params"]
        self.calls.append((url, method, params))
        if url in self.rules:
            reply = self.rules[url](method, params)
            if reply is not None:
                return reply
        if method == "eth_blockNumber":
            return {"result": hex(self.head[url])}
        if method == "eth_getBlockByNumber":
            number = self.head[url] - 2 if params[0] == "finalized" else int(params[0], 16)
            return {"result": {"number": hex(number), "timestamp": hex(number * 2),
                               "hash": f"h{number}"}}
        low, high = int(params[0]["fromBlock"], 16), int(params[0]["toBlock"], 16)
        return {"result": logs(low, high)}

    def ranges(self, url=None):
        return [(int(p[0]["fromBlock"], 16), int(p[0]["toBlock"], 16))
                for u, m, p in self.calls if m == "eth_getLogs" and url in (None, u)]


class Clock:
    def __init__(self):
        self.now = 0.0
        self.slept = []

    def __call__(self):
        return self.now

    def sleep(self, seconds):
        self.slept.append(seconds)
        self.now += seconds


def client(fake, spans=(100, 50), **kw):
    clock = Clock()
    nodes = tuple(Node(u, s, s) for u, s in zip("ab", spans, strict=True))
    rpc = RpcClient(nodes, min_interval=0, transport=fake, sleep=clock.sleep, clock=clock, **kw)
    return rpc, clock


def blocks(logs):
    return [int(x["blockNumber"], 16) for x in logs]


def test_ranges_follow_each_other_without_gap_or_overlap():
    fake = Fake()
    rpc, _ = client(fake)
    assert blocks(rpc.get_logs("x", [], 1, 250)) == list(range(1, 251))
    assert fake.ranges() == [(1, 100), (101, 200), (201, 250)]


def test_too_large_a_range_is_halved():
    fake = Fake()
    fake.rules["a"] = lambda m, p: ({"error": {"message": "exceed maximum block range"}}
                                    if m == "eth_getLogs" and
                                    int(p[0]["toBlock"], 16) - int(p[0]["fromBlock"], 16) >= 30
                                    else None)
    rpc, _ = client(fake)
    assert blocks(rpc.get_logs("x", [], 1, 120)) == list(range(1, 121))


def test_rate_limit_is_honoured_and_the_other_node_used():
    fake = Fake()
    fake.rules["a"] = lambda m, p: {"error": {"code": -32005, "message": "rate limit"}}
    rpc, clock = client(fake)
    assert blocks(rpc.get_logs("x", [], 1, 100)) == list(range(1, 101))
    assert rpc.stats["rate_limited"] == 1
    assert [u for u, m, _ in fake.calls if m == "eth_getLogs"].count("a") <= 1


def test_waits_when_every_node_is_cooling_down():
    fake = Fake()
    answers = iter([{"error": {"code": -32005, "message": "rate limit"}}] * 2)
    fake.rules["a"] = fake.rules["b"] = lambda m, p: next(answers, None)
    rpc, clock = client(fake)
    assert rpc.head() == 1000
    assert sum(clock.slept) >= 9


def test_logs_outside_the_range_are_refused():
    fake = Fake()
    fake.rules["a"] = lambda m, p: ({"result": [{"blockNumber": "0x3e7", "logIndex": "0x0"}]}
                                    if m == "eth_getLogs" else None)
    rpc, _ = client(fake)
    assert blocks(rpc.get_logs("x", [], 1, 40)) == list(range(1, 41))


def test_a_node_that_is_behind_is_not_asked():
    fake = Fake()
    fake.head["a"] = 10
    rpc, _ = client(fake)
    assert blocks(rpc.get_logs("x", [], 20, 40)) == list(range(20, 41))
    assert fake.ranges("a") == []


def test_old_blocks_go_to_the_node_that_serves_them():
    fake = Fake()
    fake.rules["a"] = lambda m, p: ({"error": {"message": "Archive requests require a token"}}
                                    if m == "eth_getLogs" and int(p[0]["fromBlock"], 16) < 500
                                    else None)
    rpc, _ = client(fake)
    assert blocks(rpc.get_logs("x", [], 1, 120)) == list(range(1, 121))
    # Refused once per newer piece; node a may serve any block newer than what it refused.
    assert fake.ranges("a") == [(1, 100), (101, 120)]
    assert blocks(rpc.get_logs("x", [], 600, 700)) == list(range(600, 701))
    assert fake.ranges("a")[-1] == (700, 700)  # newer blocks still use the first node


def test_no_partial_answer_when_every_node_fails():
    fake = Fake()
    fake.rules["a"] = fake.rules["b"] = lambda m, p: (
        {"error": {"message": "boom"}} if m == "eth_getLogs" and int(p[0]["fromBlock"], 16) > 50
        else None)
    rpc, _ = client(fake, spans=(50, 50))
    with pytest.raises(RpcError):
        rpc.get_logs("x", [], 1, 200)


def test_confirmed_head_stays_behind_the_newest_block():
    fake = Fake()
    rpc, _ = client(fake)
    assert rpc.confirmed_head() == 995  # head - HEAD_MARGIN is older than `finalized`
    fake.rules["a"] = lambda m, p: ({"result": {"number": hex(10), "timestamp": "0x1"}}
                                    if m == "eth_getBlockByNumber" else None)
    assert rpc.confirmed_head() == 1000 - 128  # a stuck `finalized` tag is not believed


def test_checkpoint_round_trip(tmp_path):
    checkpoint = Checkpoint(tmp_path / "live" / "cp.json")
    assert checkpoint.load() is None
    checkpoint.save(42)
    assert checkpoint.load() == 42


def test_node_lock_is_served_in_arrival_order():
    lock, order = FairLock(), []
    started = []

    def use(name):
        with lock:
            order.append(name)

    with lock:
        for name in "abc":
            started.append(threading.Thread(target=use, args=(name,)))
            started[-1].start()
            while lock._issued < len(started) + 1:
                time.sleep(0.001)
    for thread in started:
        thread.join(timeout=5)
    assert order == ["a", "b", "c"]


def test_a_hanging_node_loses_its_turn_at_once():
    fake = Fake()

    def hang(method, params):
        if method == "eth_getLogs":
            raise RpcError("timed out", too_big=True)

    fake.rules["a"] = hang
    rpc, _ = client(fake)
    assert blocks(rpc.get_logs("x", [], 1, 40)) == list(range(1, 41))
    assert len(fake.ranges("a")) == 1


class Response:
    def __init__(self, status, body, headers=None):
        self.status, self.body, self.headers = status, body, headers or {}

    def read(self):
        return self.body


def transport_answering(*answers):
    """An HttpTransport whose connections give the listed answers (or raise them) in turn."""
    queue, opened = list(answers), []

    class Connection:
        def __init__(self, host, timeout):
            opened.append(host)

        def request(self, *args):
            pass

        def getresponse(self):
            answer = queue.pop(0)
            if isinstance(answer, Exception):
                raise answer
            return answer

        def close(self):
            pass

    return HttpTransport(Connection), opened


def test_connection_is_kept_and_reopened_when_the_server_closed_it():
    ok = Response(200, gzip.compress(b'{"result": 1}'), {"Content-Encoding": "gzip"})
    send, opened = transport_answering(ok, ok, ConnectionResetError(), ok)
    for _ in range(3):
        assert send("https://node.example/x", b"{}", 1) == {"result": 1}
    assert len(opened) == 2


def test_http_errors_become_rpc_errors():
    send, _ = transport_answering(Response(429, b"slow down", {"Retry-After": "7"}),
                                  Response(403, b"Archive requests require a token"),
                                  TimeoutError())
    seen = []
    for _ in range(3):
        with pytest.raises(RpcError) as caught:
            send("https://node.example", b"{}", 1)
        seen.append(caught.value)
    assert seen[0].retry_after == 7
    assert seen[1].archive
    assert seen[2].too_big


# --- the second-node audit --------------------------------------------------------------------

def answering(fake, url, change):
    """Make node `url` answer eth_getLogs with `change(true logs)`."""
    def rule(method, params):
        if method == "eth_getLogs":
            low, high = int(params[0]["fromBlock"], 16), int(params[0]["toBlock"], 16)
            return {"result": change(logs(low, high))}

    fake.rules[url] = rule


def down(method, params):
    return {"error": {"message": "connection refused"}}


def audit_counts(rpc):
    return tuple(rpc.stats[f"ranges_{k}"] for k in ("audited", "mismatched", "unaudited"))


def test_every_range_is_compared_with_a_second_node():
    fake = Fake()
    rpc, _ = client(fake)
    assert blocks(rpc.get_logs_audited("x", [], 1, 100)) == list(range(1, 101))
    assert fake.ranges("b") == [(1, 50), (51, 100)]
    assert audit_counts(rpc) == (1, 0, 0)


@pytest.mark.parametrize("short_node", ["a", "b"])
@pytest.mark.parametrize("change", [lambda x: [], lambda x: x[:len(x) // 2]],
                         ids=["empty", "truncated"])
def test_a_short_answer_from_either_node_is_completed(short_node, change):
    fake = Fake()
    answering(fake, short_node, change)
    rpc, _ = client(fake)
    assert blocks(rpc.get_logs_audited("x", [], 1, 40)) == list(range(1, 41))
    assert audit_counts(rpc) == (1, 1, 0)
    assert rpc.mismatches[0]["from"] == 1 and len(rpc.mismatches) == 1


def test_an_extra_log_with_another_block_hash_fails_the_range():
    fake = Fake()
    answering(fake, "b", lambda x: [*x, {"blockNumber": hex(5), "logIndex": "0x9",
                                         "blockHash": "other"}])
    rpc, _ = client(fake)
    with pytest.raises(RpcError, match="block hashes"):
        rpc.get_logs_audited("x", [], 1, 40)


def test_two_contents_for_one_log_fail_the_range():
    fake = Fake()
    answering(fake, "b", lambda x: [dict(x[0], data="0x1"), *x[1:]])
    rpc, _ = client(fake)
    with pytest.raises(RpcError, match="different contents"):
        rpc.get_logs_audited("x", [], 1, 40)


def test_a_lagging_first_node_is_neither_asked_nor_believed():
    fake = Fake()
    fake.head["a"] = 10
    rpc, clock = client(fake)
    assert blocks(rpc.get_logs_audited("x", [], 20, 40)) == list(range(20, 41))
    assert fake.ranges("a") == [] and audit_counts(rpc) == (0, 0, 1)
    fake.head["a"] = 1000
    clock.now += 100
    rpc.audit_backlog("x", [])
    assert audit_counts(rpc) == (0, 0, 0) and rpc.stats["ranges_audited_late"] == 1


def test_a_lagging_second_node_leaves_the_range_unaudited_without_penalty():
    fake = Fake()
    fake.head["b"] = 10
    rpc, _ = client(fake)
    assert blocks(rpc.get_logs_audited("x", [], 20, 40)) == list(range(20, 41))
    assert audit_counts(rpc) == (0, 0, 1) and rpc.stats["errors"] == 0


def test_with_a_node_down_logs_are_delivered_and_audited_later(tmp_path):
    fake = Fake()
    fake.rules["b"] = down
    answering(fake, "a", lambda x: x[:-3])  # and the only node left is short, unnoticed
    path = tmp_path / "audit.json"
    rpc, _ = client(fake, audit_path=path)
    assert len(rpc.get_logs_audited("x", [], 1, 40)) == 37
    assert audit_counts(rpc) == (0, 0, 1)
    del fake.rules["b"]
    again, _ = client(fake, audit_path=path)  # the debt survives a restart
    assert [(e["from"], e["to"]) for e in again.backlog] == [(1, 40)]
    again.audit_backlog("x", [])
    assert again.backlog == [] and again.stats["late_missing_logs"] == 3
    assert again.late_gaps == [{"from": 1, "to": 40, "missing": [(38, 0), (39, 0), (40, 0)]}]


def test_an_empty_answer_is_not_delivered_on_one_nodes_word():
    fake = Fake()
    fake.rules["b"] = down
    answering(fake, "a", lambda x: [])
    rpc, _ = client(fake)
    with pytest.raises(RpcError, match="not confirmed"):
        rpc.get_logs_audited("x", [], 1, 40)
    assert rpc.backlog == []
