"""Offline tests of the chain decoders, on logs recorded from Polygon (wallets replaced).

What: event decoding, row building, token ids and market text. Why: these are the rules the
parity test proved against the dataset, so a change that breaks them must fail here first.
"""

import json

import pytest

from undercurrent.live import decode

EXCHANGE = "0xe3333700ca9d93003f00f0f71f8515005f6c00aa"
MAKER, TAKER = "0x" + "11" * 20, "0x" + "22" * 20
CONDITION = "0x01c5c7aa5419ee42bc" + "0" * 46


def fill_log(side, token, maker_amount, taker_amount, *, maker=MAKER, taker=TAKER,
             block=98_900_000, index=2, address=EXCHANGE, fee=0, stamp=1_797_055_000):
    words = [side, token, maker_amount, taker_amount, fee, 0, 0]
    log = {"address": address,
           "topics": [decode.ORDER_FILLED, "0x" + "ab" * 32,
                      "0x" + "0" * 24 + maker[2:], "0x" + "0" * 24 + taker[2:]],
           "data": "0x" + "".join(f"{w:064x}" for w in words),
           "blockNumber": hex(block), "logIndex": hex(index),
           "transactionHash": "0x" + f"{index:064x}"}
    if stamp:
        log["blockTimestamp"] = hex(stamp)
    return log


def test_keccak_and_event_topics():
    assert decode.keccak256(b"").hex().startswith("c5d2460186f7233c")
    signature = ("OrderFilled(bytes32,address,address,uint8,uint256,uint256,uint256,uint256,"
                 "bytes32,bytes32)")
    assert decode.topic(signature) == decode.ORDER_FILLED
    assert decode.CONDITION_PREPARATION.startswith("0xab3760c3")


def test_batch_keccak_equals_the_single_one():
    messages = [b"", b"abc", bytes(range(52)), bytes(range(64)), bytes(135)]
    assert decode.keccak256_many(messages) == [decode.keccak256(m) for m in messages]
    assert decode.keccak256(bytes(300)) != decode.keccak256(bytes(299))  # several blocks
    with pytest.raises(ValueError):
        decode.keccak256_many([bytes(136)])


def test_maker_buy_is_a_taker_sell():
    token = int(CONDITION, 16) + 1
    fill = decode.decode_fill(fill_log(0, token, 56_000_000, 100_000_000))
    assert not fill.is_exchange_summary
    row = decode.fill_row(fill, fill.timestamp, "7", CONDITION, "token2")
    assert row["taker_direction"] == "SELL"
    assert (row["price"], row["yes_price"]) == (0.56, pytest.approx(0.44))
    assert (row["usd_amount"], row["token_amount"]) == (56.0, 100.0)
    assert (row["maker"], row["taker"]) == (MAKER, TAKER)
    assert row["contract"] == "CTF_EXCHANGE_V3"
    assert row["asset_id"] == str(token)


def test_maker_sell_and_dataset_rounding():
    fill = decode.decode_fill(fill_log(1, 5, 4_794_118, 3_164_118))
    row = decode.fill_row(fill, 1, "m", "c", "token1")
    assert row["taker_direction"] == "BUY"
    assert row["price"] == row["yes_price"] == 0.66
    assert (row["usd_amount"], row["token_amount"]) == (3.16, 4.79)


def test_exchange_summary_and_combo_are_marked():
    summary = decode.decode_fill(fill_log(0, 4, 1, 2, taker=EXCHANGE))
    assert summary.is_exchange_summary
    combo = decode.decode_fill(fill_log(0, 0x03 << 248, 1, 2))
    assert decode.is_combo(combo) and not decode.is_combo(summary)


def test_malformed_log_is_refused():
    log = fill_log(0, 1, 1, 1)
    log["topics"] = log["topics"][:3]
    with pytest.raises(ValueError):
        decode.decode_fill(log)


def test_v3_token_splits_into_condition_and_outcome():
    assert decode.v3_condition(int(CONDITION, 16)) == (CONDITION, "token1")
    assert decode.v3_condition(int(CONDITION, 16) + 1) == (CONDITION, "token2")
    assert decode.v3_condition(int(CONDITION, 16) + 2) is None


def ctf_tokens(condition, collateral):
    return [(t, side) for t, _, side, _ in decode.ctf_tokens_many([condition], [collateral])]


def test_ctf_token_id_matches_the_dataset():
    # A V2 market of the dataset (public market identifiers).
    condition = "0xc7334a00bbf453be823706e28ab00fcc192b802db9fa52d0c6d8ecdec8050508"
    token1 = "83995628073183026212854538661247651184222172648534446854275400755998229265972"
    found = [ctf_tokens(condition, c)[0][0]
             for c in (decode.USDCE, decode.NEGRISK_WRAPPED)]
    assert token1 in found


def abi_bytes(payload: bytes, head: list[int]) -> str:
    words = [(len(head) + 1) * 32, *head[1:], len(payload)]
    words = [(len(words)) * 32, *words[1:]]
    padded = payload + b"\0" * (-len(payload) % 32)
    return "0x" + "".join(f"{w:064x}" for w in words) + padded.hex()


def test_created_market_title_and_labels():
    payload = json.dumps({"title": "A vs. B", "res_data": [[0, "B"], [1, "A"], [0.5, "50-50"]]})
    text = decode.parse_created_data(abi_bytes(payload.encode(), [0, 600, 7200]))
    assert text == decode.MarketText("A vs. B", "A", "B")
    assert decode.parse_created_data("0x" + "00" * 64) is None


def test_uma_text():
    text = ("q: title: Will X happen, really?, description: Long text. res_data: p1: 0, p2: 1, "
            "p3: 0.5. Where p1 corresponds to No, p2 to Yes, p3 to unknown/50-50.")
    parsed = decode.parse_uma_data("0x" + text.encode().hex())
    assert parsed == decode.MarketText("Will X happen, really?", "Yes", "No")
    assert decode.parse_uma_data("0x" + b"no title".hex()) is None


def created(payload: object):
    raw = payload if isinstance(payload, bytes) else json.dumps(payload).encode()
    return decode.parse_created_data(abi_bytes(raw, [0, 600, 7200]))


def test_hostile_titles_are_cleaned_and_capped():
    text = created({"title": "Real\u202e\u2066 title\x00\x1b[31m?\nsecond\ud800 line" + "x" * 999,
                    "res_data": [[1, "Y\u200bes" + "y" * 200], [0, 7], [2, "Other"]]})
    assert text.question.startswith("Real title[31m? second line")
    assert len(text.question) == decode.TITLE_CHARS
    assert text.answer1 == ("Yes" + "y" * 200)[:decode.LABEL_CHARS] and text.answer2 is None


@pytest.mark.parametrize("payload", [
    {"title": 5}, {"title": ["a"]}, {"title": {"a": 1}}, {"title": None}, {},
    {"title": "\u202e\x00 "}, b"{not json", b'{"title": "\xff"}',
    b'{"title": ' + b"[" * 30_000 + b"}",
    {"title": "big", "description": "d" * decode.MAX_PAYLOAD_BYTES},
], ids=range(10))
def test_invalid_payloads_leave_the_market_unnamed(payload):
    assert created(payload) is None


def test_odd_label_structures_give_no_labels():
    for res_data in (5, "ab", {"1": "a"}, [[[1], "a"], [None, "b"], [1]]):
        text = created({"title": "T?", "res_data": res_data})
        assert (text.question, text.answer1, text.answer2) == ("T?", None, None)


def test_hostile_uma_text():
    def parse(text):
        return decode.parse_uma_data("0x" + text.encode().hex())

    text = parse("q: title: A\u202eB\x07?, description: d. p1 corresponds to N\u200fo, "
                 "p2 to " + "z" * 500 + ", p3 x")
    assert (text.question, text.answer2) == ("AB?", "No") and len(text.answer1) == 80
    assert parse("q: title: \x00, description: d") is None
    assert parse("title: " * 100_000) is None  # refused by size, before any pattern runs
    assert decode.parse_uma_data("0xzz") is None


def test_price_feed_times_that_are_not_times_are_refused():
    cid = "0x01" + "a" * 30 + "0" * 32
    data = price_feed_calldata([(cid, "ETH_USD", 3600, 2**200)])
    assert decode.parse_price_feed_calls(data, [cid]) == {}


def price_feed_calldata(markets: list[tuple[str, str, int, int]]) -> str:
    """The parts of a registration transaction that the parser reads."""
    out = "0x765e827f"
    for cid, feed, window, start in markets:
        out += cid[2:] + "0" * 64
        out += f"{int(decode.PRICE_FEED_MODULE, 16):064x}{0x40:064x}{0x60:064x}"
        out += feed.encode().ljust(32, b"\0").hex() + f"{window:064x}{start:064x}"
    return out


def test_price_feed_parameters_go_to_their_own_condition():
    one, two = "0x01" + "a" * 30 + "0" * 32, "0x01" + "b" * 30 + "0" * 32
    data = price_feed_calldata([(one, "ETH_USD_TWAP_60", 3600, 100),
                                (two, "BTC_USD_TWAP_60", 300, 200)])
    feeds = decode.parse_price_feed_calls(data, [one, two])
    assert feeds[one] == decode.PriceFeed("ETH_USD_TWAP_60", 3600, 100)
    assert feeds[two].window_seconds == 300


def test_price_feed_refuses_an_unclear_layout():
    one, two = "0x01" + "a" * 62, "0x01" + "b" * 62
    data = price_feed_calldata([(one, "ETH_USD_TWAP_60", 3600, 100)])
    assert decode.parse_price_feed_calls(data, [one, two]) == {}


def test_condition_question_is_taken_from_the_oracles_own_event():
    assert decode.QUESTION_PREPARED.startswith("0xaac410f8")
    assert decode.QUESTION_INITIALIZED.startswith("0xeee0897a")
    oracle, first_id, other_id = "0x" + "aa" * 20, "0x" + "1" * 64, "0x" + "2" * 64
    preparation = {"topics": ["0x0", "0xc", "0x" + "0" * 24 + oracle[2:], first_id]}

    def event(topics, text, address=oracle):
        return {"address": address, "topics": topics, "data": "0x" + text.encode().hex()}

    logs = [  # the group's title carries the same id as its first question
        event(["0xf059ab16", first_id], "title: Whole event, description: d"),
        event([decode.QUESTION_PREPARED, first_id, other_id], "question: Second?, description: d"),
        event([decode.QUESTION_PREPARED, other_id, first_id], "question: Wrong?, description: d",
              address="0x" + "bb" * 20),
        event([decode.QUESTION_PREPARED, first_id, first_id], "question: First?, description: d")]
    assert decode.condition_text(preparation, logs).question == "First?"
    assert decode.condition_text(preparation, logs[:3]) is None
    uma = event([decode.QUESTION_INITIALIZED, first_id], "q: title: From UMA?, description: d")
    assert decode.condition_text(preparation, [uma]).question == "From UMA?"
