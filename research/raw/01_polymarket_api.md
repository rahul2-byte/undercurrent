# 01. Polymarket official data APIs: inventory (as of 2026-12-17)

Scope: research only, no implementation. Feasibility study input.

## Method and limits of this inventory

- Polymarket domains are DNS-blocked from this machine, so **no live API response was observed**. Every claim below is tagged:
  - **[DOC]** official documentation or official SDK/source, read from a GitHub raw file or an existing Wayback snapshot of docs.polymarket.com (snapshot date given).
  - **[OBS]** observed in a live response: none (0 items).
  - **[3P]** third-party claim: none used.
  - **[INF]** my inference.
- Wayback snapshots are not always the latest state. Each source row gives its capture date, and a later change would not appear here.
- Stale source: `Polymarket/agent-skills` (last push 2026-02-19) predates the April 2026 V2 cutover. Its market-data and websocket docs are used only where they agree with newer sources, and are marked as stale.
- WebSearch was not used (time budget); all facts come from GitHub and Wayback.
- Wayback CDX index of docs.polymarket.com: 23,588 capture rows, Jan to mid-Dec 2026 (last capture seen 2026-12-14). A full `llms.txt` / `llms-full.txt` capture was **not found** in CDX; the latest `llms.txt` capture (2026-12-14) returned 5,157 bytes and was not analysed further.

## Sources (URL, capture or fetch date)

| ID | Source | Date | Tag |
|---|---|---|---|
| S1 | https://docs.polymarket.com/api-reference/rate-limits | Wayback 2026-05-10 | DOC |
| S2 | https://docs.polymarket.com/api-reference/trading-rate-limits | Wayback 2026-08-05 (mentions warning mode from 2026-07-24) | DOC |
| S3 | https://docs.polymarket.com/api-reference/data-api/overview | Wayback 2026-10-01 | DOC |
| S4 | https://docs.polymarket.com/api-reference/data-api/migrating-from-v1 | Wayback 2026-09-18 | DOC |
| S5 | https://data-api.polymarket.com/v2/openapi.json (Data API v2 OpenAPI 0.1.0) | Wayback 2026-12-08 | DOC |
| S6 | https://docs.polymarket.com/api-reference/data-api-openapi.yaml (Data API v1) | Wayback 2026-05-10 | DOC |
| S7 | https://docs.polymarket.com/api-reference/markets/get-prices-history (CLOB) and clob-subset-openapi.yaml | Wayback 2026-05-10 | DOC |
| S8 | https://docs.polymarket.com/api-reference/markets/get-a-tokens-price-history | Wayback 2026-10-14 | DOC |
| S9 | https://docs.polymarket.com/api-reference/markets/list-markets-keyset-pagination and list-markets | Wayback 2026-05-10 | DOC |
| S10 | https://docs.polymarket.com/api-reference/events/list-events-keyset-pagination | Wayback 2026-05-10 | DOC |
| S11 | https://docs.polymarket.com/api-spec/gamma-openapi.yaml | Wayback 2026-04-08 | DOC |
| S12 | https://docs.polymarket.com/api-reference/feeds/list-trades | Wayback 2026-11-03 | DOC |
| S13 | v1 core pages: get-trades-for-a-user-or-markets, get-user-activity, get-current-positions-for-a-user, get-closed-positions-for-a-user, get-trader-leaderboard-rankings | Wayback 2026-05-10 | DOC |
| S14 | https://docs.polymarket.com/changelog (Predictions changelog) | Wayback 2026-10-08 | DOC |
| S15 | https://docs.polymarket.com/v2-migration (Migrating to CLOB V2) | Wayback 2026-12-01 | DOC |
| S16 | https://docs.polymarket.com/concepts/pusd | Wayback 2026-05-10 | DOC |
| S17 | https://docs.polymarket.com/trading/fees | Wayback 2026-12-01 | DOC |
| S18 | https://docs.polymarket.com/programs/maker-rebates | Wayback 2026-12-01 | DOC (not read in full) |
| S19 | https://docs.polymarket.com/api-reference/market-data/get-fee-rate | Wayback 2026-05-10 | DOC |
| S20 | https://docs.polymarket.com/api-reference/rebates/get-current-rebated-fees-for-a-maker | Wayback 2026-05-10 | DOC |
| S21 | https://docs.polymarket.com/api-reference/wss/market | Wayback 2026-03-31 | DOC |
| S22 | https://docs.polymarket.com/api-reference/wss/user | Wayback 2026-05-10 | DOC |
| S23 | https://docs.polymarket.com/api-reference/websockets/live-data-channel (PolyBolt, `wss://ws-live-v2.polymarket.com/ws`) | Wayback 2026-11-03 | DOC |
| S24 | https://docs.polymarket.com/market-data/realtime-data | Wayback 2026-12-01 | DOC |
| S25 | https://docs.polymarket.com/migrate/rtds-to-polybolt | Wayback 2026-11-03 | DOC |
| S26 | https://docs.polymarket.com/migrate/data-api-v1-to-v2 (fetched as migrating-from-v1 page; banner: v1 retires 2026-11-02) | Wayback 2026-09-18 | DOC |
| S27 | https://docs.polymarket.com/api-reference/get-fees (Perps fee schedule, not prediction markets) | Wayback 2026-07-21 | DOC |
| G1 | https://github.com/Polymarket/py-sdk (README, `src/polymarket/_internal/actions/data.py`, `environments.py`, `rate_limit.py`) | GitHub raw, fetched 2026-12-17; last push 2026-12-16 | DOC |
| G2 | https://github.com/Polymarket/ts-sdk (README, `packages/bindings/src/data/*.ts`) | GitHub raw, fetched 2026-12-17; last push 2026-12-16 | DOC |
| G3 | https://github.com/Polymarket/clob-client-v2 and py-clob-client-v2 (READMEs, `src/endpoints.ts`, `py_clob_client_v2/endpoints.py`) | GitHub raw, last push 2026-12-14. Both READMEs say **deprecated, migrate to the unified SDK** | DOC |
| G4 | https://github.com/Polymarket/real-time-data-client (README, legacy RTDS topics) | GitHub raw, last push 2026-10-09 | DOC |
| G5 | https://github.com/Polymarket/agent-skills (market-data.md, websocket.md) | GitHub raw, last push 2026-02-19. **Stale, pre-V2** | DOC (stale) |
| G6 | https://github.com/Polymarket/exchange-fee-module, ctf-exchange-v2 READMEs | GitHub raw, fetched 2026-12-17 | DOC (contract-level only) |
| G7 | https://github.com/Polymarket/polymarket-cli (README) | GitHub raw, fetched 2026-12-17 | DOC (CLI, pointers only) |

---

## 0. Key findings

1. **V2 cutover happened on 2026-04-28 (~11:00 UTC, ~1 hour downtime).** New CTF Exchange V2 and Neg Risk CTF Exchange V2 contracts; pUSD replaces USDC.e as collateral; V1 SDKs and V1-signed orders are no longer supported on production; **resting orders from before cutover were wiped** and had to be re-placed with V2 signing. L1/L2 API keys were not regenerated. [S14, S15, G3]
2. **Data API v2 is the live read API** at `https://data-api.polymarket.com/v2`. It replaced v1 routes; **v1 retires 2026-11-02** (`/v1/accounting/snapshot` has no v2 equivalent). [S3, S4, S14, S26]
3. **The official client SDKs changed.** `@polymarket/clob-client-v2` and `py-clob-client-v2` are marked deprecated. The current SDKs are `@polymarket/client` (TypeScript) and `polymarket-client` (Python). Data API v2 support starts in the SDK at 0.10.0 (Python and TypeScript). PolyBolt (new live-data socket) support starts in Python 0.11.0. [G2, G1, G3, S4, S25]
4. **Reference-price RTDS moved to PolyBolt** (`wss://ws-live-v2.polymarket.com/ws`). The legacy RTDS host (`wss://ws-live-data.polymarket.com`) is still used for the `activity` topic and for comments. [S23, S25, G4]
5. **Public market data needs no key.** Gamma, Data API v2 and the public CLOB reads are unauthenticated [DOC: S3 "No API key or authentication is required"; G1 `PublicClient()`]. Order placement, account data and the CLOB user WebSocket need L2 API credentials [G3, S22].
6. **Fees are taker-only on prediction markets** (formula and category table in S17). Makers pay zero and earn rebates. Fees are set at match time, not in the order.
7. **No historical order-book endpoint** was found in any source (see section 4).

---

## 1. Summary tables per API

Column legend: Pagination / Max page are as documented. "not found" means not found in any source read.

### 1a. Gamma API (`https://gamma-api.polymarket.com`)

| Endpoint | Data | Auth | Rate limit (documented) | Pagination | Max page | Historical depth | Restrictions | Source+date |
|---|---|---|---|---|---|---|---|---|
| `GET /markets` | Market list (offset form). Fields in section 2 | None [G1] | `/markets` 300 req/10s; `/markets`+`/events` listing 900 req/10s; General 4,000 req/10s | `offset` + `limit`; spec gives `offset` min 0, no documented max | `limit` no max in this spec | not found; `closed` boolean filter (default false) | `offset` unbounded in spec (not verified) | S1 (2026-05-10), S9 (2026-05-10) |
| `GET /markets/keyset` | Same market fields, keyset form | None | as above | `after_cursor` (opaque) from `next_cursor`; **`offset` rejected with 422** | `limit` max 1000, default 20 | not found | Filters: `closed` (bool, default false), `id`, `slug`, `clob_token_ids`, `condition_ids`, `question_ids`, `tag_id`, `related_tags`, `uma_resolution_status`, `volume_num_min/max`, `liquidity_num_min/max`, `start_date_min/max`, `end_date_min/max`, `sports_market_types`, `game_id`, `include_tag`; `order`, `ascending` | S9 (2026-05-10) |
| `GET /events` | Event list, with embedded markets, tags | None | `/events` 500 req/10s | `offset` + `limit` (non-keyset; no max in outline) | not verified | not found | none found | S1, G5 (stale) |
| `GET /events/keyset` | Event list, keyset form | None | `/events` 500 req/10s | `after_cursor`; `offset` rejected (422) | `limit` max **500** | not found | | S10 (2026-05-10) |
| `GET /events/{id}`, `/events/slug/{slug}`, `/events/{id}/tags` | Single event | None | as `/events` | n/a | n/a | n/a | | S11 (2026-04-08) |
| `GET /markets/{id}`, `/markets/slug/{slug}`, `/markets/{id}/tags`, `/markets/{id}/description` | Single market | None | `/markets` 300 req/10s | n/a | n/a | n/a | | S11 (2026-04-08) |
| `GET /tags`, `/tags/{id}`, `/tags/slug/{slug}`, related-tags routes | Tag metadata | None | `/tags` 200 req/10s | not verified | not verified | n/a | | S1, S11 |
| `GET /series`, `/series/{id}`, `/series-summary/...` | Series | None | General | n/a | n/a | n/a | | S11 |
| `GET /comments`, `/comments/{id}`, `/comments/user_address/{addr}` | Comments | None | `/comments` 200 req/10s | not verified | not verified | n/a | comments also on RTDS (`comments` topic) | S1, S11, S25 |
| `GET /public-profile`, `/profiles/user_address/{addr}` | Public profile | None | General | n/a | n/a | n/a | | S11 |
| `GET /public-search` | Search markets, events, profiles | None | `/public-search` 350 req/10s | n/a | not verified | n/a | | S1 |
| `GET /sports`, `/sports/market-types`, `/teams` | Sports metadata | None | General | n/a | n/a | n/a | | S11 |

### 1b. CLOB REST (`https://clob.polymarket.com`), public reads

| Endpoint | Data | Auth | Rate limit (documented) | Pagination | Max page | Historical depth | Restrictions | Source+date |
|---|---|---|---|---|---|---|---|---|
| `GET /book`, `POST /books` | Order book (bids, asks, tick size, min size, neg_risk) | None | `/book` 1,500 req/10s; `/books` 500 req/10s | n/a (snapshot) | 500 tokens per `/books` batch | **none (current snapshot only)** | | S1 (2026-05-10), G1, G2 |
| `GET /price`, `POST /prices` | Best bid/ask per side | None | `/price` 1,500 req/10s; `/prices` 500 req/10s | n/a | 500 per batch | none | | S1, G5 (stale) |
| `GET /midpoint`, `POST /midpoints` | Midpoint | None | 1,500 / 500 req/10s | n/a | 500 per batch | none | midpoint shown as last trade when spread > $0.10 per G5 (stale) | S1, G5 |
| `GET /spread`, `POST /spreads` | Spread | None | not listed in S1 | n/a | not verified | none | | G5 |
| `GET /last-trade-price`, `GET/POST /last-trades-prices` | Last trade price and side | None | not listed in S1 | n/a | not verified | none | | G5, G2 |
| `GET /tick-size` | Minimum tick size | None | Market tick size 200 req/10s | n/a | n/a | none | tick size can change (see WS `tick_size_change`) | S1, G3 |
| `GET /fee-rate?token_id=` | `base_fee` in bps for a token | None | not listed | n/a | n/a | none | 404 if not found | S19 (2026-05-10) |
| `GET /prices-history` | Price points `{t,p}` for one token (param `market` = token/asset ID); see section 2 | None | `/prices-history` 1,000 req/10s | none documented (single response) | not documented | interval presets; **depth not documented on this page** (see Data v2) | `fidelity` minutes, default 1 | S7 (2026-05-10) |
| `GET /rebates/current` | Maker rebated fees by condition and asset for a maker, on a given date | None ("does not require auth") | not listed | n/a | n/a | not verified | | S20 (2026-05-10) |
| `GET /time`, `GET /ok` | Server time, health | None | `/ok` 100 req/10s | n/a | n/a | n/a | | S1, G3 |
| `GET /data/trades` (and `/trades` in older docs) | **Authenticated** trade history for the API key's account | **L2 HMAC** (`/data/trades`) [G3: L2 needed for "account data"] | `/data/trades` 500 req/10s; `/trades`,`/orders`,`/notifications`,`/order` 900 req/10s | not verified in read sources | not verified | not verified | **Not public** | S1, G3 |
| `GET /data/orders`, `/data/order/{id}`, `/data/pre-migration-orders` | Own open orders; pre-migration (V1) orders | L2 | `/data/orders` 500 req/10s | not verified | not verified | `pre-migration-orders` exists (suggests pre-cutover orders are queryable) [INF] | | G3 (endpoints.ts) |
| `GET /rewards/...`, `GET /balance-allowance`, `/notifications`, `/auth/*` | Rewards, balances, notifications, API keys | L2 (API key endpoints: 100 req/10s) | per S1 | n/a | n/a | n/a | | S1, G3 |
| `GET /markets`, `/simplified-markets`, `/sampling-markets`, `/clob-markets/{condition}`, `/markets-by-token/{token}` | CLOB market metadata | None | "Market tick size" / general 9,000 req/10s | not verified | not verified | not found | | G3 (endpoints.ts), S9 |
| `GET /markets/live-activity/{...}` | Live trade events for a market | None | not listed | n/a | n/a | n/a | | G3 |
| Historical order book | **not found** in any source | | | | | **not found** | | Checked: CLOB OpenAPI subset (S7), endpoint list (G3), Data v2 spec (S5), CDX index |

### 1c. Data API v2 (`https://data-api.polymarket.com/v2`)

Common to all v2 routes [S3, S5]: **no API key**; responses wrap the payload in `data`; paginated routes add `pagination {limit, offset, has_more, next_cursor}`; `offset` is display-only; a documented miss is `data: null` or `[]`; `429` with `Retry-After` on heavy load; errors are `400 {"error": ...}`. Identifiers: `condition` (alias `condition_id`, `conditionId`; up to 20 distinct values where lists are allowed), `event_id`, `market_id`, `token_id`. Amounts in `_usdc`; `outcome_index: 999` = unlabelled; null = unavailable, not zero.

| Endpoint | Data | Auth | Rate limit (documented) | Pagination | Max page | Historical depth | Restrictions | Source+date |
|---|---|---|---|---|---|---|---|---|
| `GET /v2/trades` | Fills for a `user`, `condition`, `event_id`, or global feed | None | v1 `/trades` 200 req/10s (IP-based; v2 rate table not separate) | **cursor only** (`cursor`) | `limit` 1000 | Omitted `start` floors to **3 years back**; `start=1` = full history [S5] | `taker_only` default true; `filter_type` default TOKENS; `side`; re-send filters on every page | S5 (2026-12-08), S3 |
| `GET /v2/activity` | Account activity: trades, redemptions, merges, etc. | None | v1 general 1,000 req/10s | cursor | `limit` 1000 | omitted `start` floors to **3 years back** | `type`, `side`, `sort_by`, `sort_direction`, `exclude_deposits_withdrawals` | S5, S3 |
| `GET /v2/activity/combos` | Combo activity | None | general | cursor | 1000 | as above | `condition` | S5 |
| `GET /v2/positions` | Positions across lifecycle: `OPEN`, `REDEEMABLE`, `REDEEMABLE_LOST`, `MERGEABLE`, `CLOSED` | None | v1 `/positions` 150 req/10s; `/closed-positions` 150 req/10s (folded into v2) | cursor; cursor binds the query | 1000 | `start`/`end` on `last_event_at`; unbounded by default | `REDEEMABLE_LOST` needs `user`; `include_archived` | S4, S5, S1 |
| `GET /v2/positions/combos` | Combo positions | None | general | cursor | 1000 | | `status`, `sort_by` | S5 |
| `GET /v2/positions/snapshot` | Position snapshot at a `date` | None | not listed | cursor | 1000 | **not verified** | returns `summary` | S5 |
| `GET /v2/value` | Portfolio value for a `user` (optionally filtered by `condition`) | None | general | none | n/a | current | | S5, S4 |
| `GET /v2/user-stats` | `all_time_pnl`, `biggest_win`, `join_date`, `trades`, `views` | None | general | none | n/a | lifetime | `data: null` for unknown users | S5, S4 |
| `GET /v2/user-pnl` | Cumulative PnL series per point | None | v1 "User PNL API" 200 req/10s (S1, v1 era) | none (single series) | points per `fidelity` | not stated | `interval` max, all, 1m, 1w, 1d, 12h, 6h (default 1d); `fidelity` 1d, 18h, 12h, 3h, 1h (default 1h) | S5, S1 |
| `GET /v2/user-volume` | `trade_count`, `volume`, `volume_usdc` for a user | None | general | none | n/a | `start`/`end` | | S5 |
| `GET /v2/approvals` | Wallet approvals and contracts | None | general | none | n/a | current | | S5, S4 |
| `GET /v2/holders` | Top holders per outcome token of a `condition` | None | v1 `/holders` general | cursor (`limit`,`offset` window encoded in cursor) | 1000; **100 when `include_pnl=true`** | current | `min_balance`; `include_pnl` adds `avg_price`, `entry_cost_usdc`, `current_price`, `current_value`, `realized_pnl`, `unrealized_pnl`, `total_pnl` (one condition only) | S5 |
| `GET /v2/oi` | Open interest per `condition` | None | general | none | n/a | current | | S5, S3 |
| `GET /v2/live-volume` | Live volume for an `event_id` | None | general | none | n/a | current | | S5 |
| `GET /v2/prices-history` | Price points for one `token_id` (see section 2) | None | general (v1 CLOB `/prices-history` 1,000 req/10s is separate) | cursor (`next_cursor`) | `limit` 10,000 | **back to 2022-11-18 at 3h and 12h grain**; 1-minute at least 7 days; 5-minute at least 60 days; 30-minute at least 90 days (floors) [S8] | explicit `start`/`end` window max **15 days**; `start=0` rejected | S8 (2026-10-14), S5 |
| `GET /v2/resolutions` | Resolution state per `condition`, `question_id` or `event_id`: status, payouts, UMA proposal/dispute data, `resolved_at` | None | general | none | n/a | current | answers cached 5 s while live, up to 10 min once resolved | S5, S14 |
| `GET /v2/tokens` | Token lookup: `token_id` (up to 50 per call) or `condition` (up to 10): `condition_id`, `outcome`, `opposite_token_id`, `module`, `resolved`, `final_price`, `event_slug`, `market_slug` | None | general | none | 50 token IDs per call | current | `module` = `v1_ctf` for classic CTF markets | S14, S5 |
| `GET /v2/leaderboard` | Trader boards: `PNL` or `VOLUME`; `time_period` day (default), week, month, all; `category` | None | general | cursor | 1000 | window only; not a full history | returns `rank`, `user_id`, `user_name`, `pnl`, `volume`, `verified`, `x_username` | S5, S13 |
| `GET /v2/biggest-winners` | Largest resolved wins (`pnl`, `final_value`, `initial_value`, `resolved_at`) | None | general | cursor | 1000 | | `time_period`, `category` | S5, S4 |
| `GET /v2/builders/leaderboard`, `GET /v2/builders/volume` | Builder rankings; volume time series | None | general | cursor / none | 1000; `interval`/`limit` max 90 for volume | | | S5 |
| `GET /v2/status` | Data freshness: `ingestion`, `serving`, `age_seconds` | None | general | n/a | n/a | n/a | use to check lag | S5 |
| `GET /v2/openapi.json` | Machine-readable spec (Data API v2) | None | | | | | | S5 (2026-12-08) |

### 1d. Data API v1 (legacy, retires 2026-11-02)

| Endpoint | Data | Auth | Rate limit | Pagination | Max page / offset | Source+date |
|---|---|---|---|---|---|---|
| `GET /trades` | Trades for user or markets (camelCase fields) | None | 200 req/10s | `limit` + `offset` | `limit` 10,000 max in spec; **`offset` max 10,000** (S4) | S6 (2026-05-10), S4 |
| `GET /positions`, `/closed-positions`, `/value`, `/holders`, `/oi`, `/live-volume`, `/activity`, `/traded`, `/v1/leaderboard`, `/v1/builders/*` | v1 equivalents of the v2 routes above | None | per S1 | `limit` + `offset` | offset capped at 10,000 (S4) | S6, S4 |
| `GET /v1/accounting/snapshot` | ZIP of CSVs | None | | | | **no v2 equivalent; keep on v1 after 2026-11-02 retirement** [S4, S26] |

### 1e. WebSocket channels

| Channel | Endpoint | Auth | Subscribe | Events | Heartbeat | Limits (documented) | Source+date |
|---|---|---|---|---|---|---|---|
| CLOB Market | `wss://ws-subscriptions-clob.polymarket.com/ws/market` | None | `{"assets_ids":[token IDs], "type":"market", "custom_feature_enabled": true}`; dynamic `subscribe`/`unsubscribe` op supported | `book`, `price_change` (with `fee_rate_bps`), `last_trade_price` (with `fee_rate_bps`), `tick_size_change`, `best_bid_ask`, `new_market`, `market_resolved` (last three need `custom_feature_enabled`) | client sends text `PING` every **10 s**; server replies `PONG` | **subscription cap not found** | S21 (2026-03-31), G5 (stale) |
| CLOB User | `wss://ws-subscriptions-clob.polymarket.com/ws/user` | **CLOB L2 API credentials** in the subscribe message (`auth`) | `{"auth":{apiKey,secret,passphrase}, "markets":[condition IDs] (optional), "type":"user"}` | `trade` (MATCHED, MINED, CONFIRMED, RETRYING, FAILED; carries `fee_rate_bps`), `order` (PLACEMENT, UPDATE, CANCELLATION) | `PING` every **10 s** | not found | S22 (2026-05-10) |
| Sports | `wss://sports-api.polymarket.com/ws` | None | none needed | `sport_result` etc. | server sends `ping` every 5 s; client replies `pong` within 10 s | not found | S24 |
| PolyBolt Live Data (RTDS replacement) | `wss://ws-live-v2.polymarket.com/ws` | Public: `price.polymarket`. Gated (CLOB API creds, Access Token or web-app ticket): `price.crypto`, `price.equity`, `price.crypto.twap`, `price.equity.twap` | `{"op":"subscribe","subscriptions":[{channel, filter}]}`; `auth` op; `ping` op optional | envelopes per channel; snapshot on every subscribe; dense per-channel `seq`; `source` (chainlink/pyth) | server WebSocket ping every **25 s**; two missed pongs close **4002** | **64 active (channel, filter) subscriptions per connection; 20 subscribe/unsubscribe frames per second; 64 KB per frame; 8 auth attempts**; close 4001 auth failed, 4003 unengaged after 120 s, 1008 token expired | S23 (2026-11-03), S25 |
| Legacy RTDS | `wss://ws-live-data.polymarket.com` (per migration page) | Comments and activity: not stated in read sources; reference prices require auth per S25 | `{"action":"subscribe","subscriptions":[{"topic","type", filters}]}` | topics: `activity` (`trades`, `orders_matched`), `comments` (`comment_created`, `reaction_*` etc.), `crypto_prices`, `crypto_prices_chainlink`, `equity_prices` (the last three are legacy, mapped to PolyBolt) | text `PING` every **5 s** | not found | G4 (2026-10-09), S25 |

### 1f. Other endpoints mentioned

- Relayer `POST /submit` (25 req/1 min, S1; submit now returns `{transactionID, state}` only; poll `/transaction` for the hash [S14]). Not a data API.
- Geographic restrictions page exists (`api-reference/geoblock`), not read in full.
- Perps REST and WebSocket (`api.perpetuals.polymarket.com`, `wss://ws.perpetuals.polymarket.com/v1/ws`) are a separate product (S27, `perps-openapi.json`), out of scope.
- Combos (`combos-rfq-api`), Bridge API (`bridge-api-openapi.yaml`), and Predictions API are other products; not analysed.

---

## 2. Answers to the seven questions

### Q1. Market and event discovery

- **Can you list all markets including closed/resolved?** Gamma `/markets` and `/events` accept `closed` (boolean; default false in the keyset spec) [S9]; `order` and `ascending` are documented on both forms. `active` appears on the non-keyset list [S9, S11]. The `archived` filter was not confirmed as a Gamma parameter; `archived` is a market field. Passing `closed=true` should return closed markets [INF, from parameter semantics; not observed]. I did not verify a full listing of all historical markets. Gamma `closed` markets also carry `closedTime`.
- **Max offset on /markets or /events?** The non-keyset `offset` has `minimum: 0` and no documented maximum in the spec [S9, S11]. The **keyset** variants are the documented path for deep listing: `GET /markets/keyset` (limit ≤ 1000, default 20) and `GET /events/keyset` (limit ≤ 500). Both reject `offset` with 422 and use `after_cursor` from `next_cursor` [S9, S10]. Keyset pagination exists: **yes**.
- **Fields (Gamma market object, schema in S9, 2026-05-10):** `id`, `question`, `conditionId`, `slug`, `resolutionSource`, `endDate`, `startDate`, `category`, `description`, `outcomes`, `outcomePrices`, `clobTokenIds`, `volume`, `volumeNum`, `volume24hr`, `volume1wk`, `volume1mo`, `volume1yr`, `liquidity`, `liquidityNum`, `active`, `closed`, `closedTime`, `archived`, `createdAt`, `updatedAt`, `questionID`, `umaResolutionStatus`, `umaEndDate`, `enableOrderBook`, `orderPriceMinTickSize`, `orderMinSize`, `negRisk` (on event), `events`, `tags`, `categories`, `bestBid`, `bestAsk`, `lastTradePrice`, `makerBaseFee`, `takerBaseFee`, `feesEnabled`, `groupItemTitle`, `automaticallyResolved`, `acceptingOrders`.
- **Event ID:** on Gamma market objects (`events` array) and event objects (`id`) [S9].
- **Token IDs:** `clobTokenIds` on the Gamma market; Data API v2 `GET /v2/tokens` resolves up to 50 token IDs per call or lists tokens of up to 10 conditions, with `opposite_token_id`, `resolved`, `final_price` [S14, S5].
- **Category/tags:** `category` on markets, `tags`/`categories` arrays, tag endpoints `/tags`, `/events/{id}/tags`, `/markets/{id}/tags` [S11]. Data API v2 `leaderboard` filters by Gamma category [S5].
- **Resolution outcome:** Gamma `outcomes` and `outcomePrices` (resolved markets show final prices, [INF]), plus `umaResolutionStatus`. Authoritative: Data API v2 `GET /v2/resolutions` (`status`, `payouts`, `resolved_at`, `uma` proposal and dispute data, `expected_settlement_time`) [S5, S14].
- **Rules/description:** Gamma `description`, `resolutionSource`, and `GET /markets/{id}/description` [S11]. Clarifications endpoint: `list-market-clarifications` (page exists, not read).
- **Start/end/closed timestamps:** `startDate`, `endDate`, `closedTime`, `createdAt`, and `umaEndDate` on Gamma [S9].
- **Volume and liquidity:** `volume`, `volumeNum`, `volume24hr`/`1wk`/`1mo`/`1yr`, `liquidity`, `liquidityNum` on Gamma; `GET /v2/live-volume` (per event) and `/v2/oi` (per condition) [S9, S5].

### Q2. Price history

- **CLOB `GET /prices-history`** (S7, 2026-05-10): query `market` (required; the token/asset ID), `startTs`, `endTs` (both floats, unix seconds), `interval` in {`max`, `all`, `1m`, `1w`, `1d`, `6h`, `1h`}, `fidelity` (minutes; default 1). Response `{"history": [{"t": uint32, "p": float}]}`. Rate limit 1,000 req/10s [S1].
  - Depth, data source (trade-derived vs midpoint), and treatment of resolved markets are **not documented** on the CLOB page.
- **Data API v2 `GET /v2/prices-history`** (S8, S5, 2026-10-14 / 2026-12-08): query `token_id` (required), exactly one of `interval` (`max`/`all`/`1m`/`1w`/`1d`/`6h`/`1h`), `start` (with optional `end`, max 15 days), or `as_of`; `bucket_seconds` (60 to 86,400 depending on interval; grain-aligned 300, 1800, 10800, 43200 recommended); `limit` ≤ 10,000; `cursor`. Points are `{timestamp, price, resolution_seconds}`, oldest first, ending with a **terminal point** (latest observation inside the window; can be off-grid).
  - **Depth:** `interval=max` serves the market's whole life, back to 2022 for the oldest markets, at 12-hour buckets by default. 3-hour and 12-hour series are **permanent, back to 2022-11-18**. Fine grains are windowed with minimums: 1-minute ≥ 7 days; 5-minute ≥ 60 days; 30-minute ≥ 90 days (floors; "data expires in multi-day chunks") [S8].
  - **Resolved markets:** a resolved token's series ends with a **settlement point** (on-chain payout 0, 1, or fractional) at `resolution_seconds` 0, placed one bucket after the last row, and only on the last page after settlement [S8].
  - **Documented gaps:** a window requested at a grain whose retention has expired returns an **empty page** when `bucket_seconds` is sent explicitly (no silent substitution) [S8]. Omitting `bucket_seconds` lets the server choose the grain. Data granularity for closed markets: the coarse tiers are permanent; fine tiers expire. The text does not say that closed markets are coarsened beyond this.
  - **Trade-derived or midpoint:** **not stated** in any source read.
- Data API v1 and the agent-skills examples (`interval`, `fidelity`) are older descriptions [G5, stale].

### Q3. Trades

- **Data API v2 `GET /v2/trades`** (S5, S12, 2026-12-08 / 2026-11-03): params `user`, `condition` (≤ 20 distinct), `event_id`, `side` (BUY/SELL), `taker_only` (default **true**: each fill served once, on its taker side; `false` includes maker rows), `filter_type` (CASH or TOKENS, default TOKENS) with `filter_amount`, `start`/`end` (epoch seconds on `block_timestamp`; omitted or 0 floors to **three years back**; `start=1` requests full history; `end` default now+1 day; `start`/`end` honored on the `user` shape only), `limit` (first page only, max **1000**), `cursor` (only pagination; no offset).
  - Fields (`Trade` schema, S5): `proxy_wallet`, `side`, `size`, `price`, `timestamp`, `transaction_hash`, `condition_id`, `token_id`, `outcome`, `outcome_index`, `title`, `slug`, `event_slug`, `icon`, `name`, `pseudonym`, `bio`, `profile_image`. **No fee field in the v2 trade row.** `condition`-keyed trades for global feed: as in S12.
- **Data API v1 `GET /trades`** (S6, 2026-05-10): `limit` max 10,000, `offset` max 10,000, `takerOnly` default true, `filterType` (CASH/TOKENS) requires `filterAmount`, `market` (comma-separated condition IDs), `eventId`, `user`, `side`. Fields camelCase (`proxyWallet`, `conditionId`) [S4].
- **Max offset / historical cap:** v1 offset stops at 10,000 [S4]. v2 has no offset; the default 3-year floor applies unless `start=1` [S5].
- **CLOB `GET /data/trades`:** **authenticated (L2)** account trade history [G3, S1]. Not a public trade feed.
- **`/activity`:** Data API v2 `GET /v2/activity` (`user` required; `type`, `condition`, `event_id`, `side`, `sort_by`, `sort_direction`, `start`/`end`, `exclude_deposits_withdrawals`; `limit` max 1000; 3-year default floor). Activity row fields (S5): `proxy_wallet`, `type`, `side`, `size`, `usdc_size`, `price`, `outcome`, `outcome_index`, `condition_id`, `token_id`, `transaction_hash`, `timestamp`, `is_combo`, `title`, `slug`, `event_slug`. Rate limit: general 1,000 req/10s (v1 table) [S1].

### Q4. Order book, prices, WebSocket

- **REST (all public, no key):** `GET /book` (token_id), `POST /books` (≤ 500 tokens), `GET /price` (token_id, side), `POST /prices`, `GET/POST /midpoint(s)`, `GET/POST /spread(s)`, `GET /last-trade-price(s)`, `GET /tick-size`, `GET /fee-rate` [S1, S7, S19, G3, G5]. Rate limits in section 1b.
  - **Historical order book:** not found. `/book` returns the current book only. Data API v2 has no order book route [S5].
  - Tick size and fee rate also come from the market object (`orderPriceMinTickSize`, `makerBaseFee`, `takerBaseFee`) [S9].
- **WebSocket CLOB Market** (S21, 2026-03-31): subscribe with `assets_ids` (token IDs), `type: "market"`, `custom_feature_enabled: true` to receive `best_bid_ask`, `new_market`, `market_resolved`. Dynamic subscribe/unsubscribe supported. Event types: `book` (full snapshot on subscribe and after trades), `price_change` (levels; `size` "0" = removed), `last_trade_price` (includes `fee_rate_bps`), `tick_size_change`, `best_bid_ask`, `new_market`, `market_resolved` [S21, G5]. Heartbeat: client sends `PING` every 10 s, server answers `PONG` [S21].
  - Subscription cap: **not found**.
- **WebSocket CLOB User** (S22, 2026-05-10): auth object `{apiKey, secret, passphrase}` in the subscribe message; optional `markets` (condition IDs). Events: `trade` (statuses MATCHED, MINED, CONFIRMED, RETRYING, FAILED; `fee_rate_bps`; `maker_orders`) and `order` (PLACEMENT, UPDATE, CANCELLATION). Heartbeat `PING` every 10 s [S22].
- **Live Data (PolyBolt)** and **Sports** and **legacy RTDS**: see section 1e (S23, S24, S25, G4).

### Q5. Traders: positions, PnL, leaderboards

- **Positions:** `GET /v2/positions?user=` (S5, S4). Statuses OPEN (default), REDEEMABLE, REDEEMABLE_LOST (user required), MERGEABLE, CLOSED. Sorts: CURRENT_VALUE, PRICE, AVG_PRICE, TOKENS, UNREALIZED_PNL, REALIZED_PNL, TOTAL_PNL, TIMESTAMP. Filters: `condition`, `event_id`, `title`, `filter_type`/`filter_amount`, `include_archived`, `start`/`end` on `last_event_at`. Max 1000 per page, cursor only.
  - Row fields (`Position`, S5): `proxy_wallet`, `condition_id`, `token_id`, `outcome`, `title`, `status`, `current_size`, `total_size`, `avg_price`, `current_price`, `current_value`, `entry_cost_usdc`, `entry_fees_usdc`, `total_cost_usdc`, `realized_pnl`, `unrealized_pnl`, `total_pnl`, `percent_pnl`, `percent_realized_pnl`, `redeemable`, `mergeable`, `negative_risk`, `opposite_token_id`, `first_entry_at`, `last_event_at`, `end_date`, `event_slug`, `archived`.
  - v1 `/positions`, `/closed-positions`, `/v1/market-positions` (150 req/10s) are folded into v2 [S4].
- **Portfolio value:** `GET /v2/value?user=` → `{proxy_wallet, value}` [S5].
- **PnL:** `GET /v2/user-pnl?user=` gives a cumulative series. Point fields include `realized_pnl`, `unrealized_pnl`, `economic_pnl`, `trade_pnl`, `position_pnl`, `realized_market_pnl`, `realized_combo_pnl`, `realized_lp_pnl`, `settled_pnl`, `fees_paid`, `fees_refunded`, `maker_rebate`, `taker_rebate`, `reward_income`, `volume`, `volume_usdc`, `trade_count`, `deposits`, `withdrawals`, `cashflow_net` (S5). Note: the spec says the final point equals `/v2/user-stats` `all_time_pnl` when the user owns several wallets [S5]. **`cashPnl` and `percentPnl` as named in v1-era docs: not found in v2.** Position-level `percent_pnl` exists.
- **Profile stats:** `GET /v2/user-stats?user=` → `all_time_pnl`, `biggest_win`, `join_date`, `trades`, `views` (S5).
- **Volume:** `GET /v2/user-volume?user=&start=&end=` → `trade_count`, `volume`, `volume_usdc` (S5).
- **Leaderboard:** `GET /v2/leaderboard` (`sort_by` PNL default or VOLUME; `time_period` day default, week, month, all; `category` default overall; `combos` synthetic category for PNL) → `rank`, `user_id`, `user_name`, `pnl`, `volume`, `verified`, `x_username` (S5, S13). Biggest winners: `/v2/biggest-winners` (S5).
- **Holders:** `GET /v2/holders?condition=` (≤ 1000 rows per token; 100 with `include_pnl`) with per-holder economics when `include_pnl=true` (one condition only) [S5].
- **Activity:** section Q3.

### Q6. Fees

- **Model (prediction markets):** taker-only. Formula: `fee = C × feeRate × p × (1 − p)`, where C = shares and p = price. Makers pay **zero** fees [S17].
- **Category feeRate (taker / maker):** Crypto BTC 5m and 15m up/down 0.05; other crypto 0.01; Sports (incl. NFL, college football) 0.05; Finance 0.05; Tech 0.05; Politics, elections 0.05; Politics excl. elections and geopolitics 0.01; Economics 0.01; Culture 0.01; Weather 0.01; Mentions 0.01; **Geopolitics 0 (fee-free)**; Combos 0.05 (regardless of leg categories); Other/General 0.05. Maker fee rate 0 everywhere [S17].
- **Maker rebates:** rebates fund from taker fees; "Maker rebates depend on your maker tier"; combos and fee-free trades earn no rebate [S17]. Per-market rebate calculation and a Taker Rebate Program also exist [S14, S17]. Rebate tiers and percentages: see S18 (not read in full). Changelog: sports maker rebate decreased from 25% to 15% of collected taker fees; sports taker fee coefficient rose from 0.03 to 0.05 (dates per S14 entries; exact date not extracted) [S14].
- **Expansion:** taker fees and maker rebates extended to all crypto markets including 1H, 4H, daily, weekly from **2026-03-06** (new markets after that date) [S14].
- **Fee rate per token:** `GET /fee-rate?token_id=` → `{"base_fee": <bps>}`; 404 if not found [S19]. Market object `makerBaseFee`, `takerBaseFee` [S9].
- **Where fees appear in data:** WebSocket `last_trade_price` and `price_change` (`fee_rate_bps`), user `trade` (`fee_rate_bps`) [S21, S22]. **Data API v2 trade and activity rows have no fee field**; positions have `entry_fees_usdc` and user-pnl has `fees_paid` / `fees_refunded` [S5].
- **Order-level:** V2 removed `feeRateBps` from the order struct; fees are set at match time [S14, S15]. Exchange-level: `FeeModule` proxies `matchOrders`, refunds over-charged fees, and has a configurable max fee rate (default 500 bps = 5%) [G6].
- **Perps fee schedule** (`GET /v1/info/fees`, S27): different product, not prediction markets.

### Q7. V2 migration

- **What changed (cutover 2026-04-28, ~11:00 UTC, ~1 h downtime) [S14, S15]:**
  - New Exchange contracts: CTF Exchange V2 and Neg Risk CTF Exchange V2. Exchange domain version `"1"` → `"2"` (ClobAuth stays `"1"`) [S14].
  - **pUSD** (Polymarket USD) replaces USDC.e as collateral. ERC-20, Polygon, 6 decimals, backed by USDC with onchain enforcement; wrap via `CollateralOnramp`, unwrap via `CollateralOfframp` [S16].
  - Order struct: `nonce`, `feeRateBps`, `taker` removed; `timestamp` (ms), `metadata`, `builder` added. Fees set at match time. Builder attribution through `builderCode` (bytes32) on each order; `builder-signing-sdk` no longer needed for orders [S14, S15].
  - Neg Risk adapter for pUSD actions: `0xadA2005600Dec949baf300f4C6120000bDB6eAab`. Old adapter relayer calls retired after **2026-07-17 00:00 UTC** [S14].
  - CLOB host `https://clob.polymarket.com` now serves V2 (pre-cutover testing used `clob-v2.polymarket.com`) [S14].
  - API keys: L1/L2 auth identical; existing keys still work [S15].
  - Open orders from before cutover were wiped; must be re-placed with V2 signing [S14, S15].
- **Data API v2 (2026-to-date):** v2 is live at `data-api.polymarket.com/v2`. v1 retires **2026-11-02**. Field casing changes from camelCase to snake_case on v2 (request params accept both). Pagination changes to cursors only. Empty results are `null` or `[]`, not errors [S3, S4, S14]. "Data API v2 is unrelated to CLOB V2" [S4].
- **Legacy RTDS:** reference prices move to PolyBolt; `comments` stays on RTDS; `activity` stays on RTDS ("It has no PolyBolt channel") [S25]. Legacy RTDS retirement date: **not found**.
- **SDKs:** `@polymarket/client` (TS) and `polymarket-client` (Python) are the unified SDKs, covering CLOB, Gamma and Data API. Data API v2 from 0.10.0; PolyBolt from Python 0.11.0 [S25, G2, G1, S4].
- **Pre-V2 history availability:**
  - Data API v2 `/v2/trades`, `/v2/activity`, `/v2/positions` serve wallet history back at least 3 years by default (floor) and full history with `start=1` [S5]. Whether that includes pre-V2 (pre-April-2026) on-chain rows is **not stated**, but the feed is built from on-chain events [INF].
  - `GET /v2/prices-history` covers 2022-11-18 onward at 3h and 12h grain, regardless of V2 [S8].
  - CLOB: wiped open orders are gone. A `GET /data/pre-migration-orders` route exists in the SDK endpoint list [G3], which suggests pre-cutover orders are still queryable, but no docs were read on it. Treat as unverified.
  - Gamma and CLOB market metadata for pre-V2 markets: not verified.

---

## 3. Authentication summary

| Surface | Read auth | Source |
|---|---|---|
| Gamma API | None | [G1] PublicClient, [S11] no security |
| CLOB public reads (book, price, midpoint, spread, tick size, fee rate, prices-history, rebates/current) | None | [S7], [S20], [G3] |
| CLOB account reads (`/data/trades`, `/data/orders`, balances, notifications, rewards) | **L2 HMAC** (API key, secret, passphrase), derived from wallet signature (L1) | [G3] "L2 required for order placement, cancellation, and account data" |
| CLOB User WebSocket | **L2** credentials in subscribe message | [S22] |
| CLOB Market WebSocket | None | [S21] |
| Data API v2 (all routes) | None | [S3], [S5] |
| PolyBolt live data | `price.polymarket` public; `price.crypto`, `price.equity`, `price.crypto.twap` gated (CLOB API creds, Access Token, or web-app ticket) | [S23] |
| Legacy RTDS | Comments and activity: not stated; reference prices require auth | [S25] |

## 4. Rate-limit summary (documented, quoted from S1 unless noted)

- Cloudflare IP-based (S1, 2026-05-10): General 15,000 req/10s; `/ok` 100 req/10s.
- Gamma: General 4,000 req/10s; `/events` 500; `/markets` 300; listing `/markets`+`/events` 900; `/comments` 200; `/tags` 200; `/public-search` 350.
- Data API (v1 table, S1): General 1,000 req/10s; `/trades` 200; `/positions` 150; `/closed-positions` 150; `/ok` 100. Data API v2 uses the same IP-based limits ("listed on the Rate Limits page", S3). A separate v2 per-route table was **not found**.
- CLOB (S1): General 9,000 req/10s; balance allowance GET 200, UPDATE 50; `/book` 1,500; `/books` 500; `/price` 1,500; `/prices` 500; `/midpoint` 1,500; `/midpoints` 500; `/prices-history` 1,000; market tick size 200; `/trades`,`/orders`,`/notifications`,`/order` 900; `/data/orders` 500; `/data/trades` 500; `/notifications` 125; API key endpoints 100.
- CLOB trading (S2, S1): burst and sustained for `POST /order` 3,500/10s and 36,000/10min; `DELETE /order` 3,000/10s and 30,000/10min; `POST /orders` 1,000/10s and 15,000/10min; `DELETE /orders` same; `DELETE /cancel-all` 250/10s and 6,000/10min; `DELETE /cancel-market-orders` 1,000/10s and 1,500/10min.
- **Per-signer token buckets (S2, dated 2026-08-05 snapshot):** tiers Standard, Copper ($30k+ 30-day volume), Bronze ($50k+), Silver ($100k+), Gold ($500k+), Platinum ($2.5M+), Diamond ($5M+), Elite ($10M+). Standard order rate 40 tokens/s, burst 60; cancel rate 80 tokens/s, burst 120. Elite order rate 600/s, burst 900; cancel 1,200/s, burst 1,800. **Warning mode began 2026-07-24 for two weeks**; live enforcement date to be announced (not in S2).
- Relayer `/submit` 25 req/1 min; User PNL API 200 req/10s (S1, v1 era).
- Enforcement: Cloudflare throttles (queues) rather than rejecting; 429 with `Retry-After` is documented for the trading buckets (S2) and for v2 heavy load (S3).

## 5. Gaps and things not verified

1. **No live response observed.** Field names and types come from specs and snapshots. Confirm against a live response when the network allows.
2. **Trade-derived vs midpoint** for `/prices-history` (CLOB and Data v2) not stated.
3. **CLOB pagination** for `/markets`, `/trades` (`/data/trades`), `/orders`: `next_cursor` behavior and max page not read.
4. **Data API v2 per-route rate limits** not separately documented; only the v1 table and "IP-based" wording found.
5. **Spread, last-trade-price, tick-size and fee-rate rate limits** in CLOB: not listed in S1 except tick size 200.
6. **Gamma `/markets` offset max** and **`/events` (non-keyset) offset max**: not documented in read sources.
7. **Subscription cap on the CLOB Market and User WebSocket:** not found.
8. **Legacy RTDS retirement date:** not found.
9. **Pre-V2 history on Data API v2 and CLOB:** the 3-year default floor is documented; whether it covers pre-2026-04-28 wallet history in all routes is not stated. `GET /data/pre-migration-orders` was seen but not documented.
10. **Maker rebate tier percentages and taker rebate program details:** S18 not read in full.
11. **`docs.polymarket.com/llms.txt` full index:** the latest capture (2026-12-14) was 5,157 bytes and was not analysed; `llms-full.txt` has no capture in Wayback.
12. **WebSearch not used.** A third-party cross-check of the V2 dates and fee changes would strengthen the report.
13. **agent-skills (2026-02-19) and real-time-data-client (2026-10-09)** are stale relative to the V2 cutover; use only for field-name hints.
14. **Polymarket `/v2/status` freshness** and **`/v2/resolutions` caching** values are documented but their effect on backfill accuracy is untested.
