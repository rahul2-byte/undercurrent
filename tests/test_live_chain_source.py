"""Offline tests of the name resolver and the Polygon source, with a fake chain.

What: token-to-market mapping against a tiny dataset built in code, later naming, and the
batches the source yields. Why: the engine relies on contiguous batches and stable market ids.
"""

import threading

import duckdb
import pytest
from test_live_chain_decode import CONDITION, abi_bytes, fill_log, price_feed_calldata

from undercurrent.live import decode
from undercurrent.live.chain import AUDIT_STATS, Checkpoint
from undercurrent.live.market_names import DEEP_WINDOWS, FRESH_WINDOWS, MarketResolver
from undercurrent.live.source import PolygonSource, chain_tail, compare_rows
from undercurrent.live.types import TRADE_SCHEMA

KNOWN = "0x01" + "1" * 30 + "0" * 32
NEW = CONDITION
FEED = "0x01" + "2" * 30 + "0" * 32
OLD_CTF = "0x" + "5" * 64


class Chain:
    """Answers the client calls the source and resolver make."""

    def __init__(self, fills=(), head=200):
        self.fills, self.top = list(fills), head
        self.stats = {"requests": 0, "errors": 0, **dict.fromkeys(AUDIT_STATS, 0)}
        self.errors, self.mismatches, self.backlog, self.late_gaps = [], [], [], []

    def confirmed_head(self):
        return self.top

    def head(self):
        return self.top

    def block_timestamp(self, number):
        return number * 2

    def get_logs_audited(self, address, topics, low, high):
        return self.get_logs(address, topics, low, high)

    def audit_backlog(self, address, topics):
        pass

    def get_logs(self, address, topics, low, high, filtered=False):
        first = topics[0]
        if first == decode.ORDER_FILLED:
            return [x for x in self.fills if low <= int(x["blockNumber"], 16) <= high]
        if isinstance(first, list) and decode.MARKET_CREATED in first:
            out = []
            if NEW in topics[1]:
                payload = b'{"title": "Fresh market?", "res_data": [[0, "No"], [1, "Yes"]]}'
                out.append({"address": decode.ORACLE_AGGREGATOR,
                            "topics": [decode.MARKET_CREATED, NEW],
                            "data": abi_bytes(payload, [0, 1])})
            if FEED in topics[1]:
                out.append({"address": decode.PRICE_FEED_MODULE, "transactionHash": "0xfeed",
                            "topics": [decode.MODULE_REGISTERED, FEED], "data": "0x"})
            return out
        if first == decode.MARKET_RESOLVED:
            return [{"topics": [first, NEW], "data": hex(10**18), "blockNumber": hex(high)}]
        return []

    def call(self, method, params):
        if method == "eth_getTransactionReceipt":
            return {"logs": [{"address": decode.PRICE_FEED_MODULE,
                              "topics": [decode.MODULE_REGISTERED, FEED]}]}
        return {"input": price_feed_calldata([(FEED, "ETH_USD_TWAP_60", 300, 1_797_054_300)])}


@pytest.fixture
def warehouse(tmp_path):
    path = tmp_path / "warehouse.duckdb"
    con = duckdb.connect(str(path))
    con.execute("CREATE TABLE markets (id VARCHAR, question VARCHAR, condition_id VARCHAR, "
                "token1 VARCHAR, token2 VARCHAR, answer1 VARCHAR, answer2 VARCHAR)")
    con.execute("CREATE TABLE trades (block_number UBIGINT)")
    con.execute("INSERT INTO trades VALUES (100)")
    con.executemany("INSERT INTO markets VALUES (?,?,?,?,?,?,?)", [
        ["10", "Known V3?", KNOWN, str(int(KNOWN, 16)), str(int(KNOWN, 16) + 1), "Yes", "No"],
        ["11", "Known V2?", OLD_CTF, "111", "222", "Up", "Down"]])
    con.close()
    return path


def resolver(tmp_path, warehouse, chain):
    return MarketResolver(tmp_path / "live" / "markets.sqlite", chain, warehouse=warehouse)


def test_tokens_get_dataset_ids_or_condition_ids(tmp_path, warehouse):
    names = resolver(tmp_path, warehouse, Chain())
    tokens = {int(KNOWN, 16) + 1: True, int(NEW, 16): True, 222: False, 999: False}
    info = names.map_tokens(tokens, 1, 2)
    known = info[int(KNOWN, 16) + 1]
    assert (known.market_id, known.side) == ("10", "token2")
    assert info[int(NEW, 16)].market_id == f"c:{NEW}"
    assert (info[222].market_id, info[222].side, info[222].condition_id) == ("11", "token2",
                                                                          OLD_CTF)
    assert (info[999].market_id, info[999].condition_id) == ("t:999", "")
    assert names.map_tokens(tokens, 3, 4) == info  # from the cache
    assert names.name("10") == "Known V3?"
    assert names.name(f"c:{NEW}") == f"Market {NEW[:12]}…"


def test_names_and_resolutions_arrive_later(tmp_path, warehouse):
    names = resolver(tmp_path, warehouse, Chain())
    names.map_tokens({int(NEW, 16): True, int(FEED, 16): True}, 1, 2)
    assert {c for c, _ in names.pending()} == {NEW, FEED}
    assert names.resolve_pending() == 2
    assert names.name(f"c:{NEW}") == "Fresh market?"
    assert names.name(f"c:{FEED}") == ("Price-feed market ETH_USD_TWAP_60, 5-minute window from "
                                       "2026-12-12 05:45 UTC")
    names.note_range(5, 9)
    names.note_range(10, 12)
    assert names.poll_resolutions() == 1
    assert names.market(f"c:{NEW}")["resolved_price"] == 1.0


def test_lookup_gives_focus_end_time_and_question(tmp_path, warehouse):
    con = duckdb.connect(str(warehouse))
    con.execute("INSERT INTO markets VALUES ('12', 'Bitcoin Up or Down - 5PM', '0x6', '5', '6', "
                "'Up', 'Down')")
    con.close()
    names = resolver(tmp_path, warehouse, Chain())
    names.map_tokens({int(KNOWN, 16): True, int(NEW, 16): True, int(FEED, 16): True}, 1, 2)
    ids = ["10", "12", f"c:{NEW}", f"c:{FEED}", "t:999", "404"]
    before = names.lookup(ids)
    assert before["10"] == (True, None, "Known V3?")
    assert before["12"] == (False, None, "Bitcoin Up or Down - 5PM")  # not traded yet
    assert before["t:999"] == (False, None, None)  # its side is unknown, so it is never analysed
    assert {before[i] for i in (ids[2], ids[3], "404")} == {(None, None, None)}
    names.resolve_pending()
    after = names.lookup(ids)
    assert after[f"c:{NEW}"] == (True, None, "Fresh market?")
    focus, end_ts, question = after[f"c:{FEED}"]
    assert (focus, end_ts) == (False, 1_797_054_300 + 300) and question.startswith("Price-feed")


def test_unreadable_price_feed_registration_is_still_not_focus(tmp_path, warehouse):
    class Unreadable(Chain):
        def call(self, method, params):
            out = super().call(method, params)
            return dict(out, input="0x00") if "input" in out else out

    names = resolver(tmp_path, warehouse, Unreadable())
    names.map_tokens({int(FEED, 16): True}, 1, 2)
    names.resolve_pending()
    assert names.pending() == []
    assert names.lookup([f"c:{FEED}"]) == {f"c:{FEED}": (False, None, None)}


def test_unknown_side_is_marked(tmp_path, warehouse):
    names = resolver(tmp_path, warehouse, Chain())
    info = names.map_tokens({999: False, 222: False}, 1, 2)
    assert not info[999].side_known and info[222].side_known
    assert not names.side_known(info[999].market_id) and names.side_known("11")


def test_unfindable_market_is_marked_and_not_searched_again(tmp_path, warehouse):
    names = resolver(tmp_path, warehouse, Chain())
    other = "0x01" + "3" * 30 + "0" * 32
    names.map_tokens({int(other, 16): True}, 1, 2)
    assert names.resolve_pending() == 0
    assert names.pending() == []
    assert names.source_counts() == {"not_found": 1}


def chain_with_fills():
    exchange = "0xe3333700ca9d93003f00f0f71f8515005f6c00aa"
    return Chain([
        fill_log(0, int(KNOWN, 16), 560_000, 1_000_000, block=10, index=1, stamp=20),
        fill_log(0, int(KNOWN, 16), 560_000, 1_000_000, taker=exchange, block=10, index=2),
        fill_log(1, 0x03 << 248, 1_000_000, 500_000, block=11, index=1),
        fill_log(1, int(NEW, 16), 1_000_000, 500_000, block=13, index=1, stamp=None)])


def source(tmp_path, warehouse, chain, **kw):
    return PolygonSource(client=chain, resolver=resolver(tmp_path, warehouse, chain),
                         poll_seconds=0.01, names_in_background=False, **kw)


def test_backfill_covers_the_range_exactly(tmp_path, warehouse):
    src = source(tmp_path, warehouse, chain_with_fills(), max_blocks=2)
    batches = list(src.backfill(10, 14))
    assert [(b.from_block, b.to_block) for b in batches] == [(10, 11), (12, 13), (14, 14)]
    assert all(b.trades.schema == TRADE_SCHEMA for b in batches)
    rows = [r for b in batches for r in b.trades.to_pylist()]
    assert [(r["block_number"], r["market_id"]) for r in rows] == [(10, "10"), (13, f"c:{NEW}")]
    assert [r["timestamp"] for r in rows] == [20, 26]  # missing time read from the block
    assert batches[1].trades.num_rows == 1 and batches[2].trades.num_rows == 0
    assert batches[2].to_ts == 28
    assert src.combo_fills == 1


def test_follow_checkpoints_only_consumed_batches(tmp_path, warehouse):
    chain = chain_with_fills()
    chain.top = 13
    checkpoint = Checkpoint(tmp_path / "cp.json")
    src = source(tmp_path, warehouse, chain, checkpoint=checkpoint, max_blocks=2)
    checkpoint.save(9)
    stream = src.batches()
    assert next(stream).to_block == 11
    assert checkpoint.load() == 9
    assert (next(stream).from_block, checkpoint.load()) == (12, 11)
    chain.top = 15
    third = next(stream)
    assert (third.from_block, third.to_block, checkpoint.load()) == (14, 15, 13)
    stream.close()
    again = source(tmp_path, warehouse, chain, checkpoint=checkpoint)
    assert next(again.batches()).from_block == 14


def test_compare_rows_counts_repeated_keys_on_both_sides():
    row = {f.name: 1.0 for f in TRADE_SCHEMA}
    row.update(block_number=1, log_index=1)
    result = compare_rows([row, dict(row)], [row, dict(row), dict(row)])
    assert (result["duplicate_dataset_keys"], result["duplicate_chain_keys"]) == (1, 2)
    assert (result["matched"], result["missing"], result["extra"]) == (1, [], [])


def test_compare_rows_counts_differences():
    row = {f.name: 1.0 for f in TRADE_SCHEMA}
    row.update(block_number=1, log_index=1)
    other = dict(row, price=2.0, maker="x")
    result = compare_rows([row, dict(row, log_index=2)], [other, dict(row, log_index=3)])
    assert result["missing"] == [(1, 2)] and result["extra"] == [(1, 3)]
    assert result["field_mismatches"] == {"maker": 1, "price": 1}


def test_chain_tail_reports_lag_and_named_share(tmp_path, warehouse):
    chain = chain_with_fills()
    chain.top = 13
    src = source(tmp_path, warehouse, chain)
    chain.top = 10  # tail starts at the newest safe block
    out = chain_tail(0.005, src, log=lambda m: None)
    assert (out["fills"], out["blocks"]) == (1, 1)
    assert out["lag_seconds"] is not None and out["combo_fills_left_out"] == 0


def test_dataset_is_read_from_parquet_when_the_warehouse_is_held(tmp_path, warehouse):
    parquet = tmp_path / "markets.parquet"
    other = duckdb.connect(str(warehouse), read_only=True, config={"threads": 1})
    other.execute(f"COPY markets TO '{parquet}' (FORMAT parquet)")
    names = MarketResolver(tmp_path / "cache.sqlite", Chain(), warehouse=warehouse,
                           markets_file=parquet)
    info = names.map_tokens({222: False}, 1, 2)
    other.close()
    assert info[222].market_id == "11"


class PreparedChain(Chain):
    """A chain on which one new CTF condition was prepared."""

    condition = "0x" + "7" * 64

    def get_logs(self, address, topics, low, high, filtered=False):
        if topics == [decode.CONDITION_PREPARATION]:
            self.stats["requests"] += 1
            prepared = [{"topics": [topics[0], self.condition], "data": "0x" + f"{2:064x}"}]
            return prepared if low <= 100_000 <= high else []
        return []


def test_new_ctf_condition_is_indexed_and_the_position_kept(tmp_path, warehouse):
    chain = PreparedChain()
    token = int(decode.ctf_tokens(chain.condition, decode.USDCE)[1][0])
    names = resolver(tmp_path, warehouse, chain)
    info = names.map_tokens({token: False}, 100_000, 100_100)
    assert (info[token].condition_id, info[token].side) == (chain.condition, "token2")
    asked = chain.stats["requests"]
    names.index_conditions()  # already done up to that block
    assert chain.stats["requests"] == asked


def test_follower_leaves_indexing_to_the_thread(tmp_path, warehouse):
    chain = PreparedChain()
    token = int(decode.ctf_tokens(chain.condition, decode.USDCE)[0][0])
    names = resolver(tmp_path, warehouse, chain)
    names._thread = threading.current_thread()  # stands for a running name thread
    assert names.map_tokens({token: False}, 100_000, 100_100)[token].condition_id == ""
    assert chain.stats["requests"] == 0
    names._thread = None
    names.index_conditions()
    assert names.map_tokens({token: False}, 100_000, 100_100)[token].side == "token1"


def test_source_keeps_no_checkpoint_unless_given_one(tmp_path, warehouse, monkeypatch):
    monkeypatch.setenv("UNDERCURRENT_DATA", str(tmp_path))
    chain = chain_with_fills()
    chain.top = 13
    src = source(tmp_path, warehouse, chain, max_blocks=2)
    stream = src.batches(start_block=10)
    next(stream), next(stream)
    stream.close()
    assert not (tmp_path / "live" / "chain_checkpoint.json").exists()


def test_a_start_block_is_exact_and_ignores_the_checkpoint(tmp_path, warehouse):
    chain = chain_with_fills()
    chain.top = 15
    checkpoint = Checkpoint(tmp_path / "cp.json")
    checkpoint.save(13)
    src = source(tmp_path, warehouse, chain, checkpoint=checkpoint, max_blocks=2)
    stream = src.batches(start_block=10)
    assert [next(stream).from_block, next(stream).from_block] == [10, 12]
    stream.close()
    assert checkpoint.load() == 13


class DeepChain(Chain):
    """The market's creation lies far behind the newest block."""

    def get_logs(self, address, topics, low, high, filtered=False):
        if isinstance(topics[0], list) and decode.MARKET_CREATED in topics[0]:
            self.stats["requests"] += 1
            return super().get_logs(address, topics, low, high) if low <= 5_000 else []
        return super().get_logs(address, topics, low, high, filtered)


def test_old_creations_are_reached_over_several_short_passes(tmp_path, warehouse):
    chain = DeepChain(head=200_000)
    names = resolver(tmp_path, warehouse, chain)
    names.map_tokens({int(NEW, 16): True}, 1, 2)
    passes = 0
    while names.pending():
        before = chain.stats["requests"]
        names.resolve_pending()
        assert chain.stats["requests"] - before <= FRESH_WINDOWS + DEEP_WINDOWS
        passes += 1
    assert passes > 1
    assert names.name(f"c:{NEW}") == "Fresh market?"


def test_indexing_still_works_after_the_thread_was_stopped(tmp_path, warehouse):
    chain = PreparedChain()
    token = int(decode.ctf_tokens(chain.condition, decode.USDCE)[0][0])
    names = resolver(tmp_path, warehouse, chain)
    names.start(every_seconds=0.01)
    names.stop()
    assert names.map_tokens({token: False}, 100_000, 100_100)[token].side == "token1"


def test_new_arrivals_do_not_hold_up_an_old_market(tmp_path, warehouse):
    names = resolver(tmp_path, warehouse, DeepChain(head=700_000))
    names.map_tokens({int(NEW, 16): True}, 1, 2)
    for number in range(40):
        # Another market that can never be found turns up before every pass.
        names.map_tokens({int("0x01" + f"{number:030x}" + "0" * 32, 16): True}, 1, 2)
        names.resolve_pending()
        if names.name(f"c:{NEW}") == "Fresh market?":
            break
    assert names.name(f"c:{NEW}") == "Fresh market?"
    assert number < 10


def test_a_token_of_unknown_side_is_never_a_focus_market(tmp_path, monkeypatch):
    monkeypatch.setenv("UNDERCURRENT_DATA", str(tmp_path))
    resolver = MarketResolver.__new__(MarketResolver)
    monkeypatch.setattr(MarketResolver, "_query", lambda self, sql, params=(): [])
    assert resolver.lookup(["t:123", "c:0xab"]) == {
        "t:123": (False, None, None), "c:0xab": (None, None, None)}
