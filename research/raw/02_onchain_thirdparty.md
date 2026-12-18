# Polymarket data outside Polymarket's REST APIs: on-chain, indexers, datasets, analytics

Research date: 2026-12-17 (local date). Polymarket domains were not contacted (DNS-blocked here, per AGENT_RULES.md). Everything below comes from GitHub raw/API, the Goldsky OpenAPI spec, live keyless probes, public RPC probes, WebSearch snippets, or vendor docs fetched with curl.

Tags: [DOC] official doc or source code fetched; [OBS] observed in a live response on 2026-12-16/17 UTC; [3P] third-party claim, not checked against primary source; [INF] my inference. "not found" = I could not find it, not a claim it does not exist.

Local copies of fetched sources are not in the repo; the URLs below are the references.

---

## 1. Polymarket contracts on Polygon (V1 and V2)

### 1a. V2 (current) [DOC]

Source: https://github.com/Polymarket/ctf-exchange-v2 (README, fetched 2026-12-17). Audits by Quantstamp and Cantina, March 2026 (same README).

| Contract | Polygon address | Source |
|---|---|---|
| CTFExchangeV2 (proxy in README) | `0xE111180000d2663C0091e4f400237545B87B996B` | ctf-exchange-v2 README |
| NegRiskCtfExchangeV2 | `0xe2222d279d744050d28e00520010520000310F59` | ctf-exchange-v2 README; also listed as NegRisk CTF Exchange on docs.polymarket.com contract page per WebSearch snippet [3P] |
| CollateralToken proxy (PMCT) | `0xC011a7E12a19f7B1f670d46F03B03f3342E82DFB` | ctf-exchange-v2 README |
| CollateralOnramp (wrap USDC/USDC.e to PMCT) | `0x93070a847efEf7F70739046A929D47a521F5B8ee` | ctf-exchange-v2 README |
| CollateralOfframp (unwrap) | `0x2957922Eb93258b93368531d39fAcCA3B4dC5854` | ctf-exchange-v2 README |
| CtfCollateralAdapter (PMCT <-> CTF split/merge/redeem) | `0xADa100874d00e3331D00F2007a9c336a65009718` | ctf-exchange-v2 README |
| NegRiskCtfCollateralAdapter | `0xAdA200001000ef00D07553cEE7006808F895c6F1` | ctf-exchange-v2 README |

A second V2 repo, https://github.com/Polymarket/polymarket-v2-external (README, fetched 2026-12-17), lists a different set on Polygon [DOC]:

| Contract | Polygon address |
|---|---|
| PositionManager proxy | `0x006F54F7f9A22e0000CC2AB60031000000ae9fEF` |
| Exchange proxy | `0xe3333700cA9d93003F00f0F71f8515005F6c00Aa` |
| Router proxy | `0x12121212006e4CD160D18e3f00711DA5c3372600` |
| AutoRedeemer proxy | `0xa1200000d0002264C9a1698e001292D00E1b00af` |
| BinaryModule proxy | `0x1000008dD9001B968442c1000017eaE6E0dA00Ba` |
| NegRiskModule proxy | `0x200000900045e3B6259600682756002200028933` |
| CombinatorialModule proxy | `0x30000034706C7d8e12009DAB006Be20000c031A8` |
| CollateralToken proxy | `0xC011a7E12a19f7B1f670d46F03B03f3342E82DFB` (same as above) |
| OracleAggregator proxy | `0x0A0a0A0A8B00C51b7D810501b03F230028C04a87` |
| OOReporterModule / ChainlinkReporterModule / EOAReporterModule proxies | `0x000012e0009c84078c4924fba808A41b9f67527f` / `0xc12EC12E0000326890Ca5560dEf5EB5C22b16814` / `0x8Ef9D6d668798b1f363b305D916F30739d2b0419` |

**Conflict to resolve before any build:** the two V2 repos label the exchange addresses differently. `0xE111...` (ctf-exchange-v2) and `0xe3333700...` (polymarket-v2-external) are both called the core exchange. Dune calls `0xe3333700...` "ExchangeV3" / Protocol V2 (see 4a). The SII-WANGZJ dataset calls it `CTF_EXCHANGE_V3` (see 5a). Verify on Polygonscan which emits `OrderFilled` for current fills.

**Events** [DOC]: ctf-exchange-v2 README lists `OrderFilled`, `OrdersMatched` and `FeeCharged`, emitted via raw `log2/log3/log4` (lines ~167-169). Match types: COMPLEMENTARY, MINT, MERGE. Position splits, merges and redeems run through the CTF and the CtfCollateralAdapter; the exact event signatures are in the repo source, which I did not fully read (not found in the README).

**Collateral naming** [DOC] vs [3P]:
- The repos call the V2 collateral **PMCT** (PolyMarket Collateral Token), an ERC-20 wrapper around USDC/USDC.e (ctf-exchange-v2 README, "Collateral System").
- Dune's docs and press coverage call it **pUSD**, 1:1 backed by USDC (Dune market_trades page [DOC]; WebSearch snippets from docs.polymarket.com/v2-migration and press [3P]).
- Answer to "which collateral does V2 use": a 1:1 USDC-backed wrapper, called PMCT in the repo and pUSD in Dune and press. The contract address is `0xC011a7E12a19f7B1f670d46F03B03f3342E82DFB` in both repos.

**Cutover date** [3P, conflicting]: warproxxx/poly_data README says the migration to the new contracts happened **2026-04-28** [DOC from that repo, its own statement]. WebSearch snippets give April 22 and April 28, 2026 [3P]. Dune says `market_trades` `v2` is from April 2026 [DOC]. The V1 archived README says contract addresses were updated (below).

### 1b. V1 (legacy) [DOC]

- ctf-exchange README (archived, https://github.com/Polymarket/ctf-exchange, fetched 2026-12-17): "This repository has been archived and is no longer maintained." Polygon CTF Exchange V1 = `0x4bFb41d5B3570DeFd03C39a9A4D8dE6Bd8B8982E`. Audit by ChainSecurity.
- ConditionalTokens (Gnosis CTF) on Polygon = `0x4D97DCd97eC945f40cF65F87097ACe5EA0476045`. Named in the Goldsky balances endpoint description [DOC, Goldsky OpenAPI].
- NegRisk V1 addresses: **not confirmed from a primary source.** A Cobo recipe [3P] gives `0xC5d563A36AE78145C45a50134d48A1215220f80a` as the neg-risk CTF Exchange. A developer post [3P] gives `0xd91E80cF2E7be2e162c6513ceD06f1dD0dA35296` as the NegRisk Adapter. A Polymarket Chinese contracts page [3P] labels that adapter "CLOB v1, deprecated." Do not use these without checking Polygonscan.
- Subgraph and resolution repos (polymarket-subgraph, resolution-subgraph) have no address lists [DOC]. The polymarket-subgraph README lists activity, fpmm, oi, orderbook, pnl, polymarket and sports-oracle subgraphs and says they deploy to Goldsky [DOC].
- Resolution: neg-risk-ctf-adapter and uma-ctf-adapter repos describe the flow (NegRiskAdapter uses UmaCtfAdapter as oracle; UmaCtfAdapter resolves via UMA optimistic oracle, about 2 h liveness; disputes can fall back to UMA DVM) [DOC]. Resolution events: `ConditionResolution` on CTF is the standard CTF event [INF, standard CTF design]; not verified in the repos I fetched.
- V1 end: see the cutover date conflict in 1a.

### 1c. Pointers for the feasibility study
- Historical fills before the V2 cutover come from V1 exchange logs; after the cutover from V2/V3 logs. An indexer covering "all history" must handle both (the Dune and HF datasets do).

---

## 2. Goldsky Feeds API ("Edge Data API" was renamed)

The docs URL the probe gave (`https://edge.goldsky.com/data/docs/`) returns a Scalar page titled **"Goldsky Feeds API"** [OBS, 200 OK]. The spec is at `https://edge.goldsky.com/data/openapi.json` (version 0.1.0, title "Goldsky Feeds API", fetched 2026-12-17). The description says: "Formerly Edge Data / Data APIs; existing URLs and keys keep working."

### 2a. Endpoints (Polymarket subset) [DOC]
- `GET /data/polymarket/activity`: trade fills, newest first, a taker row plus one row per maker order. Filters: `address`, `token_id`, `start_block`/`end_block` or `start_time`/`end_time`, `side`, `order_type`, `min_amount_usdc`, `sort`, `limit`, `cursor`. **Requires at least one selective filter** (address, token_id, or a closed block or time window), otherwise 400 `MISSING_SELECTIVE_FILTER` [DOC].
- `GET /data/polymarket/positions`: open positions per wallet and token; `realized_pnl` included; `include_zero`.
- `GET /data/polymarket/balances`: outcome-token balances for CTF (`0x4d97dcd9...`) and PositionManager (`0x006f54f7...`). `as_of_block` is "not a strict block-X reconstruction. A true historical endpoint is planned" [DOC].
- Units: positions and balances are raw integers with 6 decimals; activity amounts are plain USDC and share numbers [DOC].
- Also: wallet feeds, tokens, ENS, blocks, chain head, Flopmark (not used here).
- Token metadata: `question` and `outcomes` come from Gamma API (`gamma-api.polymarket.com`), which I may not call from this machine [DOC note in spec; not called].

### 2b. Auth and billing [DOC]
- Key: header `x-api-key`, or `?key=`, or `Authorization: Bearer`. Created at app.goldsky.com under Feeds > API keys. Invalid key = 401.
- **No key = HTTP 402 with an x402 challenge** (pay per request in USDC via Circle Gateway). Prediction-market rows: $0.00001 per request whatever the row count. The top-up is a $0.005 prepaid balance.
- With a key: $10 per million compute units. Prediction markets: **1 CU per row returned**, so $0.00001 per row. Errors are not billed; empty results are free.

**Live probe [OBS]:** `GET https://edge.goldsky.com/data/polymarket/activity?limit=1` with no key returned **HTTP 402**, `payment-required` header present, `x402Version: 2`, network `eip155:8453` (Base), asset USDC, amount `5000` atomic. I did not pay or retry.

### 2c. Free tier and plans [DOC] (docs.goldsky.com/pricing/summary.md, fetched 2026-12-17)
- **Starter (free):** one-time **$100 in Starter credits** per team. Credits do not reset. Starter limits: 3 active subgraphs, 1 running Turbo pipeline, size S only. When credits run out, resources pause and you are never charged on Starter.
- **Scale (pay as you go):** "Some meters include a monthly free allowance." From 2026-12-04 Scale rates rose for subgraphs and Turbo. Scale plan limits (400M Turbo records/month, 400M Edge RPC requests/month) apply from 2027-01-01.
- Feeds and Edge RPC free allowances do not change (per docs).
- **Rate limits:** "Rate limits are set per plan (429 when exceeded); Goldsky support can raise them." **Numeric per-plan Feeds rate limits: not found.**

**Cost estimate for full Polymarket history via Feeds [INF]:** the SII-WANGZJ raw OrderFilled table has about 2.28 billion rows (section 5a). At 1 CU per row and $10/M CU, that is about **$23,000**. The $100 Starter credit covers about 10 million rows. So Feeds is not a zero-cost full-history option.

### 2d. Goldsky Turbo and Mirror [DOC] + [3P]
- Goldsky's own pricing page says **Mirror (legacy) is being replaced by Turbo** for new pipelines (docs.goldsky.com pricing and Goldsky docs; WebSearch [3P] said Mirror was retired on 2026-08-19, which I could not confirm).
- Turbo is usage-based. Scale rate example in docs: 60M records written, first 1M free, costs **$708**, so about **$12 per million records written** on Scale from 2026-12-04 [DOC example]. Turbo also bills 5% of pre-filter input rows as records written.
- Turbo pricing on the Starter plan: free within the $100 credit only, 1 running pipeline.
- Polygon: "12 dataset types are indexed live for Polygon PoS" [3P, WebSearch snippet from goldsky.com/chains/polymarket]. The exact Polymarket dataset list: not found.
- Goldsky Turbo is a pipeline (you write to your own database); it is not a hosted Polymarket table.

---

## 3. Raw Polygon logs (own indexing) and public RPCs

### 3a. Live probes [OBS, 2026-12-17 ~19:42 UTC]
| Endpoint | Result |
|---|---|
| `https://polygon-rpc.com` `eth_blockNumber` | **HTTP 403 / JSON-RPC -32051: "API key disabled, reason: tenant disabled."** Not usable without a key now. |
| `https://polygon.drpc.org` `eth_blockNumber` | Works without key. Head = `0x5e91bdf` = block **99,163,103**. |
| `https://rpc.ankr.com/polygon` | Error -32000: "You must authenticate your request with an API key ... Create an account ... for free." Needs a free account key. |
| drpc `eth_getLogs` on CTF Exchange V1 `0x4bFb41d5...`, range 1 block and 100 blocks | Success (empty result). |
| drpc `eth_getLogs`, range 1,000 and 10,000 blocks | **Error code 35: "ranges over 100 blocks are not supported on free plan."** |

So **drpc free plan: 100-block eth_getLogs cap** [OBS]. Polygon produces roughly 43,000 blocks per day at a 2 s block time [INF, general knowledge, not checked against a source]. A full history of about 99 million blocks at 100 blocks per call needs about **990,000 eth_getLogs calls** [INF]. That is far above any free allowance, so it is not a practical zero-cost route.

### 3b. Documented free tiers (3P or partial primary)
- **Alchemy** (WebSearch [3P], support pages partly fetched, content not extracted): free tier about **30M compute units/month** (current pricing page) but older pages say 100M and 300M. Free `eth_getLogs` range is small: a third-party comparison says **10 blocks** on free, unlimited on Pay As You Go, responses capped at 150 MB [3P, unconfirmed by Alchemy]. Paid: 10,000-block ranges [3P]. Status of Polygon free access: not confirmed.
- **Infura**: not checked (not found in this session).
- **Etherscan API V2** (docs.etherscan.io pages, JS-rendered, partly read): free plan **3 calls/second, 100,000 calls/day**, "selected chains" only, one key across chains [3P, search snippets quoting the current rate-limit page; primary page is JS-rendered]. Polygon (chainid 137) on the free plan: **not confirmed**. Note an older page says 5 calls/second [3P].
- **Envio HyperSync** (required for poly_data, see 5c): has a Free package (`envio.dev/pricing/hypersync`, fetched) with "Try it free"; the page lists request rates of **100 requests/minute** and **1,000 requests/minute** (which package maps to which rate is not clear from the parsed text), every supported chain, no monthly volume cap [OBS, partly parsed]. Free package details beyond that: not confirmed. HyperSync returns logs with block timestamps; one request can span thousands of blocks (Envio page [DOC]).

### 3c. Can raw logs rebuild full history? [INF, with evidence]
- Yes in principle: the V1 and V2 exchanges emit `OrderFilled` (and `OrdersMatched`), and the CTF emits split/merge/redeem. The HyperSync-based poly_data pipeline and the SII-WANGZJ dataset both rebuild history from these logs (5a, 5c).
- Not on zero-cost public RPC: the 100-block free cap means about 10^6 calls for the full chain. HyperSync (free token) or a dataset download is the realistic route.
- **Fill events per day** (estimate from the SII-WANGZJ manifest, 2022-11-21 to 2026-12-12, about 1,482 days) [INF]:
  - `trades` table: 1,422,998,687 rows, about **0.96 million trades per day** on average.
  - `orderfilled` raw events: 2,279,584,147 rows, about **1.54 million events per day** on average.
  - Rates are averages. Recent volume is higher (V3 carries most trading since early December 2026, per that README [DOC]).
  - No source gives a live daily count directly.

---

## 4. Dune, The Graph, Allium, Bitquery, Tardis

### 4a. Dune Analytics [DOC] (docs.dune.com, fetched 2026-12-17)
- Table: `polymarket_polygon.market_trades` is **deprecated since 2026-11-16**; use `polymarket_polygon.market_trades_v2`. Per the page: one row per order-book fill; `contract_version` covers v1 (USDC), v2 (CTF Exchange V2, pUSD, from April 2026) and v3 (ExchangeV3, pUSD, "Protocol V2"). Each trade appears at least twice (maker and taker legs), so filter `is_taker_side` to avoid double counting. Partitioned by `block_month`; always filter on `block_time`.
- Coverage (Dune blog via WebSearch [3P]): every fill since November 2022.
- Free plan [DOC]: **view-only.** No query execution, no API, no exports. New accounts: **2,500 trial credits**, trial length 7 days (one changelog line says 14 days from August 2026; conflict, unresolved).
- After a trial, free access is view-only. Paid plans: export cost in credits per MB (Free 20, Analyst 10, Plus 2) [DOC, Dune billing page].
- Legacy accounts (created before 2026-07-21) lose query access on 2026-09-10 unless they upgrade [3P, Crypto Briefing via WebSearch]. Dates in that snippet are before today; treat as stale.
- Some Dune pages say Polymarket tables are Enterprise-only [3P, Allium-related snippet]. Not resolved.
- Dashboards: not checked (not found in this session).

### 4b. The Graph (Polymarket subgraph) [3P/DOC]
- Subgraph guide: thegraph.com/docs/en/subgraphs/guides/polymarket (search result; not fetched).
- Free plan: **$0/month, 100,000 queries/month**; then $2 per 100,000 [DOC, thegraph.com/pricing.md, fetched 2026-12-17].
- Whether the Polymarket subgraph on The Graph Network covers V2 fills, and its historical depth: **not found.** Treat as unverified.

### 4c. Allium [3P]
- Polygon prediction-market schema (trades, combo_legs, user_actions, wallets, token_prices_daily/hourly) (docs.allium.so/historical-data/predictions/schemas, WebSearch snippet). Free tier: **not found.**

### 4d. Bitquery [3P]
- docs.bitquery.io/docs/cloud/polymarket fetched (74 KB HTML); "Plans, Points & Limits" page exists but the numbers were not extracted. Free tier: **not confirmed in this session.**

### 4e. Tardis.dev [DOC]
- Polymarket history from **2026-05-25** (docs.tardis.dev/historical-data-details/polymarket.md, fetched). Channels: trades, book_ticker, incremental_book_L2, quotes, book_snapshot_5/25 for outcome asset IDs. Sample files for 2026-06-01 (per docs). Free tier and pricing: **not found in the fetched page.**

---

## 5. Public datasets and community tools

### 5a. SII-WANGZJ/Polymarket_data (Hugging Face) [DOC]
- URL: https://huggingface.co/datasets/SII-WANGZJ/Polymarket_data (README fetched 2026-12-17; GitHub: https://github.com/SII-WANGZJ/Polymarket_data)
- Authors: Shanghai Innovation Institute and partner universities. License **MIT**.
- Content: every OrderFilled from the CLOB launch (first record 2022-11-21 UTC) through **2026-12-12 23:59:59 UTC**. Tables: `trades` (1.42B rows, 51.2 GB), `orderfilled` (raw events, 2.28B rows, 143.2 GB), `markets` (6.4M rows, 0.8 GB), `quant` (YES-price view, 49.8 GB), `users` (per-wallet view, 66.0 GB). Total 311 GB, 7.41B rows. Release folder `2026-12-14/`; later releases are incremental.
- Also: "CTF_EXCHANGE_V3" address `0xe3333700cA9d93003F00f0F71f8515005F6c00Aa`, first fills May 2026.
- Build method: decoded OrderFilled logs plus market metadata [DOC]. Other details of the build pipeline: not found in the README I fetched.
- Downloads: `load_dataset("SII-WANGZJ/Polymarket_data", "trades")` or `hf download`; the other repo mirrors exist under other names (3P).
- Data quality claims ("Data-Verified" badge): I did not check the checks.
- Cost: free download. Bandwidth: 311 GB total; Hugging Face has no published bandwidth charge for datasets [not found].

### 5b. warproxxx/poly_data [DOC] (GitHub README fetched 2026-12-17)
- URL: https://github.com/warproxxx/poly_data. License **GPL-3.0**.
- v2 README: a pipeline that streams OrderFilled events from the **CTF Exchange V2** contract on Polygon via **Envio HyperSync**, joins market metadata from Polymarket's CLOB API, and writes CSV (`processed/trades.csv`). Command: `uv run poly-data` (markets, chain, process).
- Says the V1 Goldsky-subgraph pipeline "no longer returns complete data" and was removed; preserved at tag `v1-final`.
- Needs a free HyperSync token (`HYPERSYNC_API`, "mandatory since 2025-11-03") from envio.dev.
- Historical depth: the README does not state a date range in the part I read. Not found.
- Note: it uses Polymarket's own CLOB API for metadata, which this machine cannot reach.

### 5c. Envio HyperSync [DOC]
- Free token required; Free package exists (see 3b). Paid: Starter and Pro (pricing page, partly parsed).

### 5d. Other Hugging Face datasets (all [3P], not checked in detail)
- `wilsonwangwang/Polymarket_data_fixed`, `godss1985/Polymarket_data`, `cbjistc/Polymarket-v1`, `trentmkelly/polymarket_historical_data` (described as an independent research dataset), `vgregoire/polymarket-users` (WebSearch snippet: trades from 2022-11-11 to 2026-03-29), `krish301/polymarket-raw-5m`, `polydata5/polymarket-updown-5m-ws`, `od2961/polymarket-full-market-dataset`, `PolyData/polymarket_trade_capture_5Mar2026`.
- One source says "every Polymarket CLOB fill from 2020 to April 2026 is free on Hugging Face under CC-BY-4.0" [3P, Allium-related snippet]. The dataset id was not given. Unverified.
- Some HF pages were empty or had broken viewers in search results.

### 5e. Kaggle and Zenodo
- Kaggle: "Polymarket Markets + Price Sample (2026)," Apache-2.0, a **sample** only, per a dev.to post [3P]. Not verified.
- Zenodo: nothing relevant found.

### 5f. Academic papers (datasets/code)
- arXiv 2606.04217 [3P]: a "Polymarket-v1" dataset, 41 months (2022-11-21 to 2026-04-28), about 1.2B trades. No download link found.
- arXiv 2604.24366 [3P]: microstructure paper; says it releases a replication package joining trade data with OrderFilled events. Not found on GitHub.
- arXiv 2508.03474 (Saguillo et al.) [3P]: market rebalancing and combinatorial arbitrage; reports about $40M realised profit. Code/data: not found.
- arXiv 2605.00864 (Cheng, Yang, Zou) [3P]: NBA-market arbitrage. Code/data: not found.
- Columbia wash-trading study [3P, via Fortune/Bloomberg 2025-11-07]: about 25% of volume may be wash trading; SSRN, not peer reviewed. Code/data: not found.

### 5g. Telonex [3P]
- telonex.io/datasets: Polymarket trades, quotes, order books. Free trial: market and tag datasets, **5 file downloads total** (pricing page via WebSearch). Plus plan **$79/month, unlimited downloads** [3P]. Coverage start: Oct 11, 2025 per one snippet; "3+ years" per homepage (conflict).

### 5h. Bitquery and Tardis (paid, see 4d, 4e).

---

## 6. Third-party analytics sites

- **Hashdive, PolymarketWhales, Polymarket Analytics**: searches returned nothing about them. **No API or free tier found.** Status: not verified.
- Polymarket's own public APIs (Gamma, Data, CLOB) are out of scope here: their rate limits in the WebSearch snippet are [3P] (Data API 1,000 req/10 s; Gamma 4,000 req/10 s; Cloudflare 15,000 req/10 s). Not verified.
- Apify actors exist for Polymarket (e.g. `feeddlabs/polymarket-odds-history`, `dirtycode/polymarket-api`) [3P, search results]. Not checked.

---

## 7. Summary table

Status: L = live (verified in this session), D = deprecated, P = partly verified, U = unverified or not found.

| Source | Data | Auth/key | Free-tier limits (documented) | Historical depth | Status | Source URL + date |
|---|---|---|---|---|---|---|
| Goldsky Feeds API `/data/polymarket/activity` | Trade fills (taker + maker rows) | Key via `x-api-key`; no key = 402 x402 | Starter: one-time $100 credit; $0.00001 per row; 2 filters required | Not stated in spec | L (402 observed) | https://edge.goldsky.com/data/openapi.json, 2026-12-17 [DOC/OBS] |
| Goldsky Feeds `/positions`, `/balances` | Open positions with realized PnL; balances | Same | Same; balances `as_of_block` not a true historical reconstruction | Live snapshot | L (spec) | same [DOC] |
| Goldsky Turbo / Mirror | Custom pipelines to your sink | Account | Starter: 1 running pipeline, size S, $100 credit; Scale ~$12/M records written (example) | You choose | L (Mirror legacy) | https://docs.goldsky.com/pricing/summary.md, 2026-12-17 [DOC] |
| Goldsky old orderbook subgraph | Orders (stale) | n/a | n/a | n/a | D (per probe message) | user probe, date not given [3P] |
| polygon-rpc.com | Raw Polygon RPC | None | Now disabled (-32051) | Full chain | D for us (403 observed) | live probe 2026-12-17 [OBS] |
| drpc polygon.drpc.org | Raw RPC, eth_getLogs | None (public) | eth_getLogs max 100 blocks on free plan | Full chain (cost in calls) | L [OBS] | live probe 2026-12-17 [OBS] |
| Ankr polygon | Raw RPC | Free account key | Not checked | Full chain | L (auth required) | live probe 2026-12-17 [OBS] |
| Alchemy | Raw RPC | Free account | About 30M CU/month (conflicting 3P figures); eth_getLogs 10 blocks free (3P) | Full chain | P | https://www.alchemy.com/support/free-tier-details.md, 2026-12-17 [3P] |
| Etherscan API V2 | Explorer API (logs, txs) | Key | 3 calls/s, 100k calls/day, selected chains (3P; Polygon unconfirmed) | Not checked | P | https://docs.etherscan.io/etherscan-v2/rate-limits, 2026-12-17 [3P] |
| Envio HyperSync | Raw logs with timestamps | Free token (mandatory since 2025-11-03) | Free package exists; the rendered page shows 100 requests/min for one package, but the Free row is not clearly parsed | Full chain | P | https://envio.dev/pricing/hypersync, 2026-12-17 [OBS]; https://github.com/warproxxx/poly_data [DOC] |
| Dune `polymarket_polygon.market_trades_v2` | Per-fill trades (V1/V2/V3) | Account | Free = view-only; 2,500 trial credits; exports 20 credits/MB on Free (no free exports) | Since Nov 2022 (3P) | L (table deprecated old version) | https://docs.dune.com/data-catalog/curated/prediction-markets/polymarket/market_trades.md; pricing FAQ, 2026-12-17 [DOC] |
| The Graph (Polymarket subgraph) | Subgraph queries | Free API key (Subgraph Studio) | 100,000 queries/month free, then $2 per 100k | Not found | U | https://thegraph.com/pricing.md, 2026-12-17 [DOC]; guide [3P] |
| Allium | Polygon prediction-market tables | Account | Not found | Not found | U | https://docs.allium.so/historical-data/predictions/schemas [3P] |
| Bitquery | Polymarket API | Key | "Points" plans; numbers not extracted | Not found | U | https://docs.bitquery.io/docs/cloud/polymarket/, 2026-12-17 [3P] |
| Tardis.dev | Market data (trades, book, quotes) | Key | Not found | From 2026-05-25 | L (docs) | https://docs.tardis.dev/historical-data-details/polymarket.md, 2026-12-17 [DOC] |
| SII-WANGZJ/Polymarket_data (HF) | OrderFilled raw events, trades, markets, quant, users | None | Free download, MIT; 311 GB | 2022-11-21 to 2026-12-12 | L (release 2026-12-14) | https://huggingface.co/datasets/SII-WANGZJ/Polymarket_data, 2026-12-17 [DOC] |
| warproxxx/poly_data | Pipeline: CTF Exchange V2 OrderFilled via HyperSync + CLOB metadata, CSV out | Free HyperSync token + Polymarket CLOB API | Free token; GPL-3.0 | Not found in README | L (v2 README) | https://github.com/warproxxx/poly_data, 2026-12-17 [DOC] |
| Other HF datasets (wilsonwangwang, godss1985, cbjistc, trentmkelly, vgregoire, etc.) | Polymarket trades/users | None | Not checked | Varies (vgregoire to 2026-03-29, 3P) | U | huggingface.co (WebSearch), 2026-12-17 [3P] |
| Kaggle "Polymarket Markets + Price Sample (2026)" | Markets and prices sample | Kaggle account | Sample only (Apache-2.0) | Not found | U | dev.to post, 2026 [3P] |
| arXiv 2606.04217 (Polymarket-v1 dataset) | Trades (V1) | n/a | n/a | 2022-11-21 to 2026-04-28 (3P) | U (no link found) | https://arxiv.org/abs/2606.04217 [3P] |
| Telonex | Polymarket trades, quotes, order books (daily Parquet) | Key | Trial: 5 downloads total; Plus $79/mo unlimited (3P) | From 2025-10-11 or 3+ yr (conflict) | U | https://telonex.io/pricing [3P] |
| Hashdive / PolymarketWhales / Polymarket Analytics | Analytics | n/a | Not found | n/a | U | no result in search, 2026-12-17 |

---

## 8. Open questions and things I could not verify

1. **Which V2 contract emits current fills:** `0xE111180000d2663C0091e4f400237545B87B996B` (ctf-exchange-v2 README) or `0xe3333700cA9d93003F00f0F71f8515005F6c00Aa` (polymarket-v2-external and SII-WANGZJ/Dune "v3")? Check on Polygonscan, with a small `eth_getLogs` for `OrderFilled`.
2. **V1 NegRisk CTF Exchange and NegRisk Adapter addresses:** only third-party sources. Not confirmed.
3. **Cutover date** for V2: 2026-04-22 vs 2026-04-28 (conflict across sources).
4. **PMCT vs pUSD** as the name of the V2 collateral: the repos say PMCT, Dune and press say pUSD. Same address.
5. **Goldsky Feeds numeric rate limits** per plan: not found in the spec.
6. **Goldsky Turbo: whether the Polymarket dataset list is in the Goldsky catalog** (12 datasets per 3P snippet): not verified.
7. **Mirror retirement date** (2026-08-19 per a Goldsky blog snippet): unverified; the pricing page calls Mirror legacy.
8. **Etherscan V2 on Polygon** under the free plan, and the exact free limits (3 vs 5 calls/s): not confirmed from the rendered page.
9. **Alchemy free-tier CU and eth_getLogs cap**: conflicting 3P figures; not confirmed from Alchemy's own page.
10. **Envio HyperSync Free package details** beyond "100 requests/minute" (row unclear): verify on the pricing page with a JS-capable fetch.
11. **Dune trial length**: 7 days vs 14 days (changelog). Dune Polymarket table tier (Enterprise-only per one source): unresolved.
12. **The Graph Polymarket subgraph**: whether it indexes V2/V3 fills and its start block: not found.
13. **HF SII-WANGZJ build method**: beyond "decoded OrderFilled plus market metadata," not checked. The "Data-Verified" claim is not checked.
14. **NegRisk and UMA resolution event signatures**: not extracted from source.
15. **Bitquery, Allium, Flipside free tiers**: not extracted. Flipside: nothing found.
16. **Hashdive, PolymarketWhales, Polymarket Analytics**: no API info found.
17. **Ankr and Infura free limits on Polygon**: not checked.
18. **Academic replication packages** (arXiv 2604.24366 etc.): no code or data link found.
19. **Fill count per day**: only my averages from the HF manifest; no live count source.
20. **Polymarket domains (docs.polymarket.com, gamma-api, clob, data-api)**: not contacted, per rules. Anything I took from their docs came via WebSearch snippets [3P] or the GitHub repos.
