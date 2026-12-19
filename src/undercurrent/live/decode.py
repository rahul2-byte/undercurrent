"""Pure functions that turn Polygon logs and calldata into our trade rows and market text.

What: decodes the exchanges' `OrderFilled` event, derives which market and outcome a token id
belongs to, and reads titles from market-creation events. No network and no files here.

Why this way: keeping the decoding pure lets tests replay recorded logs offline, and the parity
test compare exactly this code with the archive. Amounts stay exact integers until the last
division. Keccak-256 is written out below because Python's `sha3_256` is a different function
and the project adds no dependency for one hash.
"""

from __future__ import annotations

import json
import re
import unicodedata
from dataclasses import dataclass

import numpy as np

USDC_DECIMALS = 10**6  # collateral and outcome tokens both use 6 decimals
AMOUNT_DECIMALS, PRICE_DECIMALS = 2, 6  # as stored by the dataset

EXCHANGES: dict[str, str] = {
    "0xe3333700ca9d93003f00f0f71f8515005f6c00aa": "CTF_EXCHANGE_V3",
    "0xe111180000d2663c0091e4f400237545b87b996b": "CTF_EXCHANGE_V2",
    "0xe2222d279d744050d28e00520010520000310f59": "NEGRISK_CTF_EXCHANGE_V2",
}
V3_CONTRACT = "CTF_EXCHANGE_V3"

# Gnosis Conditional Tokens (V2 markets) and the two collaterals their outcome tokens use.
CTF_ADDRESS = "0x4d97dcd97ec945f40cf65f87097ace5ea0476045"
USDCE = "0x2791bca1f2de4661ed88a30c99a7a9449aa84174"
NEGRISK_WRAPPED = "0x3a3bd7bb9528e159577f7c2e685cc81a765002e2"

# V3 market creation and resolution.
ORACLE_AGGREGATOR = "0x53703dd6129d723066b6362510e5ae2fecd48218"
PRICE_FEED_MODULE = "0xc12ec12e0000326890ca5560def5eb5c22b16814"

# --- Keccak-256 ---------------------------------------------------------------------------

_ROUND_CONSTANTS = (
    0x1, 0x8082, 0x800000000000808A, 0x8000000080008000, 0x808B, 0x80000001,
    0x8000000080008081, 0x8000000000008009, 0x8A, 0x88, 0x80008009, 0x8000000A,
    0x8000808B, 0x800000000000008B, 0x8000000000008089, 0x8000000000008003,
    0x8000000000008002, 0x8000000000000080, 0x800A, 0x800000008000000A,
    0x8000000080008081, 0x8000000000008080, 0x80000001, 0x8000000080008008,
)
_ROTATIONS = ((0, 36, 3, 41, 18), (1, 44, 10, 45, 2), (62, 6, 43, 15, 61),
              (28, 55, 25, 21, 56), (27, 20, 39, 8, 14))
_MASK = (1 << 64) - 1
_RATE = 136
# (from lane, to lane, column, rotation) of one round's rho and pi steps; lane = x + 5 * y.
_MOVES = tuple((x + 5 * y, y + 5 * ((2 * x + 3 * y) % 5), x, _ROTATIONS[x][y])
               for x in range(5) for y in range(5))


def _rotate(lane, bits: int):
    return lane if bits == 0 else ((lane << bits) | (lane >> (64 - bits))) & _MASK


def _permute(a: list) -> list:
    """Keccak-f[1600] on 25 lanes, each a Python int or a numpy uint64 array (many at once)."""
    for rc in _ROUND_CONSTANTS:
        c = [a[x] ^ a[x + 5] ^ a[x + 10] ^ a[x + 15] ^ a[x + 20] for x in range(5)]
        d = [c[x - 1] ^ _rotate(c[(x + 1) % 5], 1) for x in range(5)]
        b = [0] * 25
        for source, target, x, bits in _MOVES:
            b[target] = _rotate(a[source] ^ d[x], bits)
        a = [b[i] ^ (~b[i - i % 5 + (i + 1) % 5] & b[i - i % 5 + (i + 2) % 5]) for i in range(25)]
        a[0] = a[0] ^ rc
    return a


def _pad(data: bytes) -> bytearray:
    padded = bytearray(data)
    padded.append(0x01)
    padded.extend(b"\0" * (-len(padded) % _RATE))
    padded[-1] |= 0x80
    return padded


def keccak256(data: bytes) -> bytes:
    """Ethereum's Keccak-256 (original padding, not NIST SHA-3)."""
    padded = _pad(data)
    a = [0] * 25
    for start in range(0, len(padded), _RATE):
        for i in range(_RATE // 8):
            a[i] ^= int.from_bytes(padded[start + 8 * i:start + 8 * i + 8], "little")
        a = _permute(a)
    return b"".join(lane.to_bytes(8, "little") for lane in a[:4])


def keccak256_many(messages: list[bytes]) -> list[bytes]:
    """`keccak256` of many messages shorter than one block, computed side by side.

    Indexing new markets takes tens of thousands of hashes; one at a time in Python that was
    minutes of CPU, which also slowed the follower.
    """
    if not messages:
        return []
    if any(len(m) >= _RATE for m in messages):
        raise ValueError("keccak256_many takes single-block messages only")
    blocks = np.frombuffer(b"".join(_pad(m) for m in messages), dtype="<u8")
    lanes = blocks.reshape(len(messages), _RATE // 8).T.astype(np.uint64)
    zeros = np.zeros(len(messages), dtype=np.uint64)
    out = _permute([*lanes, *[zeros] * (25 - len(lanes))])
    digests = np.stack(out[:4], axis=1).astype("<u8").tobytes()
    return [digests[i:i + 32] for i in range(0, len(digests), 32)]


def topic(signature: str) -> str:
    """topic0 of an event signature, as the node reports it."""
    return "0x" + keccak256(signature.encode()).hex()


ORDER_FILLED = "0xd543adfd945773f1a62f74f0ee55a5e3b9b1a28262980ba90b1a89f2ea84d8ee"
CONDITION_PREPARATION = topic("ConditionPreparation(bytes32,address,bytes32,uint256)")
POSITION_SPLIT = topic("PositionSplit(address,address,bytes32,bytes32,uint256[],uint256)")
POSITIONS_MERGE = topic("PositionsMerge(address,address,bytes32,bytes32,uint256[],uint256)")
# Signatures of the V3 oracle events are unpublished; these are the topics seen on chain.
MARKET_CREATED = "0x459464e3d93204e986f0b20e33596daba585b1f37d5afe1eb1821551f7cb6f49"
# V2: the question text is logged by the condition's oracle when the condition is prepared.
QUESTION_INITIALIZED = topic(  # UMA adapter; topic 1 is the question id
    "QuestionInitialized(bytes32,uint256,address,bytes,address,uint256,uint256)")
# Neg-risk adapter; topics are (event group id, question id).
QUESTION_PREPARED = topic("QuestionPrepared(bytes32,bytes32,uint256,bytes)")
MARKET_RESOLVED = "0xf90cfb6e6e4a1d80aaf0d4c187351de7da1873909a712c23b7858bf65f22288f"
MODULE_REGISTERED = "0xac441911eac0e33a5e77f3fc8534bcb4c3a2814dc0e9a5f77e9a8458c5a360de"


# --- Fills --------------------------------------------------------------------------------


@dataclass(frozen=True)
class Fill:
    """One `OrderFilled` log, amounts as the chain's integers."""

    block_number: int
    log_index: int
    transaction_hash: str
    timestamp: int | None
    contract: str
    maker: str
    taker: str
    side: int  # the maker order's side: 0 = buys tokens, 1 = sells tokens
    token_id: int
    maker_amount: int
    taker_amount: int
    fee: int
    is_exchange_summary: bool


def data_words(data: str) -> list[int]:
    raw = data[2:]
    return [int(raw[i:i + 64], 16) for i in range(0, len(raw), 64)]


def decode_fill(log: dict) -> Fill:
    """Decode an `OrderFilled` log of one of the three exchanges.

    `is_exchange_summary` marks the taker order's own event (the exchange itself is named as
    taker). It repeats the maker fills of the same match, and the archive drops it too.
    """
    address = log["address"].lower()
    topics = log["topics"]
    words = data_words(log["data"])
    if topics[0] != ORDER_FILLED or len(topics) != 4 or len(words) < 5 or words[0] > 1:
        raise ValueError(f"not an OrderFilled log: {log.get('transactionHash')}")
    maker, taker = "0x" + topics[2][-40:].lower(), "0x" + topics[3][-40:].lower()
    stamp = log.get("blockTimestamp")
    return Fill(
        block_number=int(log["blockNumber"], 16),
        log_index=int(log["logIndex"], 16),
        transaction_hash=log["transactionHash"].lower(),
        timestamp=int(stamp, 16) if stamp else None,
        contract=EXCHANGES[address],
        maker=maker,
        taker=taker,
        side=words[0],
        token_id=words[1],
        maker_amount=words[2],
        taker_amount=words[3],
        fee=words[4],
        is_exchange_summary=taker == address,
    )


def is_combo(fill: Fill) -> bool:
    """A fill of a combinatorial V3 position (a bet on several markets at once, id prefix 0x03).

    These have no market or title of their own, and the dataset has none of them.
    """
    return fill.contract == V3_CONTRACT and fill.token_id >> 248 == 3


def fill_row(fill: Fill, timestamp: int, market_id: str, condition_id: str,
             nonusdc_side: str) -> dict:
    """One row of `live.types.TRADE_SCHEMA`, rounded the way the dataset rounds.

    The dataset keeps amounts to 2 decimals and the price to 6 (the price is computed from the
    exact amounts, not the rounded ones). Live rows must mean the same, so this does it too.
    Fees are not part of price or amounts.
    """
    usdc, tokens = ((fill.maker_amount, fill.taker_amount) if fill.side == 0
                    else (fill.taker_amount, fill.maker_amount))
    price = float(np.round(usdc / tokens, PRICE_DECIMALS)) if tokens else 0.0
    return {
        "timestamp": timestamp,
        "block_number": fill.block_number,
        "log_index": fill.log_index,
        "transaction_hash": fill.transaction_hash,
        "contract": fill.contract,
        "market_id": market_id,
        "condition_id": condition_id,
        "asset_id": str(fill.token_id),
        "maker": fill.maker,
        "taker": fill.taker,
        # The taker trades against the maker, so takes the opposite side.
        "taker_direction": "SELL" if fill.side == 0 else "BUY",
        "nonusdc_side": nonusdc_side,
        "price": price,
        "yes_price": price if nonusdc_side == "token1" else 1 - price,
        "usd_amount": float(np.round(usdc / USDC_DECIMALS, AMOUNT_DECIMALS)),
        "token_amount": float(np.round(tokens / USDC_DECIMALS, AMOUNT_DECIMALS)),
    }


# --- Token ids ----------------------------------------------------------------------------


def hex32(value: int) -> str:
    return f"0x{value:064x}"


def v3_condition(token_id: int) -> tuple[str, str] | None:
    """V3 token id = condition id with the outcome (0 or 1) in the last byte."""
    outcome = token_id & 0xFF
    if outcome > 1:
        return None
    return hex32(token_id - outcome), "token1" if outcome == 0 else "token2"


# alt_bn128 field prime; Gnosis CTF maps (condition, outcome set) to a point on this curve.
_P = 21888242871839275222246405745257275088696311157297823662689037894645226208583


def _collection_id(seed: bytes) -> bytes:
    """CTHelpers.getCollectionId: from the hash of (condition, set) to a curve point."""
    x = int.from_bytes(seed, "big")
    odd = x >> 255 != 0
    while True:
        x = (x + 1) % _P
        yy = (pow(x, 3, _P) + 3) % _P
        y = pow(yy, (_P + 1) // 4, _P)
        if y * y % _P == yy:
            break
    if odd != (y % 2 == 1):
        y = _P - y
    if y % 2 == 1:
        x ^= 1 << 254
    return x.to_bytes(32, "big")


def ctf_tokens_many(conditions: list[str],
                    collaterals: list[str]) -> list[tuple[str, str, str, str]]:
    """Gnosis CTF position ids of two-outcome conditions, for each collateral.

    Returns (decimal token id, condition id, 'token1'/'token2', collateral). The first outcome
    (index set 1) is token1.
    """
    keys = [(cid, index_set) for cid in conditions for index_set in (1, 2)]
    seeds = keccak256_many([bytes.fromhex(cid[2:]) + s.to_bytes(32, "big") for cid, s in keys])
    collections = [_collection_id(seed) for seed in seeds]
    out = []
    for collateral in collaterals:
        prefix = bytes.fromhex(collateral[2:])
        positions = keccak256_many([prefix + c for c in collections])
        out.extend((str(int.from_bytes(p, "big")), cid, f"token{s}", collateral)
                   for (cid, s), p in zip(keys, positions, strict=True))
    return out


def ctf_tokens(condition_id: str, collateral: str) -> list[tuple[str, str]]:
    """[(decimal token id, 'token1'/'token2')] of a two-outcome CTF condition."""
    return [(t, side) for t, _, side, _ in ctf_tokens_many([condition_id], [collateral])]


# --- Market text --------------------------------------------------------------------------
#
# Anyone can create a market or ask an oracle a question, so these bytes are hostile input:
# their size is bounded before parsing, only strings are accepted, and control and bidirectional
# characters are removed. Anything invalid leaves the market unnamed.

MAX_PAYLOAD_BYTES = 64 * 1024  # a V3 creation event
MAX_UMA_BYTES = 16 * 1024  # UMA limits a question to 8 KB; the label patterns are not linear
MAX_CALLDATA_BYTES = 1024 * 1024  # a price-feed registration transaction
TITLE_CHARS, LABEL_CHARS = 300, 80


def clean_text(value: object, limit: int) -> str | None:
    """A printable string of at most `limit` characters, or None if there is none.

    Line breaks and tabs become spaces. Control, format (which includes the bidirectional
    overrides and zero-width characters) and surrogate code points are dropped.
    """
    if not isinstance(value, str):
        return None
    kept = (" " if c in "\t\n\r" or unicodedata.category(c) in ("Zl", "Zp") else c
            for c in value
            if c in "\t\n\r" or unicodedata.category(c) not in ("Cc", "Cf", "Cs"))
    return "".join(kept).strip()[:limit].strip() or None


def _event_bytes(data: str, limit: int) -> bytes | None:
    if len(data) > 2 + 2 * limit:
        return None
    try:
        return bytes.fromhex(data[2:])
    except ValueError:
        return None


@dataclass(frozen=True)
class MarketText:
    question: str
    answer1: str | None  # outcome label of token1, None when not stated on chain
    answer2: str | None


def parse_created_data(data: str) -> MarketText | None:
    """Title and outcome labels from the V3 `market created` event.

    The event carries the oracle question as JSON bytes. `res_data` pairs an oracle price with
    a label; price 1 pays token1 and price 0 pays token2 (checked against resolved markets).
    """
    raw = _event_bytes(data, MAX_PAYLOAD_BYTES)
    start = raw.find(b"{") if raw else -1
    if start < 32:
        return None
    length = int.from_bytes(raw[start - 32:start], "big")
    try:
        payload = json.loads(raw[start:start + length].decode())
    except (ValueError, RecursionError):  # includes bad UTF-8
        return None
    if not isinstance(payload, dict):
        return None
    question = clean_text(payload.get("title"), TITLE_CHARS)
    if not question:
        return None
    labels = {}
    pairs = payload.get("res_data")
    for pair in pairs if isinstance(pairs, list) else []:
        if isinstance(pair, list) and len(pair) == 2 and pair[0] in (0, 1, "0", "1"):
            labels[str(int(pair[0]))] = clean_text(pair[1], LABEL_CHARS)
    return MarketText(question, labels.get("1"), labels.get("0"))


# "title:" in UMA ancillary text, "question:" in neg-risk questions.
_UMA_TITLE = re.compile(r"(?:title|question):\s*(.*?),\s*description:", re.S)
_UMA_LABELS = re.compile(r"p1 corresponds to (.+?), p2 to (.+?), p3")


def parse_uma_data(data: str) -> MarketText | None:
    """Title and labels from UMA ancillary text ("q: title: ..., description: ...")."""
    raw = _event_bytes(data, MAX_UMA_BYTES)
    if raw is None:
        return None
    text = raw.decode("utf-8", errors="ignore")
    title = _UMA_TITLE.search(text)
    question = clean_text(title.group(1), TITLE_CHARS) if title else None
    if not question:
        return None
    labels = _UMA_LABELS.search(text)
    # p1 is price 0 (second outcome), p2 is price 1 (first outcome).
    return MarketText(question,
                      clean_text(labels.group(2), LABEL_CHARS) if labels else None,
                      clean_text(labels.group(1), LABEL_CHARS) if labels else None)


def condition_text(preparation: dict, receipt_logs: list[dict]) -> MarketText | None:
    """The question of a CTF condition, from the transaction that prepared it.

    Only the oracle's own event for this question id counts. A neg-risk group has its own title
    in an event whose group id equals the first question's id, so the position of the id matters.
    """
    oracle = "0x" + preparation["topics"][2][-40:]
    question_id = preparation["topics"][3]
    for log in receipt_logs:
        topics = log["topics"]
        position = {QUESTION_INITIALIZED: 1, QUESTION_PREPARED: 2}.get(topics[0] if topics else "")
        if position and log["address"].lower() == oracle and topics[position] == question_id:
            return parse_uma_data(log["data"])
    return None


@dataclass(frozen=True)
class PriceFeed:
    feed: str  # feed name as written on chain, e.g. ETH_USD_TWAP_60
    window_seconds: int
    start_ts: int


def _word(value: int) -> bytes:
    return value.to_bytes(32, "big")


def parse_price_feed_calls(calldata: str, condition_ids: list[str]) -> dict[str, PriceFeed]:
    """Feed, window and time of the price-feed markets registered by one transaction.

    Each registration carries `(module, bytes(feed name, window, time))` after its condition id.
    A block of parameters is given to the closest condition id before it. Nothing is returned
    unless every condition gets exactly one block, so a different layout yields no name
    instead of a wrong one. `condition_ids` must hold all registrations of the transaction.
    """
    raw = _event_bytes(calldata, MAX_CALLDATA_BYTES)
    if raw is None:
        return {}
    marker = _word(int(PRICE_FEED_MODULE, 16)) + _word(0x40) + _word(0x60)
    positions = []
    for cid in condition_ids:
        key = bytes.fromhex(cid[2:])
        start = raw.find(key)
        while start >= 0:
            positions.append((start, cid))
            start = raw.find(key, start + 1)
    positions.sort()
    found: dict[str, list[PriceFeed]] = {}
    at = raw.find(marker)
    while at >= 0:
        body = raw[at + len(marker):at + len(marker) + 96]
        owner = next((cid for start, cid in reversed(positions) if start < at), None)
        name = body[:32].rstrip(b"\0")
        if owner and len(body) == 96 and name and all(32 < c < 127 for c in name):
            window, start = int.from_bytes(body[32:64], "big"), int.from_bytes(body[64:], "big")
            if window <= 366 * 86_400 and start < 2**32:  # else not a time: leave unnamed
                found.setdefault(owner, []).append(PriceFeed(name.decode(), window, start))
        at = raw.find(marker, at + 1)
    if set(found) != set(condition_ids) or any(len(v) != 1 for v in found.values()):
        return {}
    return {cid: feeds[0] for cid, feeds in found.items()}
