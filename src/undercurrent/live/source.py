"""The Polygon trade source, and the two commands that test it against reality.

What: `PolygonSource` yields `TradeBatch`es from the chain, either following the newest safe
block or replaying a given block range. `chain_check` compares its rows with the dataset for the
same blocks; `chain_tail` follows the chain for some minutes and reports rate, lag and naming.

Why this way: one `fetch` builds both the live and the backfill batches, so the parity test
exercises the same code as the live path, including the second-node audit. The consumer owns its
progress: it passes `start_block`. Only `chain-tail --resume` uses a checkpoint file.
"""

from __future__ import annotations

import contextlib
import json
import random
import threading
import time
from collections.abc import Iterator
from datetime import UTC, datetime

import duckdb
import pyarrow as pa

from undercurrent import config
from undercurrent.live import decode
from undercurrent.live.chain import AUDIT_STATS, Checkpoint, RpcClient, RpcError
from undercurrent.live.market_names import MarketResolver
from undercurrent.live.types import TRADE_SCHEMA, TradeBatch

# Small enough that one answer stays a few MB at today's ~60 fills per block.
MAX_BATCH_BLOCKS = 100
POLL_SECONDS = 4.0


def default_resolver(client: RpcClient, cache_name: str = "markets.sqlite") -> MarketResolver:
    return MarketResolver(config.live_dir() / cache_name, client,
                          warehouse=config.warehouse_path(), markets_file=config.markets_path())


class PolygonSource:
    name = "polygon"

    def __init__(self, client: RpcClient | None = None, resolver: MarketResolver | None = None,
                 checkpoint: Checkpoint | None = None, poll_seconds: float = POLL_SECONDS,
                 max_blocks: int = MAX_BATCH_BLOCKS, stop: threading.Event | None = None,
                 names_in_background: bool = True):
        self.client = client or RpcClient(audit_path=config.live_dir() / "chain_audit.json")
        self.resolver = resolver or default_resolver(self.client)
        self.checkpoint = checkpoint  # none unless asked for: the consumer keeps the position
        self.poll_seconds = poll_seconds
        self.max_blocks = max_blocks
        self.stop = stop or threading.Event()
        self.names_in_background = names_in_background
        self.confirmed = 0  # newest safe block seen
        self.unmapped_fills = 0
        self.combo_fills = 0

    def fetch(self, from_block: int, to_block: int) -> TradeBatch:
        """Every fill of the blocks, as dataset rows.

        Like the dataset, this leaves out the exchange's summary events and fills of
        combinatorial positions (see `decode.is_combo`); the latter are counted.
        """
        query = list(decode.EXCHANGES), [decode.ORDER_FILLED]
        logs = self.client.get_logs_audited(*query, from_block, to_block)
        self.client.audit_backlog(*query)
        fills = [f for f in map(decode.decode_fill, logs) if not f.is_exchange_summary]
        # The block's time is usually on its own logs; only otherwise is the header asked for.
        to_ts = (fills[-1].timestamp if fills and fills[-1].block_number == to_block else None
                 ) or self.client.block_timestamp(to_block)
        combos = sum(map(decode.is_combo, fills))
        self.combo_fills += combos
        if combos:
            fills = [f for f in fills if not decode.is_combo(f)]
        times = {n: self.client.block_timestamp(n)
                 for n in {f.block_number for f in fills if f.timestamp is None}}
        info = self.resolver.map_tokens(
            {f.token_id: f.contract == decode.V3_CONTRACT for f in fills}, from_block, to_block)
        rows = []
        for f in fills:
            market = info[f.token_id]
            self.unmapped_fills += not market.condition_id
            stamp = f.timestamp if f.timestamp is not None else times[f.block_number]
            rows.append(decode.fill_row(f, stamp, market.market_id, market.condition_id,
                                        market.side))
        return TradeBatch(pa.Table.from_pylist(rows, schema=TRADE_SCHEMA), from_block, to_block,
                          to_ts)

    @property
    def unaudited_ranges(self) -> list[tuple[int, int]]:
        """Delivered block ranges that no second node has confirmed yet."""
        return [(e["from"], e["to"]) for e in self.client.backlog]

    @property
    def late_gaps(self) -> list[dict]:
        """Delivered ranges in which a later audit found logs missing: read them again."""
        return self.client.late_gaps

    def backfill(self, start_block: int, end_block: int) -> Iterator[TradeBatch]:
        """Batches covering exactly [start_block, end_block]; leaves the checkpoint alone."""
        for low in range(start_block, end_block + 1, self.max_blocks):
            yield self.fetch(low, min(end_block, low + self.max_blocks - 1))

    def batches(self, start_block: int | None = None) -> Iterator[TradeBatch]:
        """Follow the chain from exactly `start_block`; without it, from the checkpoint or now.

        Runs until `stop` is set. A failed request is retried with the same blocks, so there is
        never a gap.
        """
        # With a start block the caller keeps the position: the file is neither read nor written.
        checkpoint = self.checkpoint if start_block is None else None
        next_block = start_block
        if checkpoint and (saved := checkpoint.load()) is not None:
            next_block = saved + 1
        if self.names_in_background:
            self.resolver.start()
        try:
            while not self.stop.is_set():
                try:
                    self.confirmed = self.client.confirmed_head()
                    if next_block is None:
                        next_block = self.confirmed
                    if self.confirmed < next_block:
                        self.stop.wait(self.poll_seconds)
                        continue
                    batch = self.fetch(next_block,
                                       min(self.confirmed, next_block + self.max_blocks - 1))
                except RpcError as err:
                    print(f"chain: {err}; retrying", flush=True)
                    self.stop.wait(self.poll_seconds * 5)
                    continue
                self.resolver.note_range(batch.from_block, batch.to_block)
                yield batch
                if checkpoint:
                    checkpoint.save(batch.to_block)
                next_block = batch.to_block + 1
                if next_block > self.confirmed:
                    self.stop.wait(self.poll_seconds)
        finally:
            if self.names_in_background:
                self.resolver.stop()


# --- chain-tail -------------------------------------------------------------------------------


def chain_tail(minutes: float, source: PolygonSource | None = None,
               log=lambda m: print(m, flush=True), resume: bool = False) -> dict:
    """Follow the head for `minutes`. Writes only under data/live.

    `resume` starts after the block where the last resumed run stopped, instead of now.
    """
    source = source or PolygonSource(checkpoint=Checkpoint(
        config.live_dir() / "chain_checkpoint.json") if resume else None)
    timer = threading.Timer(minutes * 60, source.stop.set)
    started = time.time()
    fills_by_market: dict[str, int] = {}
    # Block times are compared with the local clock, so first measure how far off that is.
    head = source.client.head()
    clock_offset = time.time() - source.client.block_timestamp(head)
    lags: list[float] = []
    behind: list[int] = []
    per_minute: list[dict] = []
    total = blocks = minute_fills = 0
    seen: dict[str, int] = dict(source.client.stats)
    mark = waited_since = started
    longest_wait = 0.0

    def report() -> None:
        nonlocal mark, minute_fills, seen
        now = time.time()
        named = source.resolver.named_ids()
        stats = dict(source.client.stats)
        row = {
            "minute": len(per_minute) + 1,
            "seconds": round(now - mark, 1),
            "fills": minute_fills,
            "requests": stats["requests"] - seen["requests"],
            "errors": stats["errors"] - seen["errors"],
            "markets_seen": len(fills_by_market),
            "markets_named": sum(m in named for m in fills_by_market),
            "named_share_of_fills": round(
                sum(n for m, n in fills_by_market.items() if m in named) / total, 4)
            if total else None,
        }
        per_minute.append(row)
        log(json.dumps(row))
        mark, minute_fills, seen = now, 0, stats

    timer.start()
    try:
        for batch in source.batches():
            count = batch.trades.num_rows
            total += count
            minute_fills += count
            blocks += batch.to_block - batch.from_block + 1
            lags.append(time.time() - clock_offset - batch.to_ts)
            longest_wait = max(longest_wait, time.time() - waited_since)
            waited_since = time.time()
            behind.append(source.confirmed - batch.to_block)
            for market in batch.trades.column("market_id").to_pylist():
                fills_by_market[market] = fills_by_market.get(market, 0) + 1
            if time.time() - mark >= 60:
                report()
    finally:
        timer.cancel()
        source.stop.set()
    if time.time() - mark > 5:
        report()
    elapsed = (time.time() - started) / 60
    lags.sort()
    return {
        "minutes": round(elapsed, 2),
        "blocks": blocks,
        "fills": total,
        "fills_per_minute": round(total / elapsed, 1),
        "lag_seconds": {"median": round(lags[len(lags) // 2], 1),
                        "p95": round(lags[int(len(lags) * 0.95)], 1),
                        "max": round(lags[-1], 1)} if lags else None,
        "local_clock_offset_seconds": round(clock_offset, 1),
        "longest_seconds_between_batches": round(longest_wait, 1),
        "max_blocks_behind_confirmed": max(behind, default=None),
        "requests_per_minute": round(source.client.stats["requests"] / elapsed, 1),
        "rpc": dict(source.client.stats),
        "recent_rpc_errors": source.client.errors[-5:],
        "unmapped_fills": source.unmapped_fills,
        "combo_fills_left_out": source.combo_fills,
        "audit": {key: source.client.stats[key] for key in AUDIT_STATS},
        "audit_mismatches": source.client.mismatches[-10:],
        "name_sources": source.resolver.source_counts(),
        "name_errors": source.resolver.errors,
        "per_minute": per_minute,
    }


# --- chain-check ------------------------------------------------------------------------------

CHECK_DAYS = ("2026-11-01", "2026-12-13")  # [start, end)
CHECK_SPAN = 100
# V3 carries most fills only at the very end of the dataset, so some ranges are taken there.
LATE_BLOCKS, LATE_RANGES = 100_000, 8
NAME_TARGET = 250  # text titles to compare
EXACT_FIELDS = ("timestamp", "transaction_hash", "contract", "market_id", "condition_id",
                "asset_id", "maker", "taker", "taker_direction", "nonusdc_side")
FLOAT_FIELDS = ("price", "yes_price", "usd_amount", "token_amount")


@contextlib.contextmanager
def _warehouse():
    """A small read-only warehouse connection.

    Every query here is a bounded scan (one block range, or a list of markets), so it runs in
    500 MB and does not take the machine's heavy-job lock.
    """
    con = duckdb.connect(str(config.warehouse_path()), read_only=True,
                         config={"memory_limit": "500MB", "threads": 2})
    try:
        yield con
    finally:
        con.close()


def compare_rows(expected: list[dict], got: list[dict]) -> dict:
    """Match rows on (block, log index) and count every difference.

    A key that occurs twice would silently collapse in a dictionary, so repeats are counted
    on both sides first.
    """
    a = {(r["block_number"], r["log_index"]): r for r in expected}
    b = {(r["block_number"], r["log_index"]): r for r in got}
    fields: dict[str, int] = {}
    bad_rows = []
    for key in a.keys() & b.keys():
        wrong = [f for f in EXACT_FIELDS if a[key][f] != b[key][f]]
        wrong += [f for f in FLOAT_FIELDS
                  if abs(a[key][f] - b[key][f]) > 1e-9 * max(1.0, abs(a[key][f]))]
        for f in wrong:
            fields[f] = fields.get(f, 0) + 1
        if wrong:
            bad_rows.append([*key, wrong])
    return {"dataset_rows": len(expected), "chain_rows": len(got),
            "matched": len(a.keys() & b.keys()),
            "duplicate_dataset_keys": len(expected) - len(a),
            "duplicate_chain_keys": len(got) - len(b),
            "missing": sorted(a.keys() - b.keys()), "extra": sorted(b.keys() - a.keys()),
            "field_mismatches": fields, "bad_rows": bad_rows}


def _parity(source: PolygonSource, n_ranges: int, log) -> dict:
    lo_ts, hi_ts = (int(datetime.fromisoformat(d).replace(tzinfo=UTC).timestamp())
                    for d in CHECK_DAYS)
    with _warehouse() as con:
        first, last, v3 = con.execute(
            "SELECT min(block_number), max(block_number), "
            "min(block_number) FILTER (WHERE contract = 'CTF_EXCHANGE_V3') "
            "FROM trades WHERE timestamp >= ? AND timestamp < ?", [lo_ts, hi_ts]).fetchone()
    # Half before and half after the V3 exchange started, so all three contracts are covered.
    rng = random.Random(54)
    starts = [rng.randrange(first, v3 - CHECK_SPAN) for _ in range(n_ranges // 2)]
    starts += [rng.randrange(v3, last - CHECK_SPAN) for _ in range(n_ranges - n_ranges // 2)]
    starts += [rng.randrange(last - LATE_BLOCKS, last - CHECK_SPAN) for _ in range(LATE_RANGES)]
    n_ranges = len(starts)
    columns = [f.name for f in TRADE_SCHEMA]
    counted = ("dataset_rows", "chain_rows", "matched", "duplicate_dataset_keys",
               "duplicate_chain_keys")
    total = {**dict.fromkeys(counted, 0), "missing": 0, "extra": 0}
    fields: dict[str, int] = {}
    by_contract: dict[str, int] = {}
    problems, ranges, v2_conditions = [], [], set()
    for number, start in enumerate(sorted(starts), 1):
        end = start + CHECK_SPAN - 1
        with _warehouse() as con:
            rows = con.execute(
                f"SELECT {', '.join(columns)} FROM trades WHERE block_number BETWEEN ? AND ? "
                "AND contract IN (SELECT unnest(?))",
                [start, end, list(decode.EXCHANGES.values())]).fetchall()
        expected = [dict(zip(columns, r, strict=True)) for r in rows]
        got = source.fetch(start, end).trades.to_pylist()
        result = compare_rows(expected, got)
        for key in counted:
            total[key] += result[key]
        total["missing"] += len(result["missing"])
        total["extra"] += len(result["extra"])
        for f, n in result["field_mismatches"].items():
            fields[f] = fields.get(f, 0) + n
        for r in got:
            by_contract[r["contract"]] = by_contract.get(r["contract"], 0) + 1
            if r["contract"] != decode.V3_CONTRACT and r["condition_id"]:
                v2_conditions.add(r["condition_id"])
        if (result["missing"] or result["extra"] or result["bad_rows"]
                or result["duplicate_dataset_keys"] or result["duplicate_chain_keys"]):
            problems.append({"from_block": start, "missing": result["missing"][:5],
                             "extra": result["extra"][:5], "bad_rows": result["bad_rows"][:5]})
        ranges.append([start, end])
        log(f"range {number}/{n_ranges} {start}: {result['matched']}/{result['dataset_rows']} "
            f"matched, {len(result['extra'])} extra, {len(result['field_mismatches'])} fields")
    return {"ranges": len(ranges), "blocks_per_range": CHECK_SPAN, "days": list(CHECK_DAYS),
            **total, "field_mismatches": fields, "chain_rows_by_contract": by_contract,
            "unmapped_fills": source.unmapped_fills,
            "combo_fills_left_out": source.combo_fills, "problem_ranges": problems[:20],
            "audit": {key: source.client.stats[key] for key in AUDIT_STATS},
            "range_starts": [r[0] for r in ranges], "ctf_token_ids": _token_maths(v2_conditions)}


def _token_maths(conditions: set[str]) -> dict:
    """Token ids computed from the condition id, against the dataset's (used for new markets)."""
    with _warehouse() as con:
        rows = con.execute("SELECT condition_id, token1, token2 FROM markets WHERE condition_id "
                           "IN (SELECT unnest(?))", [sorted(conditions)]).fetchall()
    computed: dict[tuple[str, str], dict[str, str]] = {}
    for token, cid, side, collateral in decode.ctf_tokens_many(
            [r[0] for r in rows], [decode.USDCE, decode.NEGRISK_WRAPPED]):
        computed.setdefault((cid, collateral), {})[side] = token
    good = sum(any(computed[cid, c] == {"token1": token1, "token2": token2}
                   for c in (decode.USDCE, decode.NEGRISK_WRAPPED))
               for cid, token1, token2 in rows)
    return {"checked": len(rows), "equal": good}


def _dataset_markets(conditions: list[str]) -> dict[str, tuple]:
    with _warehouse() as con:
        rows = con.execute(
            "SELECT condition_id, question, answer1, answer2, outcome_prices, "
            "epoch(end_date)::BIGINT FROM markets WHERE condition_id IN (SELECT unnest(?))",
            [conditions]).fetchall()
    return {r[0]: r[1:] for r in rows}


def _name_check(client: RpcClient, dataset_end: int, log) -> dict:
    """Read titles from the chain for markets the dataset also knows, and compare."""
    rng = random.Random(54)
    created, resolved, registered = [], [], []
    known: dict[str, tuple] = {}
    compared = 0
    for window in range(1, 81):
        # Random windows in the dataset's last week or so, where V3 markets are.
        low = rng.randrange(dataset_end - 500_000, dataset_end - 200)
        logs = client.get_logs(
            [decode.ORACLE_AGGREGATOR, decode.PRICE_FEED_MODULE],
            [[decode.MARKET_CREATED, decode.MARKET_RESOLVED, decode.MODULE_REGISTERED]],
            low, low + 199)
        known.update(_dataset_markets([x["topics"][1] for x in logs]))
        for x in logs:
            if x["topics"][0] == decode.MARKET_CREATED:
                created.append(x)
                compared += x["topics"][1] in known
            elif x["topics"][0] == decode.MARKET_RESOLVED:
                resolved.append(x)
            else:
                registered.append(x)
        log(f"name window {window}: {compared} titles to compare")
        if compared >= NAME_TARGET and window >= 8:
            break

    oracle = {"compared": 0, "title_equal": 0, "labels_equal": 0, "mismatches": []}
    for x in {x["topics"][1]: x for x in created}.values():
        text = decode.parse_created_data(x["data"])
        row = known.get(x["topics"][1])
        if not text or not row:
            continue
        oracle["compared"] += 1
        oracle["title_equal"] += text.question == row[0]
        oracle["labels_equal"] += (text.answer1, text.answer2) == (row[1], row[2])
        if text.question != row[0] or (text.answer1, text.answer2) != (row[1], row[2]):
            oracle["mismatches"].append({"chain": [text.question, text.answer1, text.answer2],
                                         "dataset": list(row[:3])})
    oracle["mismatch_count"] = len(oracle["mismatches"])
    oracle["mismatches"] = oracle["mismatches"][:15]

    answers = {"compared": 0, "equal": 0}
    outcome = {1.0: ["1", "0"], 0.0: ["0", "1"]}
    for x in resolved:
        row = known.get(x["topics"][1])
        price = int(x["data"], 16) / 1e18
        if not row or price not in outcome or not row[3] or "'0.5'" in row[3]:
            continue
        stored = [v.strip(" '\"") for v in row[3].strip("[]").split(",")]
        if stored not in (["1", "0"], ["0", "1"]):
            continue  # the dataset had not seen the result yet
        answers["compared"] += 1
        answers["equal"] += stored == outcome[price]

    feeds = {"compared": 0, "end_time_equal": 0, "examples": []}
    by_tx: dict[str, list[str]] = {}
    for x in registered:
        if x["topics"][1] in known:
            by_tx.setdefault(x["transactionHash"], []).append(x["topics"][1])
    for tx in rng.sample(sorted(by_tx), min(40, len(by_tx))):
        receipt = client.call("eth_getTransactionReceipt", [tx])
        all_cids = [y["topics"][1] for y in receipt["logs"]
                    if y["address"].lower() == decode.PRICE_FEED_MODULE
                    and y["topics"][0] == decode.MODULE_REGISTERED]
        parsed = decode.parse_price_feed_calls(
            client.call("eth_getTransactionByHash", [tx])["input"], all_cids)
        for cid in by_tx[tx]:
            if cid in parsed:
                f = parsed[cid]
                feeds["compared"] += 1
                feeds["end_time_equal"] += f.start_ts + f.window_seconds == known[cid][4]
                if len(feeds["examples"]) < 3:
                    feeds["examples"].append({"feed": f.feed, "window_s": f.window_seconds,
                                              "dataset_question": known[cid][0]})
    return {"oracle_titles": oracle, "resolutions": answers, "price_feeds": feeds}


def _uma_check(client: RpcClient, dataset_end: int, log, want: int = 40) -> dict:
    """V2 and neg-risk titles (UMA text) for conditions the dataset also knows."""
    out = {"compared": 0, "no_text_found": 0, "title_equal": 0, "mismatches": []}
    high = dataset_end - 60_000
    for _ in range(40):
        logs = client.get_logs(decode.CTF_ADDRESS, [decode.CONDITION_PREPARATION],
                               high - 9_999, high, filtered=True)
        high -= 10_000
        known = _dataset_markets([x["topics"][1] for x in logs])
        for x in logs:
            row = known.get(x["topics"][1])
            if not row or x["topics"][1][:4] in ("0x01", "0x02", "0x03") or \
                    out["compared"] + out["no_text_found"] >= want:
                continue
            receipt = client.call("eth_getTransactionReceipt", [x["transactionHash"]])
            text = decode.condition_text(x, receipt["logs"])
            if not text:
                out["no_text_found"] += 1
                continue
            out["compared"] += 1
            out["title_equal"] += text.question == row[0]
            if text.question != row[0] and len(out["mismatches"]) < 10:
                out["mismatches"].append({"chain": text.question, "dataset": row[0]})
        log(f"uma titles: {out['compared']} compared, {out['no_text_found']} without text")
        if out["compared"] + out["no_text_found"] >= want:
            break
    return out


def _negrisk_check(client: RpcClient, want: int = 40) -> dict:
    """Neg-risk V2 titles. Their conditions are sought near each market's creation time."""
    out = {"compared": 0, "no_text_found": 0, "preparation_not_found": 0, "title_equal": 0,
           "mismatches": []}
    with _warehouse() as con:
        rows = con.execute(
            "WITH t AS (SELECT DISTINCT condition_id FROM trades WHERE block_number BETWEEN "
            "98600000 AND 98650000 AND contract = 'NEGRISK_CTF_EXCHANGE_V2') "
            "SELECT condition_id, question, epoch(created_at)::BIGINT FROM markets "
            "JOIN t USING (condition_id) WHERE created_at > '2026-11-20' "
            "ORDER BY condition_id LIMIT ?", [want]).fetchall()
        blocks = [con.execute("SELECT min(block_number) FROM trades WHERE timestamp BETWEEN ? "
                              "AND ?", [ts, ts + 600]).fetchone()[0] for _, _, ts in rows]
    for (cid, question, _), block in zip(rows, blocks, strict=True):
        logs = client.get_logs(decode.CTF_ADDRESS, [decode.CONDITION_PREPARATION, [cid]],
                               block - 30_000, block + 10_000, filtered=True) if block else []
        if not logs:
            out["preparation_not_found"] += 1
            continue
        receipt = client.call("eth_getTransactionReceipt", [logs[0]["transactionHash"]])
        text = decode.condition_text(logs[0], receipt["logs"])
        if not text:
            out["no_text_found"] += 1
            continue
        out["compared"] += 1
        out["title_equal"] += text.question == question
        if text.question != question and len(out["mismatches"]) < 10:
            out["mismatches"].append({"chain": text.question, "dataset": question})
    return out


def chain_check(n_ranges: int = 36, log=lambda m: print(m, flush=True)) -> dict:
    """Parity and name tests against the dataset; writes derived/eval/chain_eval.json."""
    client = RpcClient()
    cache = "check_markets.sqlite"
    for suffix in ("", "-wal", "-shm"):
        (config.live_dir() / (cache + suffix)).unlink(missing_ok=True)
    source = PolygonSource(client=client, resolver=default_resolver(client, cache),
                           names_in_background=False)
    parity = _parity(source, n_ranges, log)
    with _warehouse() as con:
        end = con.execute("SELECT max(block_number) FROM trades").fetchone()[0]
    names = _name_check(client, end, log)
    names["uma_titles"] = _uma_check(client, end, log)
    names["negrisk_titles"] = _negrisk_check(client)

    path = config.chain_eval_path()
    report = json.loads(path.read_text()) if path.exists() else {}
    report.update({"generated_at": datetime.now(UTC).isoformat(timespec="seconds"),
                   "parity": parity, "names": names,
                   "check_rpc": {**client.stats, "recent_errors": client.errors[-5:]}})
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(report, indent=1))
    return report
