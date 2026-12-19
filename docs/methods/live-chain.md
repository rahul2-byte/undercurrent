# Live trades from Polygon

The `polygon` source follows Polymarket's three exchanges through public nodes and yields the same
rows as the warehouse view `trades` (contract: `src/undercurrent/live/types.py`). Numbers below are
from 2026-12-19; the raw values are in `data/derived/eval/chain_eval.json`.

```
uv run undercurrent chain-check              # parity and name tests against the dataset
uv run undercurrent chain-tail --minutes 15  # follow the chain; prints rate, lag, naming, audit
uv run undercurrent chain-tail --resume      # continue after the last --resume run
```

## Code

| File (`src/undercurrent/live/`) | What it does |
|---|---|
| `decode.py` | Pure functions: log to row, token ids, market text |
| `chain.py` | RPC client, safe head, log fetching and audit, checkpoint file |
| `market_names.py` | Token to market, then titles and resolutions; SQLite cache |
| `source.py` | `PolygonSource` (follow and backfill), `chain_check`, `chain_tail` |

## Reading the chain

- **Event.** `OrderFilled` of `CTF_EXCHANGE_V3`, `CTF_EXCHANGE_V2` and `NEGRISK_CTF_EXCHANGE_V2`.
  Topics give maker and taker, data gives the maker order's side, the token id, both amounts and
  the fee. The taker trades the opposite side of the maker.
- **Rows left out, as in the dataset.** (1) The exchange's summary event of the taker order, which
  names the exchange itself as taker. (2) Fills of V3 combinatorial positions (token id prefix
  `0x03`), which have no market of their own; they are counted.
- **Rounding, as in the dataset.** Amounts to 2 decimals, price to 6 (computed from the exact
  amounts). Arithmetic is on integers until that last step.
- **Confirmation depth.** The newest block read is the older of the node's `finalized` block and
  head minus 5. Polygon finalises within 1-2 blocks, after which there is no reorganisation; the
  5 blocks cover a public address being several servers at different heights. If the tag is missing
  or stuck, head minus 128 is used.
- **No gap, no overlap.** Ranges are cut into consecutive pieces, a failed piece is asked again,
  and a batch is only yielded when complete. A log outside the range asked for is refused, and a
  node's answer counts only if that same node has reported a head at or beyond the range's end (one
  provider answered a future range with recent logs).
- **Progress belongs to the consumer.** `batches(start_block=N)` starts exactly at `N` and neither
  reads nor writes a checkpoint. The library keeps none by default; only `chain-tail --resume` uses
  `data/live/chain_checkpoint.json`.
- **Politeness.** One request at a time per node over one kept-open connection, at least 0.2 s
  apart, served in arrival order (so the name thread cannot starve the follower).
  HTTP 429 and `Retry-After` are honoured. A range a node cannot serve is halved; a failing node
  cools down and the next one is used.

| Node, in order of preference | Blocks per log query (all fills / filtered) | Observed limit |
|---|---|---|
| polygon-bor-rpc.publicnode.com | 500 / 10,000 | Refuses old history without a token |
| polygon.drpc.org | 100 / 100 | 100 blocks per query |
| 1rpc.io/matic | 50 / 50 | 50 blocks per query; `finalized` lagged 2,000 blocks |

Old blocks that publicnode refuses (November in our tests) are asked from the next node. No token,
proxy or account is used.

## Completeness: the second-node audit

A public node can answer with too few logs and no error. So every piece of a trade range is asked
of a second provider and the two sets are compared by (block, log index) and by block hash,
transaction hash, address, topics and data. One query covers all three exchanges. If they differ,
both are asked again and joined only if each log that one of them lacks carries the block hash that
the lacking node itself reports for that block. Anything else (two contents for one log, another
block hash) fails the range, which is retried starting on another node.

What is guaranteed for a delivered batch:

| Piece of the range | Guarantee |
|---|---|
| Audited | Two providers gave these logs, or their union after the hash check above |
| Unaudited (no second node could answer) | One node's word. Listed in `unaudited_ranges`, saved in `data/live/chain_audit.json`, audited later (2 per batch, at most 2,000 kept) |
| Empty | Never delivered on one node's word: the follower waits for a second node |

A delivered batch is never changed. If a late audit finds logs that were missing, the range is
listed in `PolygonSource.late_gaps`, and the consumer has to read it again (`backfill`). Counts are
in `client.stats` and in the `chain-tail` output: `ranges_audited`, `ranges_mismatched`,
`ranges_unaudited` (still open), `ranges_audited_late`, `late_missing_logs`.

Not guaranteed: a log that both providers leave out; anything after a reorganisation deeper than
the confirmation depth; and the name and resolution queries, which are not audited, so an outcome
or title can be missed.

## Markets and names

- **Token to market** is needed for every fill. Known markets come from the dataset's list and keep
  their dataset id and question. A V3 token id is the condition id with the outcome in the last
  byte. A V2 token id is a hash, so for new markets it is computed forward from conditions seen in
  splits, merges and `ConditionPreparation` events. New markets get the id `c:<condition id>`.
- **Unmapped V2 tokens** get `market_id = "t:<token id>"`, an empty `condition_id` and side
  `token1`: the token is treated as a market of its own, so its price is never flipped by a guess.
  This can happen for the first minutes after a cold start, while the index is still being built
  in the background. `MarketResolver.side_known(market_id)` is False for these (and
  `TokenInfo.side_known`): their outcome side is unknown, so they must stay out of anything that
  depends on it, such as price-move and order alerts.
- **Titles** come later, in a background thread, so ingestion does not wait for them:
  - V3 text markets: the creation event carries the question JSON and the condition id together.
    `res_data` gives the outcome labels (price 1 is token1).
  - V3 price-feed markets: there is no text. The registration transaction holds the feed name,
    window length and start time, so the name is, for example, "Price-feed market
    ETH_USD_TWAP_60, 5-minute window from 2026-12-12 05:45 UTC". Nothing about the payout rule is
    claimed. A name is given only when every registration in the transaction has exactly one
    parameter block.
  - V2 and neg-risk: the question text the condition's oracle logs in the transaction that
    prepares it (`title:` from the UMA adapter, `question:` from the neg-risk adapter), matched by
    question id at its exact topic position.
  - Anything else: "Market 0x1234abcd…". Outcome labels stay empty when the chain does not state
    them.
- **Untrusted text.** Anyone can create these strings, so event data is size-limited before parsing
  (64 KiB, 16 KiB for oracle questions), only string titles and labels are accepted, control,
  bidirectional and zero-width characters are removed, titles are cut at 300 characters and labels
  at 80. Anything invalid leaves the market unnamed.
- **Order of search.** Markets are usually listed a day or more before they trade. A market just
  seen is searched in the newest 30,000 blocks; if not there, it joins a sweep that goes 150,000
  blocks further back per pass. One query names up to 500 markets. Price-feed names need one
  transaction lookup and one receipt each, so they are queued, 15 per pass.
- **Resolutions.** V3 oracle answers in the followed blocks are stored in the cache
  (`resolved_price`). Price-feed and V2 outcomes are not read.
- **Cache.** `data/live/markets.sqlite` (tables `markets`, `tokens`). Consumers use
  `MarketResolver.name(market_id)` and `.market(market_id)`. It is rebuilt when the dataset changes.
- **Metadata for the engine.** `MarketResolver.lookup(ids)` returns
  `{id: (focus, end_ts, question)}`. `focus` is False for price-feed markets and for questions that
  match the warehouse's short-horizon rule ("up or down"), and None while unknown. `end_ts` is given
  only when the chain stated it at creation, which is the case for price-feed markets (start plus
  window). The rule is `is_short_horizon` in `warehouse/build.py`, shared with the
  engine and the batch jobs. A token whose side is unknown is never analysed.

## Parity test

44 random 100-block ranges between 2026-11-01 and 2026-12-12 (fixed seed): 18 before the V3
exchange started, 18 after, and 8 in the last 100,000 blocks, where V3 carries most fills.

| Measure | Result |
|---|---|
| Dataset rows / decoded rows | 166,288 / 166,288 |
| Duplicate (block, log index) keys, dataset / decoded | 0 / 0 |
| Missing / extra rows | 0 / 0 |
| Field differences (time, maker, taker, direction, side, amounts, price, ids) | 0 |
| Rows by contract (V2 / neg-risk V2 / V3) | 104,979 / 27,375 / 33,934 |
| Combinatorial fills left out (not in the dataset either) | 2,110 |
| V2 token ids computed from condition ids equal to the dataset's | 10,919 / 10,919 |
| Audit of the 44 ranges: audited (of these, late) / mismatched / still unaudited | 42 (8) / 0 / 2 |

On old blocks the audit is weak: publicnode refuses them without a token, which leaves two nodes,
and 1rpc often answered 429. Those ranges are delivered as unaudited and retried.

For V2 the market id and outcome side come from the dataset's own market list, so those two columns
are not an independent check there; the token id computation in the last row is what new markets
rely on. For V3 both are derived from the token id and are independent.

## Name test (markets in both the dataset and the chain)

| Source | Compared | Equal |
|---|---|---|
| V3 creation event: title | 247 | 247 |
| V3 creation event: both outcome labels | 247 | 247 |
| V2 question from the UMA adapter: title | 40 | 40 |
| V2 question from the neg-risk adapter: title | 40 | 40 |
| Price-feed: start + window = dataset end time | 40 | 40 |
| V3 resolution: oracle answer = dataset result | 243 | 243 |

## Live run

`chain-tail --minutes 15` from an empty name cache, 2026-12-19, on a home connection.

| Measure | Result |
|---|---|
| Blocks / fills | 599 / 19,724 |
| Fills per minute | 1,308 |
| Lag from block time to batch (median / p95 / max) | 13.3 s / 17.9 s / 27.6 s |
| Longest wait between batches | 37.7 s |
| Blocks behind the newest safe block after a batch | 0 |
| Requests per minute | 71 |
| RPC errors / HTTP 429 | 0 of 1,075 requests / 0 |
| Ranges audited / mismatched / unaudited | 79 / 0 / 0 |
| Unmapped fills / combinatorial fills left out | 4 / 165 |
| Markets seen / with a title (at minute 14) | 1,268 / 1,058 |

Lag is corrected for the laptop clock, which was 28.5 s off. An earlier run without the audit had
a median lag of 10.9 s (p95 13.3 s): each batch now also waits for the second node.

Share of fills so far whose market has a title, by minute:

| 1 | 2 | 4 | 6 | 8 | 10 | 11 | 12 | 14 |
|---|---|---|---|---|---|---|---|---|
| 38% | 70% | 73% | 73% | 58% | 62% | 71% | 96% | 96% |

The dip in the middle means heavily traded markets waited several minutes for a title (the run
without the audit passed 94% by minute 5). The cause was not investigated.

Titles by source at the end: 610 creation events, 380 dataset, 64 price-feed, 4 UMA, 4 not found,
205 still pending.

## Limits

- Tested against the dataset up to 2026-12-12; a contract change after that would not be seen by
  the parity test.
- Titles of markets created more than about 800,000 blocks (two weeks) before the dataset's last
  trade, yet missing from its market list, are not searched for.
- Completeness is checked by comparison, not proven: see the audit section. The audit about doubles
  the log queries.
- Public nodes give no guarantee. The home network used here had stalls on some requests; the
  client times out after 15 s and moves on.
