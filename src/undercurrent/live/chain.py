"""A polite JSON-RPC client for public Polygon nodes, and the follower's checkpoint.

What: calls keyless public nodes, fetches logs over any block range in pieces each node
accepts, says which block is safe to read, and remembers the last block handed on.

Trade logs are also audited: each range is asked of a second provider and compared, because a
node can answer with too few logs and report no error.

Why this way: free nodes have different range limits and fail in different ways, so the client
sends one request at a time per node, waits when told to (HTTP 429), shrinks the range when a
node cannot serve it and only then tries the next node. A node is never asked for blocks beyond
its own head, and every returned log is checked to lie in the range asked for, because at least
one provider answers a range in the future with unrelated recent logs. stdlib `http.client`
is enough for this; no new dependency.
"""

from __future__ import annotations

import gzip
import http.client
import json
import os
import threading
import time
from collections.abc import Callable, Iterator
from dataclasses import dataclass
from pathlib import Path
from urllib.parse import urlsplit


@dataclass(frozen=True)
class Node:
    url: str
    span: int  # most blocks per eth_getLogs when every log of the exchanges is asked for
    filtered_span: int  # same, for queries narrowed to a few markets (small answers)


# Preference order. Limits observed on 2026-12-19.
NODES = (
    Node("https://polygon-bor-rpc.publicnode.com", 500, 10_000),
    Node("https://polygon.drpc.org", 100, 100),
    Node("https://1rpc.io/matic", 50, 50),
)

# Blocks behind the newest block that we stay. Polygon marks a block `finalized` within 1-2
# blocks (Heimdall milestones), after which it cannot be reorganised; we take that tag and also
# stay HEAD_MARGIN behind the head, because a public address is many servers that are not all at
# the same block. Without the tag, FALLBACK_DEPTH blocks is used.
HEAD_MARGIN = 5
FALLBACK_DEPTH = 128
MIN_INTERVAL = 0.2  # seconds between two requests to one node

# Auditing: most differing blocks checked one by one, unaudited ranges remembered, and
# unaudited ranges retried per call.
MAX_VERIFY_BLOCKS = 200
MAX_BACKLOG = 2000
BACKLOG_PER_CALL = 2
AUDIT_STATS = ("ranges_audited", "ranges_mismatched", "ranges_unaudited", "ranges_audited_late",
               "late_missing_logs", "ranges_audit_dropped")


class RpcError(RuntimeError):
    def __init__(self, message: str, retry_after: float | None = None, too_big: bool = False,
                 behind: bool = False):
        super().__init__(message)
        self.behind = behind  # the node has not reached the blocks asked for
        self.retry_after = retry_after
        self.too_big = too_big
        # The node does not give out blocks this old without a paid token. We accept that
        # and ask a node that does; the refusing node stays in use for newer blocks.
        self.archive = "archive" in message.lower()


class HttpTransport:
    """POSTs over one kept-open connection per node.

    A new TLS handshake for every request cost about 0.5 s on the machine this was built on,
    which was most of the time of a small request.
    """

    def __init__(self, connect: Callable = http.client.HTTPSConnection):
        self._connect = connect
        self._open: dict[str, object] = {}  # url -> connection; one request at a time per url

    def __call__(self, url: str, payload: bytes, timeout: float) -> dict:
        parts = urlsplit(url)
        headers = {"Content-Type": "application/json", "User-Agent": "undercurrent/0.1",
                   "Accept-Encoding": "gzip"}  # log answers shrink about tenfold
        while True:
            connection = self._open.pop(url, None)
            reused = connection is not None
            connection = connection or self._connect(parts.netloc, timeout=timeout)
            try:
                connection.request("POST", parts.path or "/", payload, headers)
                response = connection.getresponse()
                body = response.read()
                break
            except TimeoutError:
                connection.close()
                raise RpcError("timed out", too_big=True) from None
            except (http.client.HTTPException, OSError) as err:
                connection.close()
                if not reused:  # a kept connection may simply have been closed: try a new one
                    raise RpcError(f"{type(err).__name__}: {err}") from None
        self._open[url] = connection
        if response.headers.get("Content-Encoding") == "gzip":
            body = gzip.decompress(body)
        if response.status != 200:
            text = body.decode(errors="replace")[:300]
            if response.status == 429:
                after = response.headers.get("Retry-After")
                raise RpcError(f"429 {text}",
                               retry_after=float(after) if after and after.isdigit() else 10.0)
            raise RpcError(f"HTTP {response.status} {text}", too_big=_is_too_big(text))
        try:
            return json.loads(body)
        except ValueError:
            raise RpcError("answer is not JSON") from None


def _is_too_big(message: str) -> bool:
    text = message.lower()
    return any(s in text for s in ("block range", "ranges over", "limited to", "too large",
                                   "too many", "timeout", "timed out", "response size",
                                   "query returned more"))


def _key(log: dict) -> tuple[int, int]:
    return int(log["blockNumber"], 16), int(log["logIndex"], 16)


def _content(log: dict) -> tuple:
    return (log.get("blockHash"), log.get("transactionHash"), str(log.get("address")).lower(),
            tuple(log.get("topics") or ()), log.get("data"))


def _indexed(logs: list[dict]) -> dict[tuple[int, int], dict]:
    out = {_key(x): x for x in logs}
    if len(out) != len(logs):
        raise RpcError("duplicate logs in one answer")
    return out


def _same(a: list[dict], b: list[dict]) -> bool:
    x, y = _indexed(a), _indexed(b)
    return x.keys() == y.keys() and all(_content(x[k]) == _content(y[k]) for k in x)


class FairLock:
    """A lock served in arrival order.

    A plain lock is often retaken by the thread that just released it, so a busy name resolver
    could hold the follower off a node for minutes.
    """

    def __init__(self) -> None:
        self._turn = threading.Condition()
        self._issued = self._serving = 0

    def __enter__(self) -> None:
        with self._turn:
            ticket = self._issued
            self._issued += 1
            self._turn.wait_for(lambda: self._serving == ticket)

    def __exit__(self, *exc: object) -> None:
        with self._turn:
            self._serving += 1
            self._turn.notify_all()


class RpcClient:
    """Thread-safe: the follower and the name resolver share one, so limits stay per node."""

    def __init__(self, nodes: tuple[Node, ...] = NODES, min_interval: float = MIN_INTERVAL,
                 timeout: float = 15.0, max_attempts: int = 12,
                 transport: Callable[[str, bytes, float], dict] | None = None,
                 sleep: Callable[[float], None] = time.sleep,
                 clock: Callable[[], float] = time.monotonic,
                 audit_path: Path | None = None):
        self.nodes = nodes
        self.min_interval = min_interval
        self.timeout = timeout
        self.max_attempts = max_attempts
        self._transport = transport or HttpTransport()
        self._sleep, self._clock = sleep, clock
        self._locks = [FairLock() for _ in nodes]
        self._last = [float("-inf")] * len(nodes)
        self._cooldown = [0.0] * len(nodes)
        self._failures = [0] * len(nodes)
        self._head = [0] * len(nodes)
        self._no_archive = [-1] * len(nodes)  # newest block each node refused as too old
        self._span: dict[tuple[int, bool], int] = {}
        self.stats = {"requests": 0, "errors": 0, "rate_limited": 0, "node_switches": 0,
                      **dict.fromkeys(AUDIT_STATS, 0)}
        self.errors: list[str] = []  # the last few, for reports
        self.mismatches: list[dict] = []  # ranges on which two nodes differed
        self.audit_path = audit_path
        self.backlog: list[dict] = []  # ranges delivered on one node's word, to audit later
        self.late_gaps: list[dict] = []  # late audits that found logs missing from a delivery
        self._load_audit()

    # --- one request ----------------------------------------------------------------------

    def _pick(self, block: int | None = None, skip: set[int] = frozenset()) -> int:
        """The first node in preference order that is not cooling down and serves `block`."""
        usable = [i for i in range(len(self.nodes)) if i not in skip
                  and (block is None or block > self._no_archive[i])]
        if not usable:
            raise RpcError(f"no node serves block {block}")
        while True:
            now = self._clock()
            for i in usable:
                if self._cooldown[i] <= now:
                    return i
            self._sleep(max(0.05, min(self._cooldown[i] for i in usable) - now))

    def _request(self, node: int, method: str, params: list):
        payload = json.dumps({"jsonrpc": "2.0", "id": 1, "method": method,
                              "params": params}).encode()
        with self._locks[node]:
            wait = self._last[node] + self.min_interval - self._clock()
            if wait > 0:
                self._sleep(wait)
            self.stats["requests"] += 1
            try:
                reply = self._transport(self.nodes[node].url, payload, self.timeout)
            finally:
                self._last[node] = self._clock()
        if reply.get("error"):
            message = str(reply["error"].get("message", reply["error"]))
            limited = "rate limit" in message.lower() or reply["error"].get("code") == -32005
            raise RpcError(message, retry_after=10.0 if limited else None,
                           too_big=not limited and _is_too_big(message))
        return reply.get("result")

    def _failed(self, node: int, error: RpcError) -> None:
        self.stats["errors"] += 1
        host = self.nodes[node].url.split("//")[-1].split("/")[0]
        self.errors = [*self.errors[-19:], f"{host}: {error}"[:200]]
        self._failures[node] += 1
        if error.retry_after is not None:
            self.stats["rate_limited"] += 1
            delay = error.retry_after
        else:
            delay = min(60.0, 2.0 ** (self._failures[node] - 1))
        self._cooldown[node] = self._clock() + delay

    def call(self, method: str, params: list, check: Callable[[object], bool] | None = None):
        """One call, moving to another node after a failure or an empty answer."""
        last: Exception = RpcError("no attempt")
        previous = None
        no_archive: set[int] = set()
        for _ in range(self.max_attempts):
            node = self._pick(skip=no_archive)
            if previous is not None and node != previous:
                self.stats["node_switches"] += 1
            previous = node
            try:
                result = self._request(node, method, params)
                if result is None or (check and not check(result)):
                    raise RpcError(f"{method} returned nothing usable")
            except RpcError as err:
                if err.archive:
                    no_archive.add(node)
                    self.stats["errors"] += 1
                else:
                    self._failed(node, err)
                last = err
                continue
            self._failures[node] = 0
            if method == "eth_blockNumber":  # saves asking again before the log query
                self._head[node] = max(self._head[node], int(result, 16))
            return result
        raise RpcError(f"{method} failed on every node: {last}")

    # --- blocks ---------------------------------------------------------------------------

    def head(self) -> int:
        return int(self.call("eth_blockNumber", []), 16)

    def confirmed_head(self) -> int:
        """Newest block that is safe to read (see HEAD_MARGIN above)."""
        head = self.head()
        try:
            final = int(self.call("eth_getBlockByNumber", ["finalized", False])["number"], 16)
        except RpcError:
            final = head - FALLBACK_DEPTH
        if head - final > 4 * FALLBACK_DEPTH:  # a node whose tag is stuck (seen on 1rpc)
            final = head - FALLBACK_DEPTH
        return min(final, head - HEAD_MARGIN)

    def block_timestamp(self, number: int) -> int:
        block = self.call("eth_getBlockByNumber", [hex(number), False],
                          check=lambda b: int(b["number"], 16) == number)
        return int(block["timestamp"], 16)

    # --- logs -----------------------------------------------------------------------------

    def _piece(self, node: int, address, topics: list, low: int, high: int) -> list[dict]:
        """One eth_getLogs on one node, trusted only if that same node has reported `high`."""
        if self._head[node] < high:
            self._head[node] = int(self._request(node, "eth_blockNumber", []), 16)
        if self._head[node] < high:
            raise RpcError(f"node is at block {self._head[node]}, behind {high}", behind=True)
        part = self._request(node, "eth_getLogs", [{
            "address": address, "topics": topics,
            "fromBlock": hex(low), "toBlock": hex(high)}])
        if part is None:
            raise RpcError("eth_getLogs returned nothing")
        if any(not low <= int(x["blockNumber"], 16) <= high for x in part):
            raise RpcError("node returned logs outside the range asked for")
        return [x for x in part if not x.get("removed")]

    def _pieces(self, address, topics: list, from_block: int, to_block: int,
                filtered: bool) -> Iterator[tuple[int, int, int, list[dict]]]:
        """(low, high, node, logs) of consecutive pieces covering the range exactly.

        A piece that fails is asked again, smaller or elsewhere; after `max_attempts` failures
        in a row the whole call fails.
        """
        cursor, attempts, previous = from_block, 0, None
        while cursor <= to_block:
            node = self._pick(cursor)
            if previous is not None and node != previous:
                self.stats["node_switches"] += 1
            previous = node
            limit = self.nodes[node].filtered_span if filtered else self.nodes[node].span
            span = min(self._span.get((node, filtered), limit), limit)
            end = min(cursor + span - 1, to_block)
            try:
                part = self._piece(node, address, topics, cursor, end)
            except RpcError as err:
                if err.archive:
                    self.stats["errors"] += 1
                    self._no_archive[node] = max(self._no_archive[node], end)
                    continue
                attempts += 1
                if attempts >= self.max_attempts:
                    raise RpcError(f"logs {cursor}-{end} failed: {err}") from None
                if err.too_big and span > 1:
                    self.stats["errors"] += 1
                    self._span[node, filtered] = max(1, span // 2)
                    # A node that hangs, or keeps refusing even small pieces, loses its turn.
                    if "timed out" in str(err) or attempts % 3 == 0:
                        self._failed(node, err)
                else:
                    self._failed(node, err)
                continue
            yield cursor, end, node, part
            cursor, attempts = end + 1, 0
            self._failures[node] = 0
            self._span[node, filtered] = min(limit, span + span // 4 + 1)

    @staticmethod
    def _ordered(logs: list[dict], from_block: int, to_block: int) -> list[dict]:
        if len({_key(x) for x in logs}) != len(logs):
            raise RpcError(f"duplicate logs in {from_block}-{to_block}")
        return sorted(logs, key=_key)

    def get_logs(self, address: str | list[str], topics: list, from_block: int, to_block: int,
                 filtered: bool = False) -> list[dict]:
        """All matching logs of [from_block, to_block] in chain order, on one node's word.

        The pieces follow each other exactly, so there is no gap and no overlap, and a partial
        answer is never returned.
        """
        logs = [x for piece in self._pieces(address, topics, from_block, to_block, filtered)
                for x in piece[3]]
        return self._ordered(logs, from_block, to_block)

    # --- audited logs ---------------------------------------------------------------------

    def get_logs_audited(self, address: str | list[str], topics: list, from_block: int,
                         to_block: int) -> list[dict]:
        """`get_logs`, with every piece compared against a second node before it is returned.

        When no second node can answer, the piece is returned and remembered in `backlog`,
        except an empty one: that is not believed on one node's word, and the call fails.
        """
        logs: list[dict] = []
        for low, high, node, part in self._pieces(address, topics, from_block, to_block,
                                                  filtered=False):
            logs.extend(self._audit(address, topics, low, high, node, part))
        return self._ordered(logs, from_block, to_block)

    def _second_nodes(self, served_by: int, low: int) -> list[int]:
        now = self._clock()
        return [i for i in range(len(self.nodes)) if i != served_by
                and low > self._no_archive[i] and self._cooldown[i] <= now]

    def _from_node(self, node: int, address, topics: list, low: int, high: int) -> list[dict]:
        """The whole range from one given node."""
        logs: list[dict] = []
        for start in range(low, high + 1, self.nodes[node].span):
            end = min(high, start + self.nodes[node].span - 1)
            logs.extend(self._piece(node, address, topics, start, end))
        return logs

    def _ask_second(self, node: int, address, topics: list, low: int,
                    high: int) -> list[dict] | None:
        try:
            return self._from_node(node, address, topics, low, high)
        except RpcError as err:
            if err.archive:
                self.stats["errors"] += 1
                self._no_archive[node] = max(self._no_archive[node], high)
            elif not err.behind:  # a block or two behind at the head is normal, not a fault
                self._failed(node, err)
            return None

    def _audit(self, address, topics: list, low: int, high: int, served_by: int,
               part: list[dict]) -> list[dict]:
        for other in self._second_nodes(served_by, low):
            second = self._ask_second(other, address, topics, low, high)
            if second is None:
                continue
            if _same(part, second):
                self.stats["ranges_audited"] += 1
                return part
            try:
                joined = self._reconcile(address, topics, low, high, served_by, other)
            except RpcError as err:  # cannot tell which is right: the retry starts elsewhere
                self._failed(served_by, err)
                raise
            self.stats["ranges_audited"] += 1
            return joined
        if not part:
            raise RpcError(f"empty answer for {low}-{high} not confirmed by a second node")
        self._defer(low, high, served_by, part)
        return part

    def _reconcile(self, address, topics: list, low: int, high: int, first: int,
                   second: int) -> list[dict]:
        """Two nodes differed: ask both again, and join them only if the blocks check out.

        A log that only one node has is accepted when its block hash is the one the other node
        itself reports for that block. Anything else fails the range, which is then retried.
        """
        record = {"from": low, "to": high, "nodes": [self._host(first), self._host(second)]}
        self.stats["ranges_mismatched"] += 1
        self.mismatches = [*self.mismatches[-49:], record]
        a = _indexed(self._from_node(first, address, topics, low, high))
        b = _indexed(self._from_node(second, address, topics, low, high))
        record["only_first"], record["only_second"] = len(a.keys() - b.keys()), len(
            b.keys() - a.keys())
        if any(_content(a[k]) != _content(b[k]) for k in a.keys() & b.keys()):
            raise RpcError(f"nodes give different contents for a log of {low}-{high}")
        blocks = sorted({k[0] for k in a.keys() ^ b.keys()})
        if len(blocks) > MAX_VERIFY_BLOCKS:
            raise RpcError(f"nodes differ on {len(blocks)} blocks of {low}-{high}")
        for block in blocks:
            in_a = [x for k, x in a.items() if k[0] == block]
            in_b = [x for k, x in b.items() if k[0] == block]
            hashes = {x.get("blockHash") for x in in_a + in_b}
            poorer = first if len(in_a) < len(in_b) else second
            header = self._request(poorer, "eth_getBlockByNumber", [hex(block), False])
            if len(hashes) != 1 or not header or header.get("hash") not in hashes:
                raise RpcError(f"block hashes disagree at {block}")
        return list({**a, **b}.values())

    def _host(self, node: int) -> str:
        return self.nodes[node].url.split("//")[-1].split("/")[0]

    # --- unaudited ranges -----------------------------------------------------------------

    def _load_audit(self) -> None:
        if not self.audit_path or not self.audit_path.exists():
            return
        saved = json.loads(self.audit_path.read_text())
        self.backlog, self.late_gaps = saved["backlog"], saved["late_gaps"]
        self.stats["ranges_unaudited"] = len(self.backlog)

    def _save_audit(self) -> None:
        self.stats["ranges_unaudited"] = len(self.backlog)
        if self.audit_path:
            _write_json(self.audit_path, {"backlog": self.backlog, "late_gaps": self.late_gaps})

    def _defer(self, low: int, high: int, served_by: int, part: list[dict]) -> None:
        self.backlog.append({"from": low, "to": high, "node": served_by,
                             "keys": [list(_key(x)) for x in part]})
        if len(self.backlog) > MAX_BACKLOG:
            self.backlog.pop(0)
            self.stats["ranges_audit_dropped"] += 1
        self._save_audit()

    def audit_backlog(self, address: str | list[str], topics: list,
                      limit: int = BACKLOG_PER_CALL) -> None:
        """Try to audit a few ranges that had no second node when they were delivered.

        A delivered batch cannot be changed. Logs found missing are recorded in `late_gaps`,
        so that the consumer can read those blocks again.
        """
        for _ in range(min(limit, len(self.backlog))):
            entry = self.backlog.pop(0)
            delivered = {tuple(k) for k in entry["keys"]}
            for other in self._second_nodes(entry["node"], entry["from"]):
                second = self._ask_second(other, address, topics, entry["from"], entry["to"])
                if second is None:
                    continue
                found = {_key(x) for x in second}
                missing = found - delivered
                if missing:
                    self.stats["ranges_mismatched"] += 1
                    self.stats["late_missing_logs"] += len(missing)
                    self.late_gaps.append({"from": entry["from"], "to": entry["to"],
                                           "missing": sorted(missing)})
                elif found == delivered:
                    self.stats["ranges_audited_late"] += 1
                else:
                    continue  # this node is the short one: it proves nothing
                break
            else:
                self.backlog.append(entry)
            self._save_audit()


def _write_json(path: Path, value: object) -> None:
    """Replace a small JSON file atomically."""
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(".tmp")
    tmp.write_text(json.dumps(value))
    os.replace(tmp, path)


class Checkpoint:
    """The last block handed on, for `chain-tail --resume`.

    A consumer that stores trades keeps its own position and passes `start_block`.
    """

    def __init__(self, path: Path):
        self.path = path

    def load(self) -> int | None:
        try:
            return int(json.loads(self.path.read_text())["last_block"])
        except FileNotFoundError:
            return None

    def save(self, block: int) -> None:
        _write_json(self.path, {"last_block": block, "saved_at": int(time.time())})
