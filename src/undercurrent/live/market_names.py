"""Which market a token belongs to, and what that market is called, read from the chain.

What: maps the token ids of fills to (market id, condition id, outcome side), and later fills in
titles, outcome labels and resolutions. Everything learned is cached in SQLite in `data/live/`.

Why this way: a fill needs its market at once, but a title can wait. So the two are separate:
`map_tokens` uses the cache, the dataset's market list and at most a few log queries, while
titles are looked up later in batches by `resolve_pending` (or its background thread). Markets
the dataset knows keep their dataset id and question; all others are "c:" + condition id. A
title is only taken from the same event, or the same transaction, that names its condition id.
"""

from __future__ import annotations

import sqlite3
import threading
from collections.abc import Iterable
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path

import duckdb

from undercurrent.live import decode
from undercurrent.live.chain import RpcClient, RpcError
from undercurrent.live.engine_meta import UNKNOWN, MarketMeta
from undercurrent.warehouse.build import is_short_horizon

WINDOW = 10_000  # blocks per filtered log query
TOPIC_BATCH = 500  # condition ids per query
# The dataset's market list misses markets that had not traded when it was made. Titles for such
# markets were found up to 500,000 blocks before its last trade, so search well past that; the
# walk back stops as soon as every wanted market is found.
TITLE_MARGIN = 800_000
CTF_MARGIN = 100_000  # the V2 index is read in one go by the follower, so keep it short
DEFAULT_LOOKBACK = 400_000  # without a dataset: about a week of blocks
# Price-feed names cost two requests each, text titles almost none, so the former wait in a queue.
FEED_TXS_PER_PASS = 15
# One pass stays short, so that new markets and the CTF index are not kept waiting. Markets are
# mostly listed a day or more before they trade, so the sweep does most of the finding.
FRESH_WINDOWS = 3  # searched at once for markets just seen
DEEP_WINDOWS = 15  # how much further back one pass takes the sweep for markets not found yet

SCHEMA = """
CREATE TABLE IF NOT EXISTS tokens (
    token_id TEXT PRIMARY KEY, condition_id TEXT NOT NULL, side TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS markets (
    condition_id TEXT PRIMARY KEY,
    market_id TEXT NOT NULL,
    kind TEXT NOT NULL,          -- 'v3' or 'ctf' (V2 and neg-risk)
    question TEXT,
    answer1 TEXT,                -- outcome labels, NULL when not stated
    answer2 TEXT,
    source TEXT,                 -- dataset, oracle, uma, price_feed, not_found; NULL = pending
    first_block INTEGER,
    resolved_price REAL,         -- V3 oracle answer: 1 = token1 won, 0 = token2, 0.5 = split
    resolved_block INTEGER,
    end_ts INTEGER);             -- only when stated on chain at creation (price-feed markets)
CREATE INDEX IF NOT EXISTS markets_id ON markets (market_id);
CREATE TABLE IF NOT EXISTS meta (key TEXT PRIMARY KEY, value TEXT NOT NULL);
"""


@dataclass(frozen=True)
class TokenInfo:
    market_id: str
    condition_id: str
    side: str  # token1 or token2
    side_known: bool = True  # False: `side` is a placeholder, see `unmapped`


def unmapped(token_id: int) -> TokenInfo:
    """A CTF token whose condition is nowhere to be found: the token is its own market.

    Guessing which outcome it is would invert prices, so it is treated as token1 of a market of
    its own (`t:` id, no condition id). Its fills are still counted and priced correctly.
    `side_known` is False, and `MarketResolver.side_known` says the same from the market id:
    such a market must stay out of anything that depends on which outcome was bought.
    """
    return TokenInfo(f"t:{token_id}", "", "token1", side_known=False)


def feed_question(feed: decode.PriceFeed) -> str:
    """Says only what the registration states; nothing about the payout rule."""
    seconds = feed.window_seconds
    length = (f"{seconds // 3600}-hour" if seconds % 3600 == 0 else
              f"{seconds // 60}-minute" if seconds % 60 == 0 else f"{seconds}-second")
    start = datetime.fromtimestamp(feed.start_ts, UTC).strftime("%Y-%m-%d %H:%M UTC")
    return f"Price-feed market {feed.feed}, {length} window from {start}"


def short_name(market_id: str, condition_id: str) -> str:
    return f"Market {condition_id[:12]}…" if condition_id else f"Token {market_id[2:14]}…"


def _marks(items: list | set) -> str:
    return ",".join("?" * len(items))


def _batches(items: list, size: int = TOPIC_BATCH) -> Iterable[list]:
    for i in range(0, len(items), size):
        yield items[i:i + size]


class MarketResolver:
    def __init__(self, cache_path: Path, client: RpcClient, warehouse: Path | None = None,
                 markets_file: Path | None = None):
        self.client = client
        self.warehouse, self.markets_file = warehouse, markets_file
        cache_path.parent.mkdir(parents=True, exist_ok=True)
        self._db = sqlite3.connect(cache_path, check_same_thread=False, isolation_level=None,
                                   timeout=30)
        self._db.execute("PRAGMA journal_mode=WAL")
        self._db.executescript(SCHEMA)
        if "end_ts" not in {r[1] for r in self._db.execute("PRAGMA table_info(markets)")}:
            self._db.execute("ALTER TABLE markets ADD COLUMN end_ts INTEGER")
        self._lock = threading.RLock()
        self._ranges: list[tuple[int, int]] = []  # followed blocks not yet read for resolutions
        self._stop = threading.Event()
        self._thread: threading.Thread | None = None
        self._index_to = 0  # CTF conditions are wanted up to this block
        self._searched: dict[str, int] = {}  # condition -> lowest block window searched
        self._sweeps: dict[str, tuple[set[str], int]] = {}  # kind -> (conditions, next window)
        self._feed_txs: dict[str, set[str]] = {}  # registration tx -> conditions to name
        self.errors = 0
        self._forget_if_dataset_changed()

    def close(self) -> None:
        self.stop()
        self._db.close()

    # --- cache ----------------------------------------------------------------------------

    def _query(self, sql: str, params: tuple | list = ()) -> list:
        with self._lock:
            return self._db.execute(sql, params).fetchall()

    def _write(self, sql: str, rows: list) -> None:
        with self._lock:
            self._db.execute("BEGIN")
            self._db.executemany(sql, rows)
            self._db.execute("COMMIT")

    def _meta(self, key: str) -> str | None:
        row = self._query("SELECT value FROM meta WHERE key = ?", (key,))
        return row[0][0] if row else None

    def _set_meta(self, key: str, value: object) -> None:
        self._write("INSERT OR REPLACE INTO meta VALUES (?, ?)", [(key, str(value))])

    def _forget_if_dataset_changed(self) -> None:
        """A rebuilt dataset may know markets we had to name ourselves, so look them up again."""
        source = self.warehouse or self.markets_file
        stamp = str(source.stat().st_mtime_ns) if source and source.exists() else ""
        if stamp == self._meta("dataset_stamp"):
            return
        with self._lock:
            self._db.execute("DELETE FROM tokens WHERE condition_id IN (SELECT condition_id "
                             "FROM markets WHERE source IS NOT 'dataset')")
            self._db.execute("DELETE FROM markets WHERE source IS NOT 'dataset'")
            self._db.execute("DELETE FROM meta")
        self._set_meta("dataset_stamp", stamp)

    # --- dataset --------------------------------------------------------------------------

    def _dataset(self, sql: str, params: list) -> list:
        """Run a query with `{markets}` replaced by the dataset's market list ([] without one).

        The warehouse is the fast way. The raw parquet file is the other: DuckDB refuses a
        second connection with different settings inside one process, so whoever else holds
        the warehouse open (the live engine, say) must not be able to stop the follower.
        """
        sources = []
        if self.warehouse and self.warehouse.exists():
            sources.append((str(self.warehouse), "markets"))
        if self.markets_file and self.markets_file.exists():
            escaped = str(self.markets_file).replace("'", "''")
            sources.append((":memory:", f"read_parquet('{escaped}')"))
        for number, (path, table) in enumerate(sources, 1):
            try:
                con = duckdb.connect(path, read_only=path != ":memory:",
                                     config={"memory_limit": "500MB", "threads": 2})
                try:
                    return con.execute(sql.format(markets=table), params).fetchall()
                finally:
                    con.close()
            except duckdb.Error:
                if number == len(sources):
                    raise
        return []

    def _floor(self, head: int, margin: int) -> int:
        """Oldest block worth searching: `margin` blocks before the dataset's last trade."""
        last = self._meta("dataset_last_block")
        if last is None:
            last = 0
            if self.warehouse and self.warehouse.exists():
                try:
                    con = duckdb.connect(str(self.warehouse), read_only=True,
                                         config={"memory_limit": "500MB", "threads": 2})
                    try:
                        row = con.execute("SELECT max(block_number) FROM trades").fetchone()
                    finally:
                        con.close()
                except duckdb.Error:  # held by someone else: use the default for now
                    return head - DEFAULT_LOOKBACK
                last = int(row[0] or 0)
            self._set_meta("dataset_last_block", last)
        return max(0, int(last) - margin if int(last) else head - DEFAULT_LOOKBACK)

    # --- tokens -> markets ------------------------------------------------------------------

    def map_tokens(self, tokens: dict[int, bool], from_block: int,
                   to_block: int) -> dict[int, TokenInfo]:
        """`tokens` maps token id -> True if it was traded on the V3 exchange."""
        found = self._cached(tokens)
        missing = {t: v3 for t, v3 in tokens.items() if t not in found}
        if not missing:
            return found

        v3 = {t: decode.v3_condition(t) for t, is_v3 in missing.items() if is_v3}
        v3 = {t: pair for t, pair in v3.items() if pair}
        ctf = [t for t, is_v3 in missing.items() if not is_v3]
        conditions = sorted({cid for cid, _ in v3.values()})
        texts = [str(t) for t in ctf]
        rows = self._dataset(
            "SELECT id, condition_id, token1, token2, question, answer1, answer2 "
            "FROM {markets} WHERE condition_id IN (SELECT unnest(?::VARCHAR[])) "
            "OR token1 IN (SELECT unnest(?::VARCHAR[])) OR token2 IN (SELECT unnest(?::VARCHAR[]))",
            [conditions, texts, texts]) if conditions or texts else []
        by_condition = {r[1]: r for r in rows}

        new_tokens, new_markets = [], []
        for token, (cid, side) in v3.items():
            new_tokens.append((str(token), cid, side))
            new_markets.append(self._market_row(cid, "v3", by_condition.get(cid), from_block))
        wanted = set(texts)
        for row in rows:
            for side, token in (("token1", row[2]), ("token2", row[3])):
                if token in wanted:
                    wanted.discard(token)
                    new_tokens.append((token, row[1], side))
                    new_markets.append(self._market_row(row[1], "ctf", row, from_block))
        self._store(new_tokens, new_markets)

        if wanted:  # CTF markets newer than the dataset
            if wanted - self._known_tokens(wanted):
                self._conditions_from_positions(from_block, to_block)
            if wanted - self._known_tokens(wanted):
                # Indexing all new conditions takes minutes: the thread does it, and these
                # fills stay unmapped until then. Without a thread (backfill), do it now.
                self._index_to = max(self._index_to, to_block)
                if not (self._thread and self._thread.is_alive()):
                    self.index_conditions()
            known = self._query(
                f"SELECT token_id, condition_id FROM tokens WHERE token_id IN ({_marks(wanted)})",
                sorted(wanted))
            self._store([], [self._market_row(cid, "ctf", None, from_block) for _, cid in known])

        found.update(self._cached(missing))
        for token in tokens:
            found.setdefault(token, unmapped(token))
        return found

    def _cached(self, tokens: Iterable[int]) -> dict[int, TokenInfo]:
        out = {}
        for part in _batches([str(t) for t in tokens], 500):
            for token, market_id, cid, side in self._query(
                    "SELECT t.token_id, m.market_id, t.condition_id, t.side FROM tokens t "
                    f"JOIN markets m USING (condition_id) WHERE t.token_id IN ({_marks(part)})",
                    part):
                out[int(token)] = TokenInfo(market_id, cid, side)
        return out

    def _known_tokens(self, tokens: set[str]) -> set[str]:
        return {r[0] for part in _batches(sorted(tokens), 500) for r in self._query(
            f"SELECT token_id FROM tokens WHERE token_id IN ({_marks(part)})", part)}

    @staticmethod
    def _market_row(cid: str, kind: str, dataset_row, block: int) -> tuple:
        if dataset_row:
            market_id, _, _, _, question, answer1, answer2 = dataset_row
            return (cid, str(market_id), kind, question, answer1, answer2, "dataset", block)
        return (cid, f"c:{cid}", kind, None, None, None, None, block)

    def _store(self, tokens: list, markets: list) -> None:
        if tokens:
            self._write("INSERT OR IGNORE INTO tokens VALUES (?, ?, ?)", tokens)
        if markets:
            self._write("INSERT OR IGNORE INTO markets (condition_id, market_id, kind, question, "
                        "answer1, answer2, source, first_block) VALUES (?,?,?,?,?,?,?,?)",
                        markets)

    def _store_ctf(self, conditions: list[str], collaterals: list[str]) -> None:
        self._store([row[:3] for row in decode.ctf_tokens_many(conditions, collaterals)], [])

    def _conditions_from_positions(self, from_block: int, to_block: int) -> None:
        """Splits and merges name the collateral and condition of the tokens they create."""
        logs = self.client.get_logs(
            decode.CTF_ADDRESS, [[decode.POSITION_SPLIT, decode.POSITIONS_MERGE]],
            from_block, to_block)
        pairs = {("0x" + log["data"][26:66], log["topics"][3]) for log in logs
                 if int(log["topics"][2], 16) == 0}
        for collateral in (decode.USDCE, decode.NEGRISK_WRAPPED):
            self._store_ctf(sorted(cid for c, cid in pairs if c == collateral), [collateral])

    def index_conditions(self, max_chunks: int | None = None) -> None:
        """Index CTF conditions prepared since the dataset ended, up to the block wanted.

        The position is saved after every chunk, so this is done once and resumes if stopped.
        """
        target, done = self._index_to, 0
        while target and (max_chunks is None or done < max_chunks):
            cursor = self._meta("prepared_to")
            start = int(cursor) + 1 if cursor else self._floor(target, CTF_MARGIN)
            if start > target or self._stop.is_set():
                return
            end = min(target, start + WINDOW - 1)
            logs = self.client.get_logs(decode.CTF_ADDRESS, [decode.CONDITION_PREPARATION],
                                        start, end, filtered=True)
            self._store_ctf([log["topics"][1] for log in logs
                             if int(log["data"], 16) == 2],  # two outcomes
                            [decode.USDCE, decode.NEGRISK_WRAPPED])
            self._set_meta("prepared_to", end)
            done += 1

    # --- titles ---------------------------------------------------------------------------

    def pending(self, limit: int = 5000) -> list[tuple[str, str]]:
        return self._query("SELECT condition_id, kind FROM markets WHERE source IS NULL "
                           "ORDER BY first_block DESC LIMIT ?", (limit,))

    def resolve_pending(self) -> int:
        """One short pass of title lookups. Returns how many markets it named.

        Markets just seen get the newest blocks searched at once. Those not found there join a
        sweep that goes a few windows further back each pass. A sweep keeps its members until it
        ends, so markets arriving later cannot hold it up; they join the next one.
        """
        rows = self.pending()
        if not rows:
            return 0
        before = self._named_count()
        head = self.client.confirmed_head()
        floor = self._floor(head, TITLE_MARGIN)
        queued = {c for cids in self._feed_txs.values() for c in cids}
        # V2 conditions older than the dataset's end are in its market list, so look less far.
        for kind, search, lowest in (
                ("v3", self._search_v3, floor),
                ("ctf", self._search_ctf, self._floor(head, CTF_MARGIN))):
            wanted = {cid for cid, k in rows if k == kind} - queued
            fresh = {c for c in wanted if c not in self._searched}
            self._walk(search, set(fresh), head // WINDOW, FRESH_WINDOWS, head, lowest)
            members, window = self._sweeps.get(kind, (set(), 0))
            members &= wanted
            if not members:
                members = {c for c in wanted - fresh if c in self._searched}
                window = max((self._searched[c] for c in members), default=0) - 1
            if members:
                window = self._walk(search, members, window, DEEP_WINDOWS, head, lowest)
            self._sweeps[kind] = (members, window)
        self._name_feeds()
        return self._named_count() - before

    def _name_feeds(self) -> None:
        for _ in range(min(FEED_TXS_PER_PASS, len(self._feed_txs))):
            if self._stop.is_set():
                return
            tx = next(reversed(self._feed_txs))  # the latest found
            self._name(self._price_feed_names(tx, self._feed_txs[tx]))
            del self._feed_txs[tx]  # only after it worked, so a failed request is retried

    def _walk(self, search, wanted: set[str], window: int, count: int, head: int,
              floor: int) -> int:
        """Search `count` block windows, newest first, from window number `window`.

        Removes from `wanted` what needs no further search and returns the next window.
        """
        lowest = floor // WINDOW
        while wanted and count and window >= lowest and not self._stop.is_set():
            low, high = max(floor, window * WINDOW), min(head, (window + 1) * WINDOW - 1)
            here = {c for c in wanted if self._searched.get(c, window + 1) > window}
            done: set[str] = set()
            for part in _batches(sorted(here)):
                done |= search(part, low, high)
            self._searched.update(dict.fromkeys(here - done, window))
            wanted -= done
            window, count = window - 1, count - 1
        if window < lowest:  # searched everything: these have no text we can find
            self._write("UPDATE markets SET source = 'not_found' WHERE condition_id = ? "
                        "AND source IS NULL", [(cid,) for cid in wanted])
            wanted.clear()
        return window

    def _named_count(self) -> int:
        return self._query("SELECT count(*) FROM markets WHERE question IS NOT NULL")[0][0]

    def _name(self, rows: list[tuple]) -> None:
        """Rows of (question, answer1, answer2, source, end_ts, condition_id)."""
        self._write("UPDATE markets SET question = ?, answer1 = ?, answer2 = ?, source = ?, "
                    "end_ts = ? WHERE condition_id = ? AND source IS NULL", rows)

    def _search_v3(self, wanted: list[str], low: int, high: int) -> set[str]:
        """Returns the conditions found: named now, or queued as price-feed markets."""
        logs = self.client.get_logs(
            [decode.ORACLE_AGGREGATOR, decode.PRICE_FEED_MODULE],
            [[decode.MARKET_CREATED, decode.MODULE_REGISTERED], wanted], low, high, filtered=True)
        done: set[str] = set()
        named = []
        for log in logs:
            cid = log["topics"][1]
            if log["address"].lower() == decode.PRICE_FEED_MODULE:
                self._feed_txs.setdefault(log["transactionHash"], set()).add(cid)
                done.add(cid)
            elif log["topics"][0] == decode.MARKET_CREATED:
                text = decode.parse_created_data(log["data"])
                if text:
                    named.append((text.question, text.answer1, text.answer2, "oracle", None, cid))
                    done.add(cid)
        self._name(named)
        return done

    def _price_feed_names(self, tx: str, wanted: set[str]) -> list[tuple]:
        receipt = self.client.call("eth_getTransactionReceipt", [tx])
        transaction = self.client.call("eth_getTransactionByHash", [tx])
        registered = [log["topics"][1] for log in receipt["logs"]
                      if log["address"].lower() == decode.PRICE_FEED_MODULE
                      and log["topics"][0] == decode.MODULE_REGISTERED]
        feeds = decode.parse_price_feed_calls(transaction["input"], registered)
        # An unreadable registration still says what kind of market it is: no name, but not focus.
        return [(feed_question(f), None, None, "price_feed", f.start_ts + f.window_seconds, c)
                if (f := feeds.get(c)) else (None, None, None, "price_feed", None, c)
                for c in wanted]

    def _search_ctf(self, wanted: list[str], low: int, high: int) -> set[str]:
        logs = self.client.get_logs(decode.CTF_ADDRESS, [decode.CONDITION_PREPARATION, wanted],
                                    low, high, filtered=True)
        done = set()
        for log in logs:
            cid = log["topics"][1]
            receipt = self.client.call("eth_getTransactionReceipt", [log["transactionHash"]])
            text = decode.condition_text(log, receipt["logs"])
            done.add(cid)
            if text:
                self._name([(text.question, text.answer1, text.answer2, "uma", None, cid)])
            else:
                self._write("UPDATE markets SET source = 'not_found' WHERE condition_id = ? "
                            "AND source IS NULL", [(cid,)])
        return done

    # --- resolutions ------------------------------------------------------------------------

    def note_range(self, from_block: int, to_block: int) -> None:
        with self._lock:
            if self._ranges and self._ranges[-1][1] + 1 == from_block:
                self._ranges[-1] = (self._ranges[-1][0], to_block)
            else:
                self._ranges.append((from_block, to_block))

    def poll_resolutions(self) -> int:
        """Read V3 oracle answers in the followed blocks. Price-feed outcomes are not read."""
        with self._lock:
            ranges, self._ranges = self._ranges, []
        count = 0
        for number, (low, high) in enumerate(ranges):
            try:
                logs = self.client.get_logs(decode.ORACLE_AGGREGATOR, [decode.MARKET_RESOLVED],
                                            low, high, filtered=True)
            except RpcError:
                with self._lock:
                    self._ranges = ranges[number:] + self._ranges
                raise
            rows = [(int(log["data"], 16) / 1e18, int(log["blockNumber"], 16), log["topics"][1])
                    for log in logs]
            self._write("UPDATE markets SET resolved_price = ?, resolved_block = ? "
                        "WHERE condition_id = ?", rows)
            count += len(rows)
        return count

    # --- reading ----------------------------------------------------------------------------

    def market(self, market_id: str) -> dict | None:
        columns = ("condition_id", "market_id", "question", "answer1", "answer2", "source",
                   "resolved_price", "resolved_block")
        rows = self._query(f"SELECT {', '.join(columns)} FROM markets WHERE market_id = ?",
                           (market_id,))
        return dict(zip(columns, rows[0], strict=True)) if rows else None

    def name(self, market_id: str) -> str:
        """Title to show: the question, else a short id."""
        row = self.market(market_id)
        if row and row["question"]:
            return row["question"]
        return short_name(market_id, row["condition_id"] if row else
                          market_id[2:] if market_id.startswith("c:") else "")

    @staticmethod
    def side_known(market_id: str) -> bool:
        """False for `t:` markets, whose token could be either outcome (see `unmapped`)."""
        return not market_id.startswith("t:")

    def lookup(self, ids: Iterable[str]) -> dict[str, MarketMeta]:
        """Market metadata for the engine: {id: (focus, end_ts, question)}.

        `focus` is False for price-feed and other short-horizon markets and None while nothing
        is known. `end_ts` is given only when the chain stated it at creation. Ids the follower
        has not seen are looked up in the dataset's market list.
        """
        out: dict = dict.fromkeys(ids, UNKNOWN)
        for i in out:  # which outcome such a token is stays unknown, so its price means nothing
            if not self.side_known(i):
                out[i] = MarketMeta(False)
        unseen = set(out)
        for part in _batches(list(out), 500):
            for market_id, question, source, end_ts in self._query(
                    "SELECT market_id, question, source, end_ts FROM markets "
                    f"WHERE market_id IN ({_marks(part)})", part):
                unseen.discard(market_id)
                focus = False if source == "price_feed" else (
                    not is_short_horizon(question) if question else None)
                out[market_id] = MarketMeta(focus, end_ts, question)
        wanted = sorted(i for i in unseen if ":" not in i)
        if wanted:
            for market_id, question in self._dataset(
                    "SELECT CAST(id AS VARCHAR), question FROM {markets} "
                    "WHERE CAST(id AS VARCHAR) IN (SELECT unnest(?::VARCHAR[]))", [wanted]):
                if question:
                    out[market_id] = MarketMeta(not is_short_horizon(question), None, question)
        return out

    def named_ids(self) -> set[str]:
        return {r[0] for r in self._query(
            "SELECT market_id FROM markets WHERE question IS NOT NULL")}

    def source_counts(self) -> dict[str, int]:
        return {r[0] or "pending": r[1] for r in self._query(
            "SELECT source, count(*) FROM markets GROUP BY source")}

    # --- background -------------------------------------------------------------------------

    def start(self, every_seconds: float = 2.0) -> None:
        """Name markets and read resolutions in a thread, so ingestion never waits for them."""
        if self._thread and self._thread.is_alive():
            return
        self._stop.clear()

        def work() -> None:
            while not self._stop.is_set():
                try:
                    # The index decides which market a fill belongs to, so it goes first.
                    self.index_conditions(max_chunks=10)
                    self.resolve_pending()
                    self.poll_resolutions()
                except Exception as err:  # names are optional; never let them stop the follower
                    self.errors += 1
                    print(f"market names: {type(err).__name__}: {err}", flush=True)
                self._stop.wait(every_seconds)

        self._thread = threading.Thread(target=work, name="market-names", daemon=True)
        self._thread.start()

    def stop(self) -> None:
        self._stop.set()
        if self._thread:
            self._thread.join(timeout=60)
            if self._thread.is_alive():  # still in a request: leave it told to stop
                return
            self._thread = None
        self._stop.clear()  # later direct calls (a backfill) must still work
