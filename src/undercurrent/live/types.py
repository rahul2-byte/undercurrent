"""The contract between live trade sources and the live engine.

What: one trade batch format and the interface a source must offer. Two sources produce it: a
replay of the warehouse, and the Polygon chain follower.

Why: the engine must not know where trades come from. Then a replay of past data is a fair test of
what the engine does on the live chain, and the two can be built and tested separately.
"""

from __future__ import annotations

from collections.abc import Iterator
from dataclasses import dataclass
from typing import Protocol

import pyarrow as pa

# Same names, units and meaning as the warehouse view `trades`. One row per fill.
TRADE_SCHEMA = pa.schema([
    ("timestamp", pa.uint64()),         # block time, unix seconds
    ("block_number", pa.uint64()),
    ("log_index", pa.uint32()),
    ("transaction_hash", pa.string()),
    ("contract", pa.string()),          # CTF_EXCHANGE_V3, CTF_EXCHANGE_V2, NEGRISK_CTF_EXCHANGE_V2
    ("market_id", pa.string()),         # dataset id if known, else "c:" + condition_id
    ("condition_id", pa.string()),
    ("asset_id", pa.string()),          # outcome token id, decimal string
    ("maker", pa.string()),             # lower-case 0x address
    ("taker", pa.string()),
    ("taker_direction", pa.string()),   # BUY or SELL
    ("nonusdc_side", pa.string()),      # token1 (YES) or token2 (NO)
    ("price", pa.float64()),
    ("yes_price", pa.float64()),
    ("usd_amount", pa.float64()),
    ("token_amount", pa.float64()),
])


@dataclass(frozen=True)
class TradeBatch:
    """Every fill of blocks [from_block, to_block], sorted by (block_number, log_index).

    An empty table is valid and still moves the clock: `to_ts` is the time of `to_block`.
    Batches never overlap and never skip blocks.
    """

    trades: pa.Table
    from_block: int
    to_block: int
    to_ts: int


class TradeSource(Protocol):
    name: str  # "replay" or "polygon"

    def batches(self, start_block: int | None = None) -> Iterator[TradeBatch]:
        """Yield batches in chain order, from start_block (or the source's default start)."""
        ...
