"""The Polygon trade source: `PolygonSource` yields `TradeBatch`es from the chain.

It follows the newest safe block, starting at a block the consumer names. Why the consumer keeps
the position: only the engine knows which trades it has really stored, so its checkpoint is the
one resume point. One `fetch` builds every batch, including the audit against a second node.
"""

from __future__ import annotations

import threading
from collections.abc import Iterator

import pyarrow as pa

from undercurrent import config
from undercurrent.live import decode
from undercurrent.live.chain import RpcClient, RpcError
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
                 poll_seconds: float = POLL_SECONDS,
                 max_blocks: int = MAX_BATCH_BLOCKS, stop: threading.Event | None = None,
                 names_in_background: bool = True):
        self.client = client or RpcClient(audit_path=config.live_dir() / "chain_audit.json")
        self.resolver = resolver or default_resolver(self.client)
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

    def batches(self, start_block: int | None = None) -> Iterator[TradeBatch]:
        """Follow the chain from exactly `start_block`; without it, from the newest safe block.

        Runs until `stop` is set. A failed request is retried with the same blocks, so there is
        never a gap.
        """
        next_block = start_block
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
                next_block = batch.to_block + 1
                if next_block > self.confirmed:
                    self.stop.wait(self.poll_seconds)
        finally:
            if self.names_in_background:
                self.resolver.stop()
