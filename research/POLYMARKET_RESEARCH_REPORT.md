# Polymarket Data Intelligence & Quantitative Research Feasibility

**Research report, Phase 0 (research only, nothing implemented)**
Date: 2026-12-17 (IST). Status: complete for this phase. Stop point: awaiting explicit authorization before any engineering work.

---

## How to read this report

Every important claim carries an evidence tag:

| Tag | Meaning |
|---|---|
| **[OBS]** | Observed directly in this study (live on-chain query, file listing, archived spec read verbatim). |
| **[DOC]** | Official Polymarket documentation or official source code (read from GitHub or from Wayback Machine captures of docs.polymarket.com; capture date given). |
| **[3P]** | Third-party source (vendor docs, press, blog, dataset card). |
| **[INF]** | Our inference or estimate; formula and assumptions are given. |
| **[UNVERIFIED]** | Claim found but not confirmed against a primary source. |

Confidence levels: **High** (primary source or direct observation, cross-checked), **Medium** (single primary source or consistent secondary sources), **Low** (inference, conflicting or secondary-only sources).

Supporting files (all under `research/`):

- `raw/01_polymarket_api.md`: official API inventory (endpoint-by-endpoint, with source IDs S1–S27, G1–G7)
- `raw/02_onchain_thirdparty.md`: on-chain contracts, indexers, datasets, RPC providers
- `raw/03_literature.md`: literature review, 27 sources
- `raw/04_crossplatform_fees.md`: Kalshi, Manifold and other venues, fees, geography
- Verification artefacts, kept out of the repo because they are copies of other sites' pages (archived OpenAPI spec, fee/rate-limit/geoblock pages, on-chain fill samples, HF manifest)
- `calc/capacity.py`: reproducible arithmetic for all capacity and storage numbers in Report 3

---

## 0. Executive summary

### 0.1 A constraint that shapes everything: access from India

From this machine, **every Polymarket hostname** (polymarket.com, docs., gamma-api., clob., data-api., ws-subscriptions-clob.) resolves to a single ISP sinkhole address (49.44.79.236) and times out **[OBS]**. A remote fetcher also failed. Press reports describe an Indian government (MeitY) advisory dated 2026-04-25 and an ISP blocking order dated 2026-05-21 that treats prediction markets as betting **[3P: ThePrint, Bloomberg 2026-05-18, TechRadar]**. India is *not* on Polymarket's own geoblock list **[DOC: api-reference/geoblock, Wayback Dec 2026]**, so the block is imposed from the Indian side. Polymarket's Terms reportedly forbid VPN circumvention **[3P]**.

This study did **not** bypass the block. Official API facts come from Polymarket's GitHub repositories and from archived captures of its documentation, and live measurements come from the public Polygon blockchain. **Any future collector that calls Polymarket's servers needs a lawful access arrangement first. That is a legal and business decision for you, not an engineering one.** The good news: most historical *research* questions can be answered from public on-chain data and an open dataset without touching Polymarket's servers at all (Section 0.3).

### 0.2 Headline findings

| # | Finding | Confidence |
|---|---|---|
| 1 | **Polymarket migrated to "V2" on 2026-04-28.** It brought new exchange contracts, new pUSD collateral (replacing USDC.e) and a new order format. A newer exchange contract, `0xe3333700…` ("Exchange", EIP-712 domain "3", with its own PositionManager position system), now carries **~89% of all fills** **[OBS]**. The V1 exchanges emit nothing **[OBS]**. Most tutorials, repos and subgraphs written before mid-2026 are stale. | High |
| 2 | **The old Goldsky subgraphs are deprecated and return "stale and incorrect" data** (the endpoint says so itself) **[OBS]**. Dune's old `market_trades` table is deprecated (use `market_trades_v2`) **[DOC: Dune]**. | High |
| 3 | **Official read APIs need no key.** Gamma, the public CLOB reads and Data API v2 are all unauthenticated. Rate limits are per IP and generous: e.g. `/v2/trades` 300 req/10 s, `/v2/prices-history` 200 req/10 s, Gamma `/markets` 300 req/10 s, CLOB `/books` 500 req/10 s **[DOC: rate-limits page, captures 2026-11-22 and 2026-12-07]**. | High |
| 4 | **The complete trade history exists for free outside Polymarket.** The Hugging Face dataset `SII-WANGZJ/Polymarket_data` (MIT) holds every on-chain fill from 2022-11-21 to 2026-12-12: 1.42 B trades and 2.28 B raw OrderFilled events, 311 GB of Parquet, 6.43 M markets, with incremental releases **[OBS: HF API and manifest]**. | High |
| 5 | **Current activity:** ~3.1 M OrderFilled events/day, ~2.2 M fills/day and ~1.16 M matched taker orders/day. Measured live from Polygon on 2026-12-15/16 **[OBS]**, and consistent with the dataset's December rate (3.33 M OrderFilled/day) **[OBS]**. Volume peaked in March 2026 (205 M trades/month) and is now ~67 M/month **[OBS: manifest]**. | High |
| 6 | **Historical order books do not exist** in any official API **[DOC]**. They must be collected live, or bought (Tardis.dev has Polymarket books from 2026-05-25 **[DOC: Tardis]**; Telonex has a paid offering **[3P]**). | High |
| 7 | **Price history:** 3-hour and 12-hour series are permanent back to 2022-11-18. 1-minute data is kept for at least 7 days only, 5-minute for at least 60 days, and 30-minute for at least 90 days **[DOC: Data API v2 OpenAPI, verbatim]**. Fine-grained history must be collected continuously, or derived from trades. | High |
| 8 | **Trader-level analytics are unusually rich.** Every fill on-chain carries maker, taker, side, amounts and **fee** **[DOC: contract source]**. Data API v2 also exposes per-wallet PnL series with realized, unrealized, fees, rebates and rewards, plus closed positions and leaderboards **[DOC]**. Wallets are pseudonymous, and one account can own several wallets. | High (data) / Medium (skill inference) |
| 9 | **Pure binary YES/NO arbitrage is structurally suppressed.** The matching engine crosses complementary orders by minting and merging (match types COMPLEMENTARY, MINT and MERGE **[DOC: ctf-exchange-v2]**), so YES ask + NO ask < 1 cannot persist inside one market. **Multi-outcome (neg-risk) "rebalancing" arbitrage is where documented profits were made:** a realized estimate of **$40 M** extracted, per Saguillo et al. 2025 **[OBS: arXiv abstract]**. | Medium-High |
| 10 | **Taker fees now apply to most categories:** `fee = C × feeRate × p × (1−p)`, with feeRate 0.01–0.05 by category, geopolitics 0, and makers never charged **[DOC: trading/fees, capture 2026-12-15]**. Any arbitrage or stat-arb result must be net of these fees. | High |

### 0.3 Bottom line on feasibility

- **A substantial zero-subscription-cost research platform is technically feasible.** Confidence: High.
  - Historical trades, wallets, fees, market metadata and resolutions are available free and in full, from the HF dataset plus Polygon logs.
  - Coarse price history is available free from the official API.
- **Three things are not free or not available:**
  - historical order books;
  - fine-grained (≤5-min) price history older than 7–60 days;
  - any live Polymarket-server data from this network without a lawful access arrangement.
- **Most promising research directions,** ranked in Report 9:
  1. trader intelligence and skill persistence;
  2. calibration and favourite-longshot analysis;
  3. multi-outcome (neg-risk) arbitrage measurement;
  4. logical "ladder" constraint violations.
- **Least promising:** pure binary arbitrage, and cross-platform arbitrage from India.
- **No strategy here has evidence of being profitable for us.** The only quantified profit evidence (the $40 M) is historical, aggregate across all arbitrageurs, and predates the 2026 fee schedule and the V2 migration.

---
## Report 1: Data availability (inventory)

### 1.1 Data surfaces

| Surface | What it holds | Access | Status (Dec 2026) |
|---|---|---|---|
| **Gamma API** `gamma-api.polymarket.com` | Markets, events, tags, series, comments, profiles, search | Public, no key | Live **[DOC]** |
| **CLOB REST** `clob.polymarket.com` | Current books, prices, midpoints, spreads, tick size, fee rate, price history (legacy), CLOB market metadata; own orders and trades (authenticated) | Public reads; L2 key for account data | Live, V2 since 2026-04-28 **[DOC]** |
| **Data API v2** `data-api.polymarket.com/v2` | Trades, activity, positions (open/closed/redeemable), holders, value, user PnL series, user stats, leaderboards, biggest winners, open interest, price history, resolutions, token lookup, ingestion status | Public, no key | Live; v1 retired 2026-11-02 **[DOC]** |
| **CLOB WebSocket** `wss://ws-subscriptions-clob.polymarket.com/ws/market` | Book snapshots, price-level changes, last trade, tick size changes, best bid/ask, new market, market resolved | Public | Live **[DOC]** |
| **PolyBolt** `wss://ws-live-v2.polymarket.com/ws` | Reference prices (crypto and equity via Chainlink/Pyth), Polymarket prices | Partly public | Live, replaced RTDS prices **[DOC]** |
| **Legacy RTDS** `wss://ws-live-data.polymarket.com` | `activity` (trades) and `comments` topics | Public (per client repo) | Live, no retirement date found **[DOC]** |
| **Polygon blockchain** (Exchange V1/V2/"V3", Conditional Tokens, PositionManager, NegRisk adapter, UMA adapter) | Every fill (maker, taker, side, amounts, fee), splits, merges, conversions, redemptions, resolutions (payout vectors), ERC-1155 balances | Public via any Polygon RPC/indexer | Live **[OBS]** |
| **HF dataset** `SII-WANGZJ/Polymarket_data` | All fills 2022-11-21 → 2026-12-12, market metadata snapshot, wallet view | Free download, MIT | Release 2026-12-14 **[OBS]** |
| **Dune** `polymarket_polygon.market_trades_v2` | Decoded fills, V1+V2+V3 | Free plan is view-only (no query execution, API or exports) | Live **[DOC: Dune]** |
| **Goldsky Feeds API** | Fills, positions, balances | Key; $0.00001/row; one-time $100 free credit | Live (HTTP 402 without key **[OBS by agent]**) |
| **Goldsky subgraphs** (orderbook, pnl, activity…) | (former) | — | **Deprecated, stale and incorrect** **[OBS]** |
| **Tardis.dev / Telonex** | Historical books, trades, quotes | Paid | Tardis from 2026-05-25 **[DOC]**; Telonex [3P] |

### 1.2 A1: Market and event data

| Item | Available? | Where | Notes |
|---|---|---|---|
| Active / closed / resolved / archived markets | Yes | Gamma `/markets` and `/markets/keyset` (`closed` filter); HF `markets.parquet` | Keyset pagination (`after_cursor`), `limit` ≤ 1000 for markets, ≤ 500 for events **[DOC, capture 2026-05-10]** |
| Historical events | Yes | Gamma `/events`, `/events/keyset` | Event embeds its markets **[DOC]** |
| Categories, tags | Yes | `category`, `tags`, `categories` fields; `/tags` | Categories have been reassigned over time; store snapshots **[INF]** |
| Question, description, rules | Yes | `question`, `description`, `resolutionSource`; `/markets/{id}/description`; clarifications endpoint exists | Rules text can be clarified after launch **[DOC]** |
| Outcome definitions | Yes | `outcomes`, `groupItemTitle` (neg-risk ladders) | |
| Outcome token IDs | Yes | `clobTokenIds`; Data v2 `/v2/tokens` (≤ 50 per call, gives `opposite_token_id`, `final_price`, `module`) | V2 PositionManager markets use `positionId` instead of CTF `tokenId` **[DOC: onchain-position-data]** |
| Condition IDs / event IDs | Yes | `conditionId`, `events[].id` | Condition ID = keccak256(oracle, questionId, outcomeSlotCount) **[DOC]** |
| Creation / start / end dates | Yes | `createdAt`, `startDate`, `endDate`, `umaEndDate` | |
| Resolution timestamp and outcome | Yes | Data v2 `/v2/resolutions` (status, payouts, UMA proposal/dispute data, `resolved_at`); on-chain `ConditionResolution` payout numerators | Fractional (e.g. 50/50) payouts exist **[DOC]** |
| Liquidity and volume | Yes (current) | `volume`, `volume24hr/1wk/1mo/1yr`, `liquidity`; `/v2/oi`, `/v2/live-volume` | Historical liquidity is not stored by Polymarket; derive volume from trades **[INF]** |

**Share of the market universe that is discoverable: effectively 100%** of markets with an order book. Confidence: Medium-High.
- The HF snapshot lists **6,428,845 markets** **[OBS]**.
- Gamma keyset pagination has no offset ceiling **[DOC]**.
- The on-chain record is complete by construction.

Caveats:
- Markets whose metadata Polymarket later deleted or hid. Unknown size; mitigated by cross-checking condition IDs seen on-chain against Gamma.
- Pre-CLOB AMM (FPMM) markets from 2020–2022. These are on-chain but not in the CLOB datasets.

### 1.3 A2: Historical price data

Two official endpoints:

1. **Data API v2 `GET /v2/prices-history`.** This is the authoritative one. **[DOC: OpenAPI 0.1.0, verbatim]**
   - **Parameters:**
     - `token_id` (required);
     - exactly one window form: `interval` (`max|all|1m|1w|1d|6h|1h`), `start`/`end`, or `as_of`;
     - `bucket_seconds` (60–86,400);
     - `limit` ≤ 10,000;
     - `cursor`.
   - **Window cap:** an explicit `start`/`end` window is capped at **15 days**. `interval=max` returns the market's whole life.
   - **Retention:**
     - 3-hour and 12-hour series are **permanent, back to 2022-11-18**;
     - 1-minute ≥ 7 days;
     - 5-minute ≥ 60 days;
     - 30-minute ≥ 90 days.

     These are floors: data "expires in multi-day chunks".
   - **Gaps:** sending `bucket_seconds` for an expired grain returns an **empty page** rather than a substitute.
   - **Series end:** the series ends with a terminal point (the latest real tick, off-grid). For resolved tokens there is a **settlement point** (0, 1 or fractional).
   - **Spacing:** sparse data means points are not uniformly spaced.
   - **Rate limit:** 200 req/10 s **[DOC, 2026-12-07]**.
2. **CLOB `GET /prices-history`** (legacy). Parameters `market` (token), `startTs`, `endTs`, `interval`, `fidelity` (minutes). Rate limit 1,000 req/10 s **[DOC]**. Depth and semantics are not documented.

Answers to the A2 questions:
- **Maximum lookback:** 2022-11-18 (coarse grains). Fine grains only within their retention window **[DOC]**.
- **Records per request:** ≤ 10,000 points; a cursor continues **[DOC]**.
- **Resolved vs active markets:** both are served. Resolved markets end with the settlement point **[DOC]**.
- **YES and NO:** each token has its own series. NO ≈ 1 − YES because the books are unified, but use both when the spread matters **[INF]**.
- **Missing intervals:** yes, by design (sparse data) **[DOC]**.
- **Trade-derived or midpoint?** **Not documented** **[DOC gap]**. Resolve this empirically by comparing series to trade prices from the HF dataset (Report 10, step R1.2).
- **Better alternative for fine history:** build price series directly from trades (HF dataset plus on-chain). These are exact executed prices at block-time resolution back to Nov 2022, but exist only when trades happen **[INF]**.

### 1.4 A3: Trade data

| Field | Data API v2 `/v2/trades` | On-chain `OrderFilled` (V2 ABI) |
|---|---|---|
| Timestamp | `timestamp` (block time) | block timestamp |
| Wallet | `proxy_wallet` (+ name, pseudonym, bio, profile image) | `maker`, `taker` |
| Outcome token | `token_id`, `outcome`, `outcome_index`, `condition_id` | `tokenId` (CTF) / `positionId` (PositionManager) |
| Buy/sell | `side` | `side` (enum) |
| Price, size, value | `price`, `size` | `makerAmountFilled`, `takerAmountFilled` (6 decimals) |
| Tx hash | `transaction_hash` | tx hash + log index |
| **Fee** | **absent** | **`fee`** field; plus a `FeeCharged` event |
| Builder / metadata | — | `builder`, `metadata` (bytes32) |

Sources: v2 Trade schema **[DOC: OpenAPI]**; event signature `OrderFilled(bytes32,address,address,uint8,uint256,uint256,uint256,uint256,bytes32,bytes32)` from `ctf-exchange-v2/src/exchange/interfaces/ITrading.sol` and `polymarket-v2-external/src/exchange/Exchange.sol` **[DOC]**. The topic hash `0xd543adfd…` was matched to live logs **[OBS]**.

**Pagination and depth of `/v2/trades`** **[DOC, verbatim]**:
- Cursor-only keyset; `limit` ≤ 1000 (first page).
- `taker_only=true` by default ("each fill served once, on its taker side").
- **Depth depends on the query shape:**
  - **`user` shape:** `start` omitted floors to 3 years back; **`start=1` gives full history**.
  - **`condition`/`event_id` shapes:** a **fixed three-year window**, so trades before ~Dec 2023 are not retrievable per market.
  - **Bare global feed:** only the **rolling current-plus-previous month**.

**Can we reconstruct individual traders' history? Yes, completely.** Confidence: High.
- **Via API:** `/v2/trades?user=…&start=1` and `/v2/activity?user=…&start=1`. Activity includes redemptions, merges and splits.
- **Via chain:** all `OrderFilled` events where the wallet is maker or taker, plus CTF/PositionManager transfer, split, merge and redeem events.
- **Via dataset:** the HF `users.parquet` view keyed by wallet.
- **Watch-out: one Polymarket account can own several wallets.** The API aggregates them ("`proxy_wallet` names the wallet it belongs to") but the chain does not **[DOC]**.

### 1.5 A4: Order-book data

| Item | Polymarket provides | Needs our own collection |
|---|---|---|
| Current book, best bid/ask, depth, spread | Yes: `/book`, `POST /books` (batch, ≤ 500 tokens per SDK), `/price(s)`, `/midpoint(s)`, `/spread(s)` **[DOC]** | — |
| Tick size, min order size, fee rate | Yes: `/tick-size`, `/fee-rate`, market fields | — |
| **Historical order books** | **No** (no endpoint in any source) **[DOC]** | **Yes**, or buy (Tardis from 2026-05-25) |
| Order-book updates (stream) | Yes: market WS `book`, `price_change`, `best_bid_ask`, `tick_size_change`. Client must send `PING` every 10 s **[DOC, capture 2026-03-31]** | Recording it is on us |
| Market impact | Computable from a book snapshot (walk the book) | Historical impact: reconstruct from own snapshots, or estimate from trades (Tsang & Yang corrected price-impact method) |
| WS subscription cap | **Not documented** for the CLOB market channel. PolyBolt allows 64 subscriptions per connection and 20 (un)subscribe frames/s **[DOC]** | Must be measured |
| Snapshot frequency | Server pushes full `book` on subscribe and after trades **[DOC]** | Our choice (Report 3) |

### 1.6 A5: Trader data

| Item | Directly available (Data API v2, no key) | Requires reconstruction |
|---|---|---|
| Wallet identifiers | `proxy_wallet`; names, pseudonyms, X handle on leaderboard | Clustering of linked wallets (on-chain funding graph) |
| Activity / transaction history | `/v2/activity` (trades, redemptions, merges…; `start=1` full history) | From chain for independent verification |
| Current positions | `/v2/positions` (OPEN, REDEEMABLE, MERGEABLE) with `avg_price`, `realized_pnl`, `unrealized_pnl`, `entry_fees_usdc`… | ERC-1155 balance ledger from chain |
| Closed positions | `/v2/positions?status=CLOSED` | From chain |
| Realized / unrealized PnL | Per position, and `/v2/user-pnl` series: `realized_pnl`, `unrealized_pnl`, `fees_paid`, `maker_rebate`, `taker_rebate`, `reward_income`, `deposits`, `withdrawals`… **[DOC]** | Our own accounting (methodology of Polymarket's numbers is not published) |
| Historical portfolio | `/v2/positions/snapshot?date=` (depth not documented) | Replay from chain |
| Leaderboards | `/v2/leaderboard` (PNL or VOLUME; day/week/month/all; by category); `/v2/biggest-winners` | Full-population rankings (leaderboards are top-N only; survivorship) |
| Wallet-level performance | `/v2/user-stats` (all-time PnL, biggest win, join date, trade count) | Risk-adjusted metrics (Report 4) |

---

## Report 2: API capabilities and limits

### 2.1 Rate limits (documented, per IP, Cloudflare throttling)

Source: `docs.polymarket.com/api-reference/rate-limits`, identical in Wayback captures **2026-11-22 and 2026-12-07** **[DOC, read verbatim]**. Exceeding a limit **queues/delays** requests rather than rejecting them. Data API v2 returns `429` + `Retry-After` under heavy load **[DOC]**.

| API | Endpoint | Limit |
|---|---|---|
| All | General | 15,000 req / 10 s |
| Gamma | General / `/events` / `/markets` / listing (`/markets`+`/events`) | 4,000 / 500 / 300 / 900 per 10 s |
| Gamma | `/comments` / `/tags` / `/public-search` | 200 / 200 / 350 per 10 s |
| Data v2 | General (all `/v2`) | **800 / 10 s** |
| Data v2 | `/v2/trades` | **300 / 10 s** |
| Data v2 | `/v2/positions`, `/v2/activity` (and combos) | 200 / 10 s each |
| Data v2 | `/v2/prices-history` | 200 / 10 s |
| Data v2 | `/v2/status` | 100 / 10 s |
| CLOB | General | 9,000 / 10 s |
| CLOB | `/book`, `/price`, `/midpoint` | 1,500 / 10 s each |
| CLOB | `/books`, `/prices`, `/midpoints` | 500 / 10 s each |
| CLOB | `/prices-history` | 1,000 / 10 s |
| CLOB | tick size | 200 / 10 s |
| CLOB (auth) | `/data/trades`, `/data/orders` | 500 / 10 s |
| Other | User PNL API | 200 / 10 s |

Trading limits (burst and sustained, plus per-signer token buckets by volume tier) are documented, but they are irrelevant to read-only research.

**Not documented:**
- the CLOB market-WebSocket subscription cap;
- per-day quotas (none found);
- whether the limits are per IP only or also per ASN.

**Note:** an earlier docs capture (2026-05-10) showed different Data API numbers (v1 only). Limits change, so re-read the live page before building.

### 2.2 Endpoint capability table

| Endpoint | Data type | Auth | API key | Rate limit | Pagination | Max records/request | Historical depth | Restrictions | Collection strategy |
|---|---|---|---|---|---|---|---|---|---|
| Gamma `GET /markets/keyset` | Market metadata | No | No | 300/10 s | Keyset `after_cursor`; `offset` → 422 | 1000 | All markets (filter `closed`) | — | Full walk daily; incremental via `start_date_min` and `updatedAt` |
| Gamma `GET /events/keyset` | Events + markets | No | No | 500/10 s | Keyset | 500 | All | — | Same |
| Data v2 `GET /v2/trades` | Fills | No | No | 300/10 s | Cursor (seek on block_timestamp, sequence) | 1000 | user: full (`start=1`); condition: fixed 3 yrs; global: current + previous month | `condition` ≤ 20 ids | Global feed for incremental; per-user for wallets of interest |
| Data v2 `GET /v2/activity` | Trades, redemptions, merges, splits | No | No | 200/10 s | Cursor | 1000 | 3 yrs default; `start=1` full | `user` required | Per wallet |
| Data v2 `GET /v2/positions` | Positions + PnL | No | No | 200/10 s | Cursor bound to status/sort | 1000 | Current; CLOSED set | `user` or one `condition` | Per wallet or per market |
| Data v2 `GET /v2/user-pnl` | PnL time series | No | No | 800/10 s v2 general; the page also lists a separate "User PNL API" at 200/10 s, so assume 200 | None | Series (interval and fidelity) | `max`/`all` | `user` | Per wallet of interest |
| Data v2 `GET /v2/leaderboard` | Rankings | No | No | 800/10 s | Cursor | 1000 | Windows: day/week/month/all | Top-N only | Daily snapshot (it is not historical) |
| Data v2 `GET /v2/holders` | Holders per token | No | No | 800/10 s | Cursor | 1000 (100 with `include_pnl`) | Current | One condition with PnL | Snapshot on demand |
| Data v2 `GET /v2/prices-history` | Price series | No | No | 200/10 s | Cursor | 10,000 points | 3h/12h → 2022-11-18; 1m ≥ 7 d; 5m ≥ 60 d; 30m ≥ 90 d | Explicit window ≤ 15 d | One-off coarse backfill; continuous fine capture |
| Data v2 `GET /v2/resolutions` | Resolution state, payouts, UMA data | No | No | 800/10 s | None | Per condition/question/event | All | Cached 5 s live, ≤ 10 min resolved | On resolution |
| Data v2 `GET /v2/status` | Ingestion lag | No | No | 100/10 s | — | — | — | — | Check before each batch |
| CLOB `POST /books` | Current books | No | No | 500/10 s | — | ≤ 500 tokens (SDK) | **Snapshot only** | — | Periodic snapshots |
| CLOB `/data/trades` | Own trades | **Yes (L2)** | Yes | 500/10 s | Cursor | — | Own account | Not public | Not useful for research |
| WS market channel | Book deltas, trades, resolutions | No | No | — | Stream | — | Live only | Cap undocumented; PING every 10 s | Persistent recorder + REST resync |
| Polygon RPC (drpc free) | Raw logs | No | No | Fair use (not published) | Block ranges | **100 blocks per `eth_getLogs`** **[OBS]** | Full chain | polygon-rpc.com now requires a key (403) **[OBS]** | 576 calls/day covers all exchange logs |
| Envio HyperSync | Raw logs, bulk | Free token | Yes (free) | Published page partly parsed: 100 or 1,000 req/min **[UNVERIFIED]** | Block ranges, thousands of blocks per request | Large | Full chain | Token mandatory since 2025-11-03 | Bulk backfill route (used by `warproxxx/poly_data`) |
| HF dataset | All fills, markets, wallets | No | No | HF CDN | Files | 311 GB | 2022-11-21 → 2026-12-12 + increments | MIT | **Primary backfill source** |

---
## Report 3: Data collection feasibility (zero subscription cost)

All numbers come from `calc/capacity.py`. Request limits and record counts are kept separate throughout.

### 3.1 Inputs

| Input | Value | Type |
|---|---|---|
| Markets in universe | 6,428,845 | [OBS] HF snapshot 2026-12-14 |
| Historical fills (trades table, one per maker fill) | 1,422,998,687 | [OBS] HF manifest |
| Historical OrderFilled events (incl. taker summary events) | 2,279,584,147 | [OBS] HF manifest |
| Current fills/day | ~2.23 M (Nov 2026: 67.0 M / 30) | [OBS] HF manifest |
| Current OrderFilled/day | ~3.06 M (range 2.09–4.29 M across 12 windows over 24 h) | [OBS] Polygon via drpc, 2026-12-15/16 |
| Current matched taker orders/day | ~1.16 M | [OBS] same sample (OrdersMatched events) |
| All exchange logs/day; bytes per log (raw JSON-RPC) | 6.55 M; 922 B | [OBS] |
| Polygon blocks/day | 57,598 (1.50 s blocks) | [OBS] |
| Parquet bytes/row: trades, orderfilled, markets | 36.0, 62.8, 130.7 B | [OBS] HF file sizes ÷ rows |
| Full-universe order-book WS event rate | ~577 M events/day (30 B events / 52 days) | [DOC] Dubach, arXiv 2604.24366, early-2026 window (when volume was ~2–3× today's) |
| Rate limits | Section 2.1 | [DOC] |
| Share of documented limit used: conservative / moderate / aggressive | 10% / 30% / 70% | [A] assumption; never plan at 100% because of Cloudflare queueing |
| Order-book snapshot size: JSON / Parquet | 2.3 KB / 300 B (~25 levels per side) | [A] assumption, to be measured |
| WS message size | 250 B | [A] assumption |

### 3.2 Capacity by collection mode

**1. One-time historical backfill**

| Job | Requests | Conservative | Moderate | Aggressive | Records | Notes |
|---|---|---|---|---|---|---|
| Market metadata (Gamma keyset, 1000/page) | 6,429 | 36 min | 12 min | 5 min | 6.43 M | Trivial |
| Price history, 3h grain, one token per market | 6.43 M | 37.2 d | 12.4 d | 5.3 d | Unknown; most markets are short-lived (5-min crypto) | Only coarse grains are available for the past |
| Trades by condition via API | ≥ 7.85 M | 30.3 d | 10.1 d | 4.3 d | ~1.4 B | **Misses trades older than 3 years** (fixed window) |
| **Trades via HF dataset** | ~6 files | Hours (bandwidth-bound) | — | — | 1.42 B trades + 2.28 B raw events | **Recommended.** 51 GB (trades) + 0.84 GB (markets); 311 GB for everything |
| Trades via public RPC (drpc, 100-block cap) | ~640 k calls (≈ 64 M blocks since Nov 2022 ÷ 100) | — | — | — | 2.28 B events | Feasible in principle; free fair-use limits are unpublished, and raw JSON at today's 6 GB/day rate is far too large. Prefer HyperSync or HF. |

**Conclusion:** backfill should come from the HF dataset (complete, free, no Polymarket servers involved), with targeted API calls only for fields the dataset lacks. The official API alone would take ~1–5 weeks and still miss pre-Dec-2023 per-market trades. Confidence: High.

**2. Daily incremental collection**

| Route | Requests/day | Records/day | Raw volume/day | Stored (Parquet)/day |
|---|---|---|---|---|
| Data v2 global trade feed | ~2,234 pages | ~2.2 M fills | ~1.5 GB JSON (700 B/row with profile fields) | 0.08 GB |
| On-chain logs (all exchanges, drpc free) | **576** `eth_getLogs` calls | ~3.1 M OrderFilled (+ matches, fees) | **6.0 GB** JSON-RPC **[OBS]** | 0.19 GB |
| New market metadata | Dozens | ~22 k new markets/day [INF: (6.43 M − 1.30 M V1-era markets) ÷ ~230 days] | small | small |

Per month and per year at current rates:
- fills: ~67 M/month, ~0.8 B/year;
- trades Parquet: ~29 GB/year;
- raw OrderFilled Parquet: ~70 GB/year.

**3–4. Order-book snapshots via `POST /books`** (≤ 500 tokens per request; limit 50 req/s)

| Frequency | Scenario | Tokens | Requests/day (% of limit) | Snapshots/day | Raw JSON/day | Parquet/day | Parquet/year |
|---|---|---|---|---|---|---|---|
| 5-min | Conservative | 2,000 (top ~1,000 markets) | 1,152 (0.0%) | 0.58 M | 1.3 GB | 0.17 GB | 0.06 TB |
| 5-min | Moderate | 20,000 | 11,520 (0.3%) | 5.76 M | 13.2 GB | 1.73 GB | 0.63 TB |
| 5-min | Aggressive | 100,000 | 57,600 (1.3%) | 28.8 M | 66 GB | 8.6 GB | 3.2 TB |
| 1-min | Conservative | 2,000 | 5,760 (0.1%) | 2.88 M | 6.6 GB | 0.86 GB | 0.32 TB |
| 1-min | Moderate | 20,000 | 57,600 (1.3%) | 28.8 M | 66 GB | 8.6 GB | 3.2 TB |
| 1-min | Aggressive | 100,000 | 288,000 (6.7%) | 144 M | 331 GB | 43 GB | 15.8 TB |

**Bottleneck:** storage and bandwidth, not the rate limit. Request rates stay under 7% of the documented limit even in the aggressive case. A laptop-scale project should use conservative or moderate settings, keep only the top N levels, and store diffs. The active-token count is unknown; measure it before choosing.

**5. WebSocket monitoring**

| Scenario | Messages/day | Messages/month | Raw/day | Compressed/day (~10×) |
|---|---|---|---|---|
| Conservative (top markets, ~10% of events) | 58 M | 1.7 B | 14 GB | ~1 GB |
| Moderate (~40%) | 231 M | 6.9 B | 58 GB | ~6 GB |
| Aggressive (whole universe, Dubach rate) | 577 M | 17.3 B | 144 GB | ~14 GB |

Today's event rate is probably 1/2 to 1/3 of the Dubach-era rate, since trade volume fell from 205 M (March) to 67 M (November) per month [INF]. The WS stream is the only way to get **every** book change. It needs:
- reconnect-and-resync logic: the server sends a full `book` on subscribe;
- a heartbeat (`PING` every 10 s);
- an empirically measured subscription cap.

**6. Periodic order-book collection:** see 3–4. For arbitrage research the binding constraint is **synchronization across legs**. A neg-risk set with 20 outcomes needs all 20 books captured within ~1 s. `POST /books` batches of ≤ 500 tokens do this in one request **[INF]**.

**7. Trade collection across the whole universe:**
- **Live:** the chain is the most complete and needs no Polymarket server: 576 calls/day, ~3.1 M events.
- **Enrichment:** metadata (titles, categories, outcomes) needs Gamma or the HF markets snapshot.
- **Fallback:** UMA adapter `QuestionInitialized` ancillary data carries the question text on-chain [INF: standard UMA CTF adapter design; not checked in source].

### 3.3 Storage estimates

Full trade history (1.42 B rows) and annual growth at the current ~2.2 M fills/day:

| Format | Bytes/row (assumption) | Full history | Growth/year | Comment |
|---|---|---|---|---|
| JSON (API rows) | ~700 | ~1.0 TB | ~570 GB | Archive raw responses only briefly |
| CSV | ~220 | ~313 GB | ~179 GB | Interchange only |
| PostgreSQL | ~270 (heap + 3 indexes) | ~384 GB | ~220 GB | Good for serving or joins on small subsets; poor for full scans on a laptop |
| DuckDB native | ~43 | ~61 GB | ~35 GB | Excellent single-node analytics |
| **Parquet** | **36 (measured)** | **51 GB** | **~29 GB** | **Recommended storage format; DuckDB queries it directly** |

Other datasets:

| Dataset | Rows | Parquet | JSON equivalent | Notes |
|---|---|---|---|---|
| Market metadata | 6.43 M | 0.84 GB (measured) | ~26 GB (~4 KB/market) | Store daily snapshots of active markets to capture metadata changes |
| Raw OrderFilled events | 2.28 B | 143 GB (measured) | ~2.1 TB (922 B/log) | Needed only for fee, builder and exact-order analyses |
| Per-wallet view (HF `users`) | ~4.5 B (est.) | 66 GB (measured) | — | Derived, rebuildable |
| Prices, 3h grain | ~10⁸–10⁹ points [INF] | ~1–10 GB | 5–50× more | Few points per short-lived market |
| Order-book snapshots | Section 3.2 | 0.06–16 TB/year | 0.5–120 TB/year | Dominant cost |
| Trader positions (daily snapshot via API) | Wallets × positions | — | — | **Infeasible for all wallets via API** (millions of wallets at 20 req/s); reconstruct from chain |
| Blockchain records (all exchange logs) | 6.55 M/day | ~0.4 GB/day decoded | 6 GB/day raw | Keep decoded only |

**Recommended stack (research phase):** Parquet files on local disk, queried with DuckDB. Optionally PostgreSQL for small curated tables (watchlists, wallet labels). Working set for Phase R1: ~52 GB (trades + markets). ~311 GB to hold everything.

---

## Report 4: Trader intelligence feasibility

### 4.1 Source data

1. **On-chain fills.** Maker, taker, side, token, amounts and fee per fill. Complete since 2022-11-21.
2. **On-chain lifecycle events.** Split, merge, convert (neg-risk), redeem, ERC-1155 transfers. Needed to account for positions that never pass through the order book.
3. **Resolutions.** Payout vectors.
4. **Data API v2 per-wallet data.** PnL series (incl. fees, rebates, rewards), positions with `avg_price`, account-to-wallet grouping.
5. **Market metadata.** Category, end date, neg-risk grouping.

### 4.2 Metric-by-metric assessment

| Metric | Required data | Method | Accurate? | Missing data / known bias | Confidence |
|---|---|---|---|---|---|
| **Realized PnL** | Fills + fees + merges/redeems + resolutions | Average-cost or FIFO per (wallet, token); realize on sell, merge, redeem or resolution; subtract fees | **Yes**, if lifecycle events are included | Rewards and rebates paid separately (in pUSD transfers or off-chain); transfers between wallets break cost basis | High |
| **Unrealized PnL** | Open position × mark price | Mark at mid, last trade or bid. **Mark at the bid** (liquidation value) for honesty | Approximate | Thin books make mid-marks unreliable (Li et al. 2026: 10 k shares cost 6.6× mid in thin markets) **[3P]**; becomes realized at resolution | Medium |
| **Total PnL** | Sum of the above | Realized + unrealized; compare with `/v2/user-pnl` | Yes | Polymarket's own methodology is not published; reconcile on a sample | High (realized) |
| **ROI** | PnL ÷ capital | Denominator choice matters: peak capital deployed (preferred), sum of buys, or deposits | Definition-dependent | Capital is fungible across markets; deposits are not visible per market | Medium |
| **Win rate** | Closed positions | Share of positions with PnL > 0 | Yes, but **misleading** | Rewards favourite-buyers: buying at 0.95 wins 95% of the time with negative skew | High (number), Low (meaning) |
| **Profit factor** | Closed positions | Σ gains ÷ Σ losses | Yes | Same skew problem | Medium |
| **Maximum drawdown** | Daily equity curve | Mark-to-market equity, including open positions | Approximate | Needs daily marks for every open position (history at 3h grain is fine) | Medium |
| **Sharpe ratio** | Daily returns on capital | Mean ÷ std of daily returns; **deflated Sharpe** for selection | Weak | Binary, event-clustered, non-normal returns; capital base ambiguous; few independent bets | Low |
| **Holding period** | Fill timestamps per position | Entry to exit or resolution, FIFO-matched | Yes | Merges and redemptions count as exits | High |
| **Trade frequency** | Fills | Count per day | Yes | Bots and market makers dominate counts | High |
| **Position sizing** | Fills, positions | USDC at entry; share of wallet capital | Yes (absolute), Medium (relative) | Multi-wallet accounts | High / Medium |
| **Market concentration** | Positions by market and category | Herfindahl index of exposure | Yes | Correlated markets (one election, many markets) look diversified but are not | High |
| **Category performance** | Positions + categories | PnL by category | Yes | Category labels change over time; use the snapshot at trade time if possible | Medium |
| **Forecasting accuracy** | Entry price, outcome | Brier/log-score of *position direction vs market price at entry*: realized edge = payout − entry price | **Yes, and the best skill measure** | Needs entry-time prices (available from fills themselves) | High |

### 4.3 Telling skill from luck and from strategy type

Polymarket returns are binary, skewed and clustered by event. Raw PnL rankings across millions of wallets **will** be dominated by lucky wallets: with N ≈ 10⁶ wallets, the top 0.1% (~1,000 wallets) will look exceptional under the null of zero skill [INF, multiple-testing arithmetic].

Required controls:

1. **Use a market-relative edge, not PnL.** For each fill, edge = (resolution payout − execution price) × size, net of fees. This is a "closing line value" analogue: the market price is the benchmark, so luck averages to zero only when the market is calibrated. Test calibration first (Report 9, item 9).
2. **Cluster by event.** Treat all positions tied to one underlying outcome (e.g. "Trump wins" across 40 markets) as one bet. Use event-clustered standard errors or a block bootstrap.
3. **Out-of-sample persistence.** Rank wallets on period T1 (e.g. 2024-H2) and test whether T1 winners beat T1 median wallets in T2 (2025), using rank correlation and decile spreads. Skill persists; luck does not.
4. **Permutation null.** Keep each wallet's timing and sizes, randomize trade direction, or substitute the market's price-implied outcome probabilities. Compare the real edge to the null distribution.
5. **Multiple-testing control.** Benjamini–Hochberg FDR over wallets; deflated Sharpe (Bailey & López de Prado) for Sharpe-style ranks; a minimum number of independent events (e.g. ≥ 30 distinct events).
6. **Survivorship and selection bias.** Never start from the leaderboard. It is top-N only and windowed, so it shows survivors. Start from the full wallet population on-chain, including wallets that stopped trading.
7. **Unrealized PnL distortion.** Evaluate on resolved positions, or mark open positions at the bid.
8. **Wash trading.** Remove wallets and fills flagged by self-counterparty and network methods before ranking. Columbia (press): ~25% of historical volume wash-like; Dubach: self-trade median 1%, 22% upper tail **[3P, ABS]**.

Strategy fingerprints, all computable from fills:

| Behaviour | Fingerprint |
|---|---|
| **Market making** | High maker share; two-sided quoting in the same token; inventory mean-reverting to ~0; small edge per fill; many merges; rebates in the PnL series |
| **Arbitrage (neg-risk rebalancing, complete sets)** | Near-simultaneous buys across all outcomes of an event, or YES+NO, followed by merge/convert/redeem; tiny, near-certain PnL |
| **Momentum** | Entries in the direction of the prior Δprice over horizon h |
| **Mean reversion / contrarian** | Entries against the prior Δprice; profits after large one-sided moves |
| **Information advantage** | Positive edge concentrated shortly before large repricings or resolution; entries in thin markets ahead of news (Nechepurenko's "Information Leakage Score"; Ibrahim & Zaki's dislocations) |
| **Market exposure / beta** | Edge explained by category-level biases (e.g. systematically buying favourites). Regress wallet edge on strategy factors (favourite-longshot, momentum, time-to-resolution) and look at the alpha residual |

**Can consistently profitable traders be identified? Yes, statistically, for wallets with enough independent events.** Confidence: Medium.
- The data supports it fully.
- The limit is statistical power, not data.
- Whether copying them would be profitable is a separate, untested question. It depends on latency, capacity and whether edge comes from information that copying cannot replicate.

---
## Report 5: Arbitrage research

Notation:
- `a` = best ask, `b` = best bid, per outcome token.
- `r` = category taker feeRate. The fee per share bought at price p is `r·p·(1−p)` **[DOC]**.
- `g` = per-transaction cost (gas/relayer; small on Polygon, often abstracted by Polymarket's relayer for proxy wallets **[INF]**).

"Guaranteed" below means guaranteed *given correct resolution under the stated rules*. Resolution risk is never zero.

### 5.1 D1: Binary YES/NO arbitrage

- **Condition (long the complete set):** `a_Y + a_N + r[a_Y(1−a_Y) + a_N(1−a_N)] + g < 1`. Buy both, then **merge** immediately into 1 pUSD. The profit is locked in without waiting for resolution.
- **Condition (short the complete set):** `b_Y + b_N > 1 + fees`. Mint a set for 1 and sell both legs.
- **Structural finding:** the Polymarket CLOB treats YES and NO as one book. It matches a YES buy against a NO buy by **minting**, and a YES sell against a NO sell by **merging** (match types COMPLEMENTARY, MINT and MERGE **[DOC: ctf-exchange-v2]**). The displayed YES ask therefore already includes the implied ask `1 − b_N`, so `a_Y + a_N < 1` cannot persist between resting orders **[INF, from the matching design]**.
- **Detection feasibility:** trivial from book snapshots.
- **Historical evidence:** "market rebalancing arbitrage" in Saguillo et al. includes the single-condition case **[ABS]**. The split between binary and multi-outcome is not in the abstract.
- **Execution challenges:** latency races against the matching engine itself; fees on both legs.
- **Likely failure mode:** opportunities exist only for milliseconds, or as stale quotes.
- **Verdict:** **guaranteed-type arbitrage, but structurally suppressed.** Low research value. Confidence: Medium-High.

### 5.2 D2: Multi-outcome (neg-risk) complete-set arbitrage

For an event with N mutually exclusive, exhaustive outcomes (each a binary market under the Neg Risk adapter):

- **Long YES set:** `Σᵢ a_i^YES + Σᵢ r·a_i(1−a_i) + g < 1`. Exactly one YES pays 1.
- **Long NO set:** `Σᵢ a_i^NO + fees < N − 1`. All but one NO pays. The NegRisk adapter's **convert** turns NO positions into collateral plus complementary YES positions, so the profit can be realized early **[DOC: neg-risk-ctf-adapter; INF on exact use]**.
  - Because the NO ask ≈ 1 − YES bid, this is equivalent to `Σ b_i^YES > 1`.
- **Size:** the executable size is set by the thinnest leg. Walk each book level by level, giving a piecewise-linear cost; solve it as a small LP over levels.

**Checking that the outcome set is complete and settles compatibly** (all required before calling it arbitrage):

1. All markets share one neg-risk event ID and the `negRisk` flag.
2. The event rules state mutual exclusivity and exhaustiveness.
3. Check for "Other" or placeholder outcomes. Augmented neg-risk events can **add outcomes later**, so a "complete" set can become incomplete [DOC: neg-risk docs describe augmentation; exact Gamma field name UNVERIFIED].
4. No outcome may be resolvable 50/50 or cancellable.
5. Every leg must accept orders (`acceptingOrders`, not `closed`).
6. Use the same collateral (pUSD).

**Evidence:**
- Saguillo et al. (AFT 2025) estimate **$40 M realized profit** from rebalancing and combinatorial arbitrage on Polymarket **[OBS: arXiv 2508.03474 abstract]**.
- That figure is pre-V2, measured largely before the 2026 taker-fee expansion, and aggregated across all arbitrageurs. It says nothing about the profit available to a new entrant today.

**Execution challenges:**
- N non-atomic legs, so partial-fill (leg) risk;
- fees on each leg;
- minimum order sizes and tick sizes;
- competition from bots co-located in eu-west-2 (Polymarket's primary region **[DOC: geoblock page]**).

**Verdict:** **guaranteed-type, historically real, competition unknown.** The best-evidenced arbitrage class. Research feasibility:
- **executed** arbitrage, from trades: High;
- **executable** arbitrage: needs synchronized book snapshots (Report 3). Medium.

Confidence: Medium.

### 5.3 D3: Cross-market logical arbitrage

**Constraints as maths:** if event A implies event B (A ⊆ B), then fair prices satisfy `P(A) ≤ P(B)`.

- **Violation:** `b_A > a_B`.
- **Trade:** buy B-YES at `a_B` and buy A-NO at `a_¬A ≈ 1 − b_A`. Cost `c = a_B + a_¬A`.
- **Payoffs:**
  - if A happens: 1 (B pays);
  - if B but not A: 2;
  - if not B: 1 (A-NO pays).

  The minimum payoff is 1, so the profit is `≥ 1 − c − fees` when `c < 1`.
- **No merge across conditions:** capital is **locked until the later resolution**, so compare the annualized return `(1/c − 1)·(365/days)` with the cost of capital.

Common, machine-detectable families:

| Family | Constraint | Example |
|---|---|---|
| Date ladders | `P(X by t₁) ≤ P(X by t₂)` for t₁ < t₂ | "Fed cuts by March" ≤ "by June" |
| Threshold ladders | `P(S > k₁) ≥ P(S > k₂)` for k₁ < k₂ | "BTC > 100k" ≥ "BTC > 110k" |
| Hierarchy | `P(candidate wins) ≤ P(party wins)` | Election markets |
| Conjunction | `P(A ∧ B) ≤ min(P(A), P(B))` | Combined-condition markets |
| Partition sums | `Σ P(bins) = 1` | Neg-risk (see D2) |

The examples in the brief map onto these families:
- candidate ⊆ party (hierarchy);
- acquisition ⊆ "deal announced" (hierarchy);
- recession defined via a GDP threshold (threshold ladder or hierarchy);
- economic threshold ladders.

**Detection:**
- **Ladders:** parse `groupItemTitle` and the question text within an event (dates, numeric thresholds).
- **Hierarchies:** need semantic matching (LLM-assisted, human-validated). Saguillo et al. used topical similarity, timeliness and expert validation **[ABS]**.

**Failure modes:**
- Rules mismatch (different resolution sources, time zones, "by" vs "on", inclusive vs exclusive thresholds).
- Early resolution of one leg.
- UMA disputes.
- Capital lock-up.
- Apparent violations made of stale quotes.

**Verdict:** **guaranteed only if the logical implication survives a rules-level check.** Otherwise it is a relative-value trade. Feasibility: ladders High; general hierarchies Medium. Confidence: Medium.

### 5.4 D4: Combinatorial arbitrage (LP/IP)

**Setup:**
- Base events e₁…e_m with feasible joint states Ω ⊆ {0,1}^m (defined by logical constraints).
- Securities i = 1..n with payoffs a_i(ω) ∈ {0,1}.

**No-arbitrage theorem:** a price vector is arbitrage-free iff it lies in the **marginal polytope** `M = conv{a(ω) : ω ∈ Ω}`. With spreads, the condition becomes: there exists `q ∈ M` with `b ≤ q ≤ a`.

**Detection LP** (buy YES quantity `x_i` at `a_i`, buy NO quantity `y_i` at `1 − b_i`):

```
maximize   t
subject to Σᵢ x_i·a_i(ω) + Σᵢ y_i·(1 − a_i(ω)) − Σᵢ [x_i·a_i^ask + y_i·a_i^NO,ask] − fees(x, y) ≥ t   for all ω ∈ Ω
           0 ≤ x_i, y_i ≤ depth_i
           Σᵢ (x_i + y_i) ≤ budget
```

If `t > 0` there is a guaranteed profit (before execution risk). Notes on solving it:
- **Fees** `r·p(1−p)` are linear in shares at a fixed price level, so the problem stays an LP.
- **Book depth** enters through per-level variables.
- **Large Ω:** use constraint generation. Solve over a subset of states, then find the most violated ω with an integer program (an IP oracle, as in Kroer et al. 2016, which uses Frank-Wolfe with an IP oracle **[ABS]**).

**Execution feasibility:** the hard part.
- Many legs, none atomic.
- Liquidity is spread across markets.
- Positions are held to resolution.
- Polymarket "Combos" (parlay/RFQ) products exist, but were not analysed here.

**Evidence:** included in Saguillo et al.'s $40 M aggregate, which the abstract does not split by type.

**Verdict:** mathematically well-posed and testable on historical *prices*. Executable profitability is unproven. Feasibility Medium-Low (semantic dependency mapping is the bottleneck). Confidence: Low-Medium.

### 5.5 D5: Cross-platform arbitrage

| Aspect | Finding |
|---|---|
| Data accessibility | Kalshi has a public REST market-data API, but `api.elections.kalshi.com` timed out from this network **[OBS]**. Manifold is reachable and free, but play money **[OBS]**. Limitless has a public API (Base chain) **[OBS by agent]**. PredictIt returned 403 to automated access **[OBS by agent]**. |
| Comparability | Wording, resolution source and timing differ. Gebele & Matthes (arXiv 2601.01706) attribute persistent price differences to "semantic non-fungibility" and structural limits, not belief differences **[ABS]**. The Cardi B halftime case (Feb 2026) reportedly resolved differently on the two venues **[3P]**. |
| Settlement | Kalshi: centralized, within hours **[3P]**. Polymarket: UMA optimistic oracle, ~2 h liveness when undisputed, days to weeks when disputed **[DOC: uma-ctf-adapter; 3P]**. |
| Fees | Kalshi taker `ceil_cent(0.07·C·P(1−P))` **[3P, schedule snippet]**; Polymarket `r·C·p(1−p)` with r = 0.01–0.05. At p = 0.5 the combined taker fees are ~1.5–3.0¢ per $1 pair [INF], before spread and slippage. |
| Evidence | Practitioner studies: gaps cleared both venues' fees in ~10% of readings for one midterm contract, almost never for pre-game sports **[3P: Vultax]**; median real gap ~0.8¢ and 0/12 headline arbitrages survived a freshness check **[3P: predictmarketcap]**. No peer-reviewed gap-frequency study found. |
| Geography | Polymarket international blocks or makes close-only the US, UK, France, Germany, Italy, Singapore and others **[DOC: geoblock]**. India blocks Polymarket at ISP level **[3P]**. Kalshi claims 140+ countries; India status unclear **[3P]**. **Executing both legs legally from India is doubtful.** |
| Capital | Fully collateralized on both venues, locked until the later resolution. No cross-margining. |

**Verdict:** a statistical/semantic opportunity rather than guaranteed arbitrage, because resolution mismatch risk is intrinsic. Low feasibility for this researcher. Confidence: Medium.

### 5.6 Summary of arbitrage classes

| Class | Type | Data needed | Historical test possible now? | Executable test needs | Evidence of profit |
|---|---|---|---|---|---|
| Binary YES/NO | Guaranteed | Books | Trades only (executed) | Live books (ms-level) | Suppressed by design |
| Neg-risk complete set | Guaranteed* | Books for all legs | **Yes** (executed arbs visible in fills plus merges/converts) | Synchronized book snapshots | **$40 M historical aggregate** [ABS] |
| Logical ladders/hierarchies | Guaranteed* if rules align | Prices + rules text | **Yes** (3h prices, trades) | Books | None quantified |
| Combinatorial (LP/IP) | Guaranteed* | Prices + dependency graph | Yes (prices) | Books + multi-leg execution | Part of the $40 M; unsplit |
| Cross-platform | Semantic/statistical | Both venues' books and rules | Partly (Kalshi data unreachable here) | Accounts on both venues | Practitioner reports: mostly vanishes after fees |

\* Conditional on correct, compatible resolution.

---

## Report 6: Statistical arbitrage research

Prediction-market prices are **bounded martingale-like processes that jump to 0 or 1 at resolution**. Standard stat-arb tools need adapting:

- Work in **logit space** `x = ln(p/(1−p))`.
- Exclude the final hours before resolution, or model them separately.
- Never test cointegration naively on raw prices: every series becomes non-stationary as it approaches resolution.

| Method | Approach | Data | Feasibility | Main risks | Prior evidence |
|---|---|---|---|---|---|
| **Correlation / co-movement** | Correlate logit returns of markets in the same event family; build a factor model (e.g. an election factor) | 3h prices (free, permanent) or trade-derived series | High | Spurious correlation from shared news; regime shifts | Not found for Polymarket |
| **Spread trading vs a theoretical relation** | Spread = observed price − model-implied price (e.g. `P(A)` vs `P(A|B)·P(B)`, or ladder monotonic fit); trade z-score deviations `z = (s − μ)/σ` | Prices + dependency map | Medium | Model misspecification; capital lock-up; one-way resolution jumps | Saguillo et al. (relations exist) [ABS] |
| **Cointegration** | Engle–Granger/Johansen on logit prices of near-equivalent contracts (e.g. same question on two venues, or duplicate markets) | Prices | Low-Medium | Bounded processes violate assumptions; short windows | Not found |
| **Mean reversion after price impact** | Event study: returns after large one-sided trades (h = 1 min … 1 day), net of spread and fees | Trades (free, full) + books for spread | **High** | Impact may be informed (permanent), not liquidity (temporary) | Tsang & Yang corrected price impact; Ibrahim & Zaki: 44,976 ≥ 5-pp dislocations [ABS] |
| **Favourite-longshot / calibration bias** | Bin trade prices; compare with realized outcome frequencies; logistic regression of the outcome on logit(price) by category and time-to-resolution | Trades + resolutions | **High** | Shifts by category and over time; fees erase small edges | Kalshi: longshots lose after fees, favourites small positive returns (Bürgi et al.) [3P]; Page & Clemen 2013 [3P] |
| **Deadline decay ("theta")** | In "X by date" markets, test whether YES prices decay too slowly as the deadline nears | Prices + end dates | High | Clustering of news near deadlines | Not found (commonly claimed) |
| **Conditional probabilities** | Estimate `P(B|A)` from related markets and compare with conditional markets where they exist | Prices | Medium | Few true conditional markets | Hanson LMSR theory [3P] |
| **Order-flow toxicity** | VPIN-like measures predicting price moves; Qin & Yang link toxicity to forecast error | Trades (aggressor side is on-chain ground truth) | High | Predictive does not mean tradable after fees | Qin & Yang: tick rule / BVC ~50% accuracy, so use on-chain sides [ABS] |
| **Short-horizon crypto up/down vs spot** | Compare 5/15-min market prices with the reference spot (Chainlink via PolyBolt) | Live books + spot feed | Medium (live only) | Latency race; these markets carry the **highest fee rate (0.05)** [DOC] | Yushkov (tennis): no taker strategy earned significantly above zero gross [ABS] |

**Key difference from guaranteed arbitrage:** each item above is a *hypothesis about predictable mispricing*. It needs out-of-sample testing, fee and spread modelling, and multiple-testing control. None has published, fee-adjusted, out-of-sample profitability evidence on Polymarket that we found. Confidence that the **research is feasible:** High. Confidence in **profitability:** none established.

---
## Report 7: Academic research review

Verification key:
- **ABS** = arXiv abstract page fetched and checked by the research agent. I re-checked the two key Polymarket claims myself: Saguillo's "$40 million" and Qin & Yang's "1.20 billion trade records … $61 billion" **[OBS]**.
- **SRCH** = metadata from search or RePEc listings only.
- **PRESS** = press coverage only.

Full details (methods, limitations, URLs) are in `raw/03_literature.md`.

### 7.1 Polymarket-specific empirical work (most relevant)

| Source | Date | Data and method | Main finding | Limitations | What we can independently test |
|---|---|---|---|---|---|
| Saguillo, Ghafouri, Kiffer, Suarez-Tangil, *Unravelling the Probabilistic Forest: Arbitrage in Prediction Markets*, arXiv 2508.03474 (AFT 2025) **ABS** | 2025-08 | Polymarket on-chain data; heuristic pruning of market pairs (timeliness, topic, combinatorial relations) plus expert validation; rebalancing vs combinatorial arbitrage | "Realized estimate of 40 million USD of profit extracted" | Pre-V2; fee treatment not in the abstract; not split by type | **Yes.** Detect executed neg-risk arbitrage from fills plus merge/convert events in the HF data; replicate the profit estimate; extend through 2026 to see the effect of fees and V2 |
| Tsang & Yang, *The Anatomy of a Blockchain Prediction Market: Polymarket in the 2024 U.S. Presidential Election*, arXiv 2603.03136 **ABS** | 2026-03 | Complete on-chain ledger of 249 election markets; turnover vs net-inflow decomposition (mint/burn inside trades) | October Trump-market turnover $391 M vs $958 M naive volume; a 5-pp move cost $9.1 M vs $15.6 M naive | One election | **Yes.** Volume decomposition and corrected price impact on any market family |
| Dubach, *The Anatomy of a Decentralized Prediction Market: Microstructure Evidence from the Polymarket Order Book*, arXiv 2604.24366 **ABS** | 2026-04 | 30 B order-book events over 52 days joined to on-chain trades; pre-registered 600-market panel | Eight stylized facts incl. a longshot spread premium; self-counterparty wash share median 1%, 22% upper tail | 52-day window; author's private archive | **Partly.** On-chain facts yes; book facts need our own recording |
| Qin & Yang, *Polymarket-v1 Database*, arXiv 2606.04217 **ABS** | 2026-06 | All V1 fills 2022-11-21 → 2026-04-28: 1.20 B trades, 1.30 M markets, $61 B nominal; aggressor ground truth | Tick rule 49.83% and BVC 50.51% accuracy (near random); toxicity linked to forecast error (snippet) | V1 only; download location not confirmed | **Yes.** Aggressor-side ground truth is in the HF data (maker/taker) |
| Ibrahim & Zaki, *Price Dislocations, News Citations, and Epistemic Leverage on Polymarket*, arXiv 2609.06005 **ABS** | 2026-09 | 173.7 M signed trades; 6,990 news articles; LLM matcher | 44,976 dislocations (≥ 5 pp, one-sided flow) | Selected sample for impact figures | **Yes.** Dislocation detection plus post-dislocation reversal test (stat-arb H5) |
| Yushkov, *Model Edge or Model Miscalibration? A Prospective Test on Polymarket Tennis*, arXiv 2612.08019 **ABS** | 2026 | 5,498 live, prospectively logged observations | Market calibrated pre-play; models not; no taker strategy significantly above zero gross | Tennis only | Method yes; needs live collection |
| Nechepurenko, *ForesightFlow: An Information Leakage Score Framework*, arXiv 2605.00493 **ABS (metadata)** | 2026-05 | Brier-score decomposition plus on-chain wallet features; 8 documented insider episodes | Labelled validation set for informed trading | Preprint | **Yes.** Informed-trader detection (Report 4) |
| Sirolly, Ma, Kanoria, Sethi, *Network-Based Detection of Wash Trading* (Columbia) **PRESS** | 2025-11 | Iterative network scoring of wallets | ~25% of historical volume wash-like; 14% of 1.26 M wallets flagged; peak ~60% (Dec 2024) | Primary paper not retrieved | **Yes.** Re-implement on the HF wallet data |
| Gebele & Matthes, *Semantic Non-Fungibility and Violations of the Law of One Price in Prediction Markets*, arXiv 2601.01706 **ABS** | 2026-01 | Cross-venue semantic event alignment, human-validated | Price dispersion persists; structural, not informational | Abstract only read | Matching method yes; Kalshi data unreachable here |
| Li, Chaliasos, Xu, *A Portfolio Underwriting AMM for Tail Liquidity…*, arXiv 2611.41626 **ABS (metadata)** | 2026-11 | Polymarket book depth | Thin markets: 10 k shares cost 6.6× mid at the median | Design paper | Depth statistics from our own snapshots |
| Cutting et al., arXiv 2507.08921; Clinton & Huang (Vanderbilt) **ABS meta / PRESS** | 2025 | Markets vs polls; cross-venue accuracy | Polymarket competitive with polls; accuracy-count comparisons vary by version | Not read in full | Calibration study (H1) |
| *Executable Arbitrage and Market Efficiency in Prediction Markets*, arXiv 2608.00666 **[UNVERIFIED content]** | 2026 | — | Exists; findings not read | — | Read before Phase R2 |

### 7.2 Other platforms and foundations

| Source | Date | Finding | What we can test |
|---|---|---|---|
| Bürgi, Deng, Whelan, *Makers and Takers: The Economics of the Kalshi Prediction Market* (CEPR DP 20631) **SRCH** | 2025 | Favourite-longshot bias; longshots lose after fees; makers out-earn takers | **Yes.** Replicate maker vs taker returns on Polymarket (roles are explicit on-chain) |
| Kroer, Dudík, Lahaie, Balakrishnan, arXiv 1606.02825 **ABS** | 2016 | Arbitrage-free combinatorial pricing via an IP oracle with Frank-Wolfe/Bregman projection | Algorithm for D4 detection |
| Chen & Pennock, UAI 2007 (arXiv 1206.5252) **ABS**; Hanson, JPM 2007 **SRCH** | 2007 | LMSR theory; bounded-loss market makers | Theory only |
| Page & Clemen, *Economic Journal* 2013 **SRCH** | 2013 | Calibrated near resolution; biased far out; favourite-longshot pattern | **Yes.** Calibration vs time-to-resolution (H1) |
| Snowberg & Wolfers, *JPE* 2010 **SRCH** | 2010 | Favourite-longshot bias explained by misperception | Interpretation of H1 |
| Wolfers & Zitzewitz 2004, 2006; Manski 2006; Rothschild 2009 **SRCH** | 2004–09 | Prices ≈ mean beliefs under conditions; partial identification; markets vs polls | Conceptual |
| Cong, Li, Tang, Yang, *Crypto Wash Trading*, Mgmt Sci 2023 **ABS meta** | 2021/23 | Trade-size digit and rounding tests; > 70% wash on unregulated exchanges | **Yes.** Cheap screening tests on Polymarket trade sizes |

### 7.3 Gaps in the literature (opportunities)

- **No study covers Polymarket after the V2 migration** (April 2026 onwards) or after the 2026 fee expansion.
- No peer-reviewed study of trader **skill persistence** on Polymarket.
- No fee-adjusted, out-of-sample stat-arb study on Polymarket.
- No reproducible cross-venue gap-frequency study.
- Replication code: none official. Third-party repos (`tufstraka/polybot`, `seralifatih/pm-arbitrage`, `realfishsam/prediction-market-arbitrage-bot`) are unverified hobby projects.

---

## Report 8: Data quality assessment

### 8.1 Limitations and their research impact

| Limitation | Evidence | Impact on research | Mitigation |
|---|---|---|---|
| **V2 migration discontinuity** (2026-04-28): new contracts, pUSD collateral, two position systems (CTF `tokenId` vs PositionManager `positionId`), new exchange `0xe3333700…` (first fills May 2026) | [DOC] changelog, onchain-position-data page; [OBS] live logs; HF README | Pipelines keyed on V1 addresses or token IDs silently miss most current volume | Index all five exchange contracts; key positions by (system, id) |
| **Deprecated sources returning wrong data** | [OBS] Goldsky subgraph "stale and incorrect"; Dune table deprecated 2026-11-16 | Old tutorials and repos give wrong numbers | Use only the sources in Report 1; check `/v2/status` freshness |
| **Missing fine-grained price history** | [DOC] 1-min ≥ 7 d, 5-min ≥ 60 d | Intraday studies of the past are impossible from the API | Derive from trades; record live going forward |
| **Sparse price series** | [DOC] "nothing may assume uniform spacing" | Naive resampling creates fake prices | Forward-fill carefully, with explicit staleness |
| **Unknown price-series construction** (trade vs midpoint) | [DOC gap] | Wrong if treated as executable prices | Empirically compare with trades |
| **Incomplete API trade history** | [DOC] condition/event shapes: fixed 3-year window; global feed: 2 months; v1 offset cap 10,000 | Per-market history before ~Dec 2023 missing via API | HF dataset and chain |
| **Duplicate and double counting** | [3P] HF: each taker order emits a summary `OrderFilled` (taker = exchange); Dune: each trade appears ≥ 2× (maker and taker legs); API `taker_only` default | Volume overstated 1.5–2× if not de-duplicated | Unique key (tx_hash, log_index); drop summary events; filter `is_taker_side` |
| **Volume definition** | [ABS] Tsang & Yang: naive volume overstates turnover ($958 M vs $391 M) | Liquidity and impact metrics inflated | Use turnover/net-inflow decomposition |
| **Timestamp issues** | Block time (Polygon, 1.5 s blocks [OBS]) vs API timestamps; reorgs; HF rows not sorted within a month [3P] | Event ordering errors in microstructure work | Sort by (block_number, log_index); use finalized blocks |
| **Metadata changes** | Gamma returns the latest state only; rules clarifications; category relabelling; HF markets is a snapshot | Look-ahead bias (e.g. category assigned after the fact) | Keep dated metadata snapshots going forward |
| **Resolution ambiguities** | UMA disputes (days to weeks); fractional payouts; cross-venue divergence (Cardi B) [3P] | Wrong labels in calibration and PnL; arbitrage that wasn't | Use on-chain payout vectors; flag disputed markets |
| **Wallet identity limits** | Proxy wallets; multi-wallet accounts (the API groups them, the chain doesn't) [DOC]; Sybil wallets; exchange-as-taker rows | Trader stats split or merged incorrectly | Use API account grouping for wallets of interest; cluster by funding graph |
| **No order-book history** | [DOC] | Executable arbitrage and liquidity can't be studied historically | Record forward; or buy Tardis (from 2026-05-25) |
| **Liquidity distortions** | Liquidity-rewards and maker-rebate programs pay for resting depth near the mid [DOC]; wash trading 1% median to ~25% of volume [ABS/PRESS] | Displayed depth and volume overstate real tradable liquidity | Measure depth at size; exclude flagged wash flow |
| **Incomplete trader accounting** | Splits, merges, conversions, redemptions, transfers, rewards, rebates, pUSD wrap/unwrap | Naive fill-only PnL is wrong for market makers and arbitrageurs | Full lifecycle ledger; reconcile with `/v2/user-pnl` |
| **WebSocket disconnections** | Heartbeat required (PING every 10 s); subscription cap undocumented; "Matching Engine Restarts" docs page exists (not read) | Gaps in the book stream | Resync from `POST /books` after reconnects; log gaps explicitly |
| **API throttling** | Cloudflare queues rather than rejecting; `429` + `Retry-After` on v2 [DOC] | Silent latency, so stale snapshots | Measure latency; stay ≤ 30% of limits |
| **Network access (this researcher)** | [OBS] all Polymarket hosts blocked from this network | No live official data without a lawful access arrangement | Chain + HF for history; legal decision for live collection |
| **Ingestion lag** | `/v2/status` reports `age_seconds` [DOC] | Recent data incomplete | Check before each pull |

### 8.2 Data reliability matrix

| Dataset | Availability | Historical depth | Completeness | Reliability |
|---|---|---|---|---|
| **Market metadata** | Free: Gamma (no key), HF snapshot | All markets since launch (latest state only) | ~100% of CLOB markets (6.43 M) [OBS]; no past versions | **High** for identifiers; **Medium** for categories and rules (mutable) |
| **Price history** | Free: Data v2 `/v2/prices-history` | 3h/12h: 2022-11-18 → now; 1m: ≥ 7 d; 5m: ≥ 60 d; 30m: ≥ 90 d [DOC] | Sparse by design; construction undocumented | **Medium** (coarse); trade-derived series **High** |
| **Trades** | Free: HF dataset, chain, Data v2 | 2022-11-21 → now (chain/HF); API: user full, condition 3 yrs, global 2 months | **Complete on-chain** [OBS: live fill rates match HF December rates]; de-duplication required | **High** |
| **Order books** | Live only (REST snapshots, WS); paid history (Tardis from 2026-05-25) | None from Polymarket | Whatever we record | **High** live / **None** historical |
| **Trader activity** | Free: chain + `/v2/activity` (`start=1`) | Full | Complete for fills and lifecycle events on-chain; off-chain rewards via API | **High** |
| **Positions** | Free: `/v2/positions` (current, closed); chain replay | Current state plus closed set; snapshots (depth undocumented) | API: per wallet only (not bulk-feasible for millions of wallets); chain replay complete | **High** (chain replay) / **Medium** (API PnL methodology undocumented) |

---
## Report 9: Opportunity ranking

Scores run 1–5, where **5 = favourable** (more data, easier, less dependency, more value). Execution complexity is scored for a *trading* use; "n/a" means the research outcome is analytical. **Research feasibility is not profit evidence**, and the "profit evidence" column is scored separately.

| Rank | Opportunity | Data avail. | Historical feasibility | Technical simplicity | Statistical ease | Low DQ dependency | Execution simplicity | Research value | Profit evidence | Confidence in assessment |
|---|---|---|---|---|---|---|---|---|---|---|
| 1 | **Trader intelligence** (skill vs luck, persistence) | 5 | 5 | 3 | 2 | 3 | n/a (copying: 2) | 5 | 2: large realized PnL exists; persistence untested | High |
| 2 | **Probability forecasting / calibration** (favourite-longshot, deadline decay) | 5 | 5 | 4 | 3 | 4 | 3 | 4 | 3: shown on Kalshi; untested on Polymarket | High |
| 3 | **Multi-outcome (neg-risk) arbitrage** | 4 (executed) / 2 (executable) | 4 | 3 | 4 | 3 | 2 | 4 | **4: $40 M realized, 2024–25** | Medium |
| 4 | **Market anomaly detection** (wash trading, informed flow, dislocations) | 5 | 5 | 3 | 3 | 3 | n/a | 4 (also a prerequisite for #1) | n/a | High |
| 5 | **Cross-market logical arbitrage** (ladders, hierarchies) | 4 | 4 | 3 | 4 | 2 (rules text) | 2 | 4 | 2: none quantified | Medium |
| 6 | **Statistical arbitrage** (impact reversal, relative value) | 4 | 4 | 3 | 1 | 3 | 3 | 3 | 1: none published, fee-adjusted | Medium |
| 7 | **Trader strategy discovery** (clustering behaviours) | 5 | 4 | 2 | 2 | 3 | 2 | 4 | 1 | Medium |
| 8 | **Combinatorial arbitrage** (LP/IP) | 3 | 3 | 1 | 3 | 2 | 1 | 3 | 3: part of the $40 M, unsplit | Low-Medium |
| 9 | **Cross-platform arbitrage** | 2 (Kalshi unreachable here) | 1 | 2 | 3 | 1 | 1 (jurisdiction) | 2 | 2: practitioners say gaps mostly vanish after fees | Medium |
| 10 | **Binary YES/NO arbitrage** | 3 | 2 | 4 | 5 | 3 | 1 | 1 | 1: structurally suppressed | Medium-High |

**Why this order:**

1. **Trader intelligence** uses only data that is complete and free. It answers the brief's central question ("can profitable traders be identified?") and fills a literature gap (no persistence study exists).
2. **Calibration** has the simplest data path and gives the market-relative benchmark that #1 needs.
3. **Neg-risk arbitrage** has the strongest profit evidence. But the evidence is historical and aggregate, and measuring *current executable* opportunity needs live books.
4. **Anomaly detection** is a prerequisite: wash flow must be removed before ranking traders.
5. **Logical ladders** come next: cheap to detect, unknown value.
6. **Stat-arb** has many hypotheses and weak priors.
7. **Strategy discovery** is valuable, but its output is descriptive.
8. **Combinatorial arbitrage** is hard to map and hard to execute.
9. **Cross-platform** is blocked by jurisdiction and data access here.
10. **Binary arbitrage** is suppressed by the matching design.

---

## Report 10: Recommended future research plan

*(Recommendations only. Nothing below has been started.)*

### 10.1 Decisions you need to make first

| Gate | Decision | Why it matters |
|---|---|---|
| **G0: Live-data access** | Whether, and from where, live Polymarket API/WS collection may lawfully run (India blocks Polymarket at ISP level; Polymarket's terms reportedly forbid VPN circumvention) | Phase R2 (order books, executable arbitrage, fine-grained prices) depends on it. **Phase R1 does not.** |
| **G1: Disk** | 52 GB (trades + markets) minimum; 311 GB for the full dataset; plus growth (~29 GB/year trades Parquet) | Laptop feasibility |
| **G2: Scope** | Research-only analytics, or eventual trading? | Trading adds legal, latency and capital questions (fees, eu-west-2 co-location, jurisdiction) |

### 10.2 Phase R1: historical research with zero Polymarket-server dependency

Estimated effort: about 1–2 working days of agent time, plus download time. Uses only the HF dataset, Polygon RPC (drpc free) and GitHub-published contract ABIs.

| Step | Work | Output |
|---|---|---|
| R1.1 | Download HF `trades` + `markets` (52 GB); validate daily counts against our on-chain samples and random tx spot-checks via RPC | Data-validation note |
| R1.2 | Data audit: duplicates and summary events, contract coverage (V1, V2, NegRisk V2, "V3"), neg-risk event structure, resolution coverage, wallet counts | Audit report with row counts |
| R1.3 | **H1 calibration** (below) | Calibration curves, fee-adjusted |
| R1.4 | **H2 skill persistence, H3 maker vs taker** | Persistence statistics; FDR-controlled wallet list |
| R1.5 | **H4 executed neg-risk arbitrage** 2022 → 2026 (replicate Saguillo; measure the effect of fees and V2) | Time series of arbitrage profit, count, size |
| R1.6 | **H6 ladder violations** from trade-derived prices | Frequency × magnitude × duration |
| R1.7 | **H7 wash-trade screen** (self-counterparty plus network method) | Wallet/fill flags (feeds R1.4) |
| R1.8 | **H5 impact reversal** | Event-study returns net of fees |

### 10.3 Phase R2: live data (only after G0)

Data accumulates over 2–4 weeks of calendar time; setup is hours.

- **Measure the unknowns first:**
  - the active token count;
  - book JSON size;
  - the WS subscription cap and message rate;
  - price-series construction (compare `/v2/prices-history` with trades).

  These replace the [A] assumptions in Report 3.
- **1-minute synchronized `POST /books` snapshots** for:
  - all legs of active neg-risk events;
  - the top ~2,000 tokens (conservative scenario: ~0.9 GB/day Parquet).
- **WS recorder** for neg-risk and ladder events, resyncing on reconnect.
- **Tests:** H4b (executable neg-risk arbitrage: frequency, depth, half-life, fee-adjusted) and H6b (executable ladder violations).

### 10.4 Phase R3 (conditional): cross-platform

Only if a lawful venue pair is available to you. Semantic contract matching (LLM-assisted plus human-validated), then a fee-, spread- and resolution-risk-adjusted gap study.

### 10.5 Hypotheses worth testing

| ID | Hypothesis | Test | Data | Success criterion (pre-register) |
|---|---|---|---|---|
| H1 | Polymarket prices show a favourite-longshot bias that survives taker fees in some categories | Binned calibration; logistic regression of the outcome on logit(price) by category and time-to-resolution; event-clustered SEs | HF trades + resolutions | Category-level miscalibration > fee at p, significant after FDR, stable across 2024/2025/2026 |
| H2 | A subset of wallets shows persistent market-relative edge | Rank on T1, test on T2; permutation null; BH-FDR; ≥ 30 independent events per wallet | HF trades + resolutions | T1 top decile beats T2 median edge at FDR 5% |
| H3 | Makers earn higher returns than takers (as on Kalshi) | Fee- and rebate-adjusted edge by role | HF (roles explicit) | Significant maker–taker gap |
| H4 | Executed neg-risk arbitrage profit fell after the 2026 fee expansion and V2 | Detect complete-set buys followed by merge/convert/redeem; aggregate per month | HF + chain lifecycle events | Structural break around 2026-03/04 |
| H4b | Executable neg-risk arbitrage still appears, net of fees, at tradable size | Synchronized books (R2) | Live books | Frequency × size × duration above a set threshold |
| H5 | Temporary price impact of large one-sided trades reverts within hours | Event study at 1 m / 1 h / 1 d horizons | HF trades | Reversal > spread + fees |
| H6 | Date and threshold ladder violations occur and persist long enough to trade | Monotonicity checks on trade-derived prices; duration | HF trades + markets | Violations > 2× fees lasting > 1 min |
| H7 | Wash-like flow is concentrated in identifiable wallets and categories | Self-trade + network scoring | HF wallets | Replicates the published ranges (1% median to ~25% of volume) |
| H8 | Informed flow is detectable before large repricings | Information Leakage Score; pre-move wallet entries | HF + chain | Out-of-sample lift over random wallets |
| H9 | Deadline ("by date") markets decay too slowly | Price vs time-to-deadline vs realized frequency | 3h prices / trades | Fee-adjusted edge |

### 10.6 Data worth collecting eventually (priority order)

1. **Incremental on-chain fills and lifecycle events.** Free, no Polymarket server, 576 RPC calls/day.
2. **Daily market-metadata snapshots** (Gamma, or the HF snapshot on each release). These remove look-ahead bias in categories and rules.
3. **Synchronized book snapshots** for neg-risk and ladder events (R2).
4. **WS stream** for the top markets (R2).
5. **Per-wallet PnL series** (`/v2/user-pnl`) for a watchlist of wallets that pass H2. Used for reconciliation, not discovery.

---

## Appendix A: Verification log (checked directly by the lead researcher)

| Claim | How verified | Result |
|---|---|---|
| Polymarket hosts unreachable from this network | DNS and curl (all hosts → 49.44.79.236, timeout); remote fetcher also failed | Confirmed |
| Data API v2: cursor-only paging, `limit` ≤ 1000, `start=1` full history, condition shape 3 yrs, global feed current + previous month | Read archived `data-api.polymarket.com/v2/openapi.json` (OpenAPI 0.1.0) verbatim | Confirmed |
| Price-history retention tiers and 15-day window cap | Same spec, verbatim | Confirmed |
| Rate limits incl. the Data v2 table | Wayback captures 2026-11-22 and 2026-12-07 of the rate-limits page, verbatim | Confirmed (the agent's v2 numbers came from an older capture and were corrected) |
| Fee formula and category table | Wayback capture 2026-12-15 of trading/fees, verbatim | Confirmed |
| Geoblock list (India not on it; US, UK, FR, DE close-only) | Wayback capture of api-reference/geoblock | Confirmed |
| V1 exchanges inactive; `0xe3333700…` carries ~89% of fills | `eth_getLogs` over 36 address-window samples via drpc | Confirmed |
| Event topics (OrderFilled `0xd543adfd`, OrdersMatched `0x174b3811`, FeeCharged `0x55bb3cad`) | Event signatures from contract source → keccak-256 | Confirmed |
| ~3.06 M OrderFilled/day; ~1.16 M matches/day | 12 × 100-block windows over 24 h | Confirmed (one-day sample; varies 2.1–4.3 M) |
| HF dataset size, rows, date range, license | HF API, file tree and manifest | Confirmed |
| Saguillo et al. "$40 million"; Qin & Yang "1.20 billion … $61 billion"; Dubach "30 billion events over 52 days" | arXiv abstract pages | Confirmed |
| Goldsky subgraph deprecated | Live GraphQL response | Confirmed |
| drpc free 100-block `eth_getLogs` cap; polygon-rpc.com now 403 | Agent probe (live) | Reported by agent, consistent with our own 100-block calls succeeding |

**Not verified:**
- Kalshi rate limits and fees (domain unreachable; snippets conflict).
- Polymarket US fees.
- Envio HyperSync free limits.
- Dune free-tier details beyond the docs.
- The Columbia wash-trading primary paper.
- The `negRisk` augmentation field names.
- WS subscription caps.
- Book payload sizes.

## Appendix B: Key sources

- Polymarket docs (via Wayback): `docs.polymarket.com/api-reference/rate-limits`, `/trading/fees`, `/api-reference/geoblock`, `/resources/onchain-position-data`, `/v2-migration`, `/changelog`, `/api-reference/data-api/*`. Data API v2 spec: `data-api.polymarket.com/v2/openapi.json`.
- Polymarket GitHub: `github.com/Polymarket/{py-sdk, ts-sdk, ctf-exchange-v2, polymarket-v2-external, neg-risk-ctf-adapter, uma-ctf-adapter, real-time-data-client, polymarket-us-python}`.
- Dataset: `huggingface.co/datasets/SII-WANGZJ/Polymarket_data` (release 2026-12-14).
- Pipelines: `github.com/warproxxx/poly_data` (HyperSync-based, GPL-3.0).
- Goldsky Feeds: `edge.goldsky.com/data/docs/`. Dune: `docs.dune.com/data-catalog/curated/prediction-markets/polymarket/market_trades`. Tardis: `docs.tardis.dev/historical-data-details/polymarket`.
- Papers: arXiv 2508.03474, 2603.03136, 2604.24366, 2606.04217, 2609.06005, 2612.08019, 2605.00493, 2601.01706, 2611.41626, 1606.02825, 1206.5252; CEPR DP 20631; Columbia press release 2025-11-07.
- India block: ThePrint; Bloomberg 2026-05-18; TechRadar (see `raw/04_crossplatform_fees.md`).

## Appendix C: Open questions carried forward

1. How `/v2/prices-history` is constructed (trade vs midpoint).
2. CLOB market-WS subscription cap and real message rate.
3. Active token count and typical book size (needed to firm up storage).
4. Neg-risk augmentation flags in Gamma and how outcome additions affect complete-set arbitrage.
5. What `pre-migration-orders` covers, and V1 metadata completeness in Gamma after V2.
6. Kalshi official rate limits, fee schedule PDF, and international (India) eligibility.
7. Whether Polymarket's PnL numbers (`/v2/user-pnl`) reconcile with chain-reconstructed PnL.
8. drpc and HyperSync free-tier fair-use limits for sustained incremental collection.

---

*End of Phase 0. No repository, application, client, schema, collector, dashboard or trading logic has been created. Awaiting explicit instruction before any engineering phase.*
