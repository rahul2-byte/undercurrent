# 04 Cross-platform prediction-market data, fees and constraints

Research date: 2026-12-17 (IST). Scope: research only, no implementation.

## 0. Access constraints on this machine (read first)

- Polymarket domains (polymarket.com, docs.polymarket.com, gamma-api., clob., data-api.) were NOT probed or fetched, per AGENT_RULES.md. All Polymarket facts below come from WebSearch snippets of docs.polymarket.com pages, not from direct fetches. Wayback CDX was not reachable (web.archive.org connection failed).
- docs.kalshi.com, kalshi.com PDFs, help.kalshi.com and api.elections.kalshi.com timed out or failed to connect from this machine (curl exit 28 / 000). Not bypassed. Kalshi facts come from WebSearch snippets only.
- Reachable and read directly: api.manifold.markets (one GET, 200), github.com / api.github.com (polymarket-us-python README and metadata, Kalshi starter repo page), api.limitless.exchange (one GET, 200).
- Not reachable: api.developer.betfair.com (no connection), api.metaculus.com (no connection). predictit.org/api/marketdata/all/ returned HTTP 403 to this client (automated-access refusal; not retried).
- WebSearch was loaded and used. WebFetch was loaded but not used for any Polymarket or Kalshi domain, because it is a remote proxy path (see AGENT_RULES.md).

## 1. Polymarket (international) fees and related costs

- [3P] Fee formula per the Polymarket docs as quoted by third-party summaries: fee = shares x feeRate x price x (1 - price). Peak is at p = 0.5. Source: https://docs.polymarket.com/trading/fees (snippet, date not shown); https://docs.polymarket.com/programs/fee-and-rebate-changes-november-2026 (snippet, "December 2026 fee-change page"). [OBS] not observed live.
- [3P] Coefficient for BTC 5-minute and 15-minute up/down markets: taker 0.05; other crypto markets 0.01 (per the same snippet). Makers pay 0. Older third-party guides cite 0.07 for crypto (predates the later schedule, conflicting). Source: https://startpolymarket.com/learn/polymarket-fees/ (undated), https://polycoolapp.com/blog/polymarket-fees (undated). Conflict unresolved.
- [3P] Sports and other categories: not confirmed. One source says fees on "certain markets"; max fee on an event contract 1.80% at 50c; geopolitical/world-event markets described as fee-free. Source: https://www.datawallet.com/crypto/polymarket-fees-explained (undated). Sports rate: NOT FOUND.
- [3P] Maker rebates are funded by taker fees, paid daily in pUSD, per market. Schedule changed from daily pools to volume tiers on 2026-11-20 (per docs snippet): standard tier starts at $200,000 30-day maker weighted volume. Source: https://docs.polymarket.com/programs/maker-rebates (snippet), https://docs.polymarket.com/market-makers/liquidity-rewards (snippet). Exact tier table: NOT FOUND (not fetched).
- [3P] Liquidity rewards: resting limit-order makers are auto-eligible, paid daily at 00:00 UTC to maker addresses. Source: https://docs.polymarket.com/programs/liquidity-rewards (snippet). Pool size: "over $5M for April 2026 sports" (one snippet, dated to April 2026 only).
- [3P] Withdrawals: docs say free, instant. Network/provider fees may apply on some routes. Deposits: no Polymarket fee on the Polygon route per a review; bridge and conversion costs possible. Source: https://docs.polymarket.com/trading/bridge/withdraw (snippet), https://thelines.com/prediction-markets/polymarket/fees/ (undated).
- [3P] Gas/relayer: no gasless/relayer mechanism confirmed. A third-party FAQ says POL may be needed for gas when depositing from an external wallet on Polygon. NOT verified against docs.
- [3P] Settlement: V2 contracts/CLOB live on the production host; open orders wiped at cutover (changelog snippet, date 2026 not confirmed). Source: https://docs.polymarket.com/changelog.md (snippet).

## 2. Polymarket geographic restrictions and India

- [DOC, via snippet] Polymarket publishes a geoblock page (developer docs) listing fully blocked countries and "close-only" countries; the geoblock endpoint is documented in the API reference. Source: https://docs.polymarket.com/api-reference/geoblock (snippet). Full list: NOT FETCHED, not reproduced here.
- [DOC, via snippet] Help-center list of fully restricted jurisdictions includes Argentina, Australia, Belgium, Belarus, Brazil, Burundi, Central African Republic, Congo (Kinshasa), Cuba, and Canadian provinces Alberta, British Columbia, Ontario. Restrictions are based on physical location. Source: https://help.polymarket.com/en/articles/13364163-geographic-restrictions (snippet). Third-party counts vary 33-48; treat as unreliable.
- [DOC, via snippet] Terms section 2.1.4 prohibits using VPNs to bypass geographic restrictions. Source: third-party summary of Terms, unverified.
- [3P] India: Polymarket is blocked for Indian users. MeitY issued an advisory on 2026-04-25 naming Polymarket and warning VPN providers. A formal ISP-level blocking order is dated 2026-05-21 (Section 69A of the IT Act per ThePrint; other outlets name different legal bases). Sources: https://theprint.in/india/governance/polymarket-kalshi-india-prediction-markets/2937547/ (undated snippet); https://www.bloomberg.com/news/articles/2026-05-18/kalshi-polymarket-defy-india-ban-on-online-betting-platforms (2026-05-18); https://www.techradar.com/vpn/vpn-privacy-security/vpns-must-make-reasonable-efforts-india-orders-vpns-to-block-access-to-polymarket-and-other-banned-betting-platforms-or-lose-safe-harbour-protections (undated). Reason given: prediction markets are classified as betting, which is domestically prohibited. [OBS] DNS block on this machine is the sinkhole described in AGENT_RULES.md; not independently re-verified here (not probed).
- [3P] Kalshi: reports say a similar order was expected but Kalshi was not formally blocked as of the snippets. Status unverified.
- Implication for the study: a researcher in India cannot use Polymarket's international API or site directly. Polymarket US (separate entity, see section 1b) also restricts by location; its eligibility for India was NOT FOUND.

### 1b. Polymarket US (QCEX / QCX LLC)

- [3P] QCX LLC is a CFTC-registered designated contract market. Fee changes filed with CFTC; a filing lists amendments effective 2026-07-01 and block-trade fees effective 2026-07-09 (no block-trade fees on trades on/before 2026-12-31). Source: CFTC filings via https://www.cftc.gov/filings/orgrules/rules0707269057.pdf and related (snippets, dates as stated). Primary text not fetched.
- [3P, unverified] Category taker rates from a broker page, July 2026 schedule: geopolitics 0%; politics/finance/tech/mentions 4%; sports/economics/culture/weather/other 5%; crypto 7%; zero maker fees; weekly rebates for high-volume takers. Source: https://www.rivermarkets.com/insights/polymarket-us-fees.html (undated). Verify against the exchange schedule.
- [DOC, GitHub] Official SDK: github.com/Polymarket/polymarket-us-python, MIT, Python, created 2026-01-22, last push 2026-12-02, 38 stars (retrieved 2026-12-17 via api.github.com). README: public endpoints (events, markets, book, bbo, search, series, sports) need no auth; trading, portfolio, account and private WebSocket need Ed25519 key_id + secret_key from polymarket.us/developer. Retries on 429/5xx for GET/DELETE only. Markets WebSocket: SUBSCRIPTION_TYPE_MARKET_DATA and TRADE. Rate-limit numbers: NOT FOUND in README. Fees in SDK: NOT FOUND. Install: pip install polymarket-us.
- [DOC] Whether Polymarket US shares liquidity with the international book: NOT FOUND. Treat as separate venues until shown otherwise [INF].

## 3. Kalshi

- Base URLs [3P/DOC snippet]: live https://api.elections.kalshi.com/trade-api/v2 (unreachable from this machine, not bypassed); historical https://external-api.kalshi.com/trade-api/v2/historical/... Source: https://docs.kalshi.com/getting_started/historical_data (snippet), https://docs.kalshi.com/api-reference/historical/get-historical-market-candlesticks (snippet). Date not shown.
- Public (no-auth) read endpoints: markets, events, orderbook, trades, candlesticks. Snippets show plain unauthenticated GETs for historical candlesticks and trades. Kalshi docs say the live/historical split covers markets, market_candlesticks, trades, orders, market_positions. Explicit "no auth" statement NOT FOUND in Kalshi's own pages. [3P] Rust crate docs say market data is mostly public.
- Candlesticks: live endpoint GET /series/{s}/markets/{t}/candlesticks, max 5,000 periods per request [snippet]. Markets settled before the historical cutoff are only at /historical/markets/{ticker}/candlesticks [snippet].
- Historical trades: GET /historical/trades; trades filled before the cutoff. Live: GET /markets/trades [snippet].
- Historical depth: cutoff date NOT FOUND.
- Rate limits: official page https://docs.kalshi.com/getting_started/rate_limits (search hit; NOT fetched). Snippets conflict: (a) current model is token-bucket "tiers" (Basic, Advanced, Expert, Premier, Paragon, Prime, Prestige); Basic and Advanced: 1 call/s per endpoint, higher tiers 5/s (snippet); (b) older legacy page: Basic 10 TPS/600 TPM, Advanced 30 TPS/1800 TPM, Premier 100 TPS/6000 TPM; traders above 3.75% of exchange volume auto-approved for Premier. HTTP 429 on overage. Use GET account API limits endpoint to check your own tier. Treat all numbers as unverified.
- Fee formula [3P, official-schedule text quoted in snippets]: taker fee = round-up-to-cent(0.07 x C x P x (1 - P)), C = contracts, P = dollar price. Maker fee = 0.0175 rate (one quarter of taker) but only on series listed with maker fees on the fee schedule (multiplier 0 otherwise). Rounding accumulator per order across fills; rebate refunds overpayment in $0.01 multiples. Example snippet: 100 contracts at $0.50 = $1.75 taker vs $0.44 maker. Source: https://docs.kalshi.com/getting_started/fee_rounding (snippet), https://kalshi.com/docs/kalshi-fee-schedule.pdf (snippet; not fetched). Confirm on the schedule PDF.
- Geographic availability [3P/help snippet]: opened to international users in Oct 2025, 140+ countries claimed; some countries and some US states restricted (state limits are contract-specific court orders in NV, WA, MI sports). Restricted country count conflicts (38 vs 55). Source: https://help.kalshi.com/en/articles/14026044-international-access-eligibility (snippet). Older FAQ says US-only (stale). Deposits: debit, wire min $1,000, crypto. Withdrawals: debit, crypto. Not CFTC-licensed in most foreign jurisdictions per a third-party source.
- WebSocket [DOC snippet]: wss endpoint per docs.kalshi.com/websockets/websocket-connection (snippet). Channels: orderbook_delta, ticker, trade, fill. Snapshot then deltas with sid and seq. Authentication required for the connection per most snippets (conflicting); orderbook_delta and fill are private per one page. Predictions API uses SBE binary for market data. Source: https://docs.kalshi.com/websockets/orderbook-updates (snippet).
- Starter code: github.com/Kalshi/kalshi-starter-code-python reachable (200), README did not yield rate or fee facts in this pass.

## 4. Manifold Markets

- [OBS] GET https://api.manifold.markets/v0/markets?limit=2 returned HTTP 200, 1,619 bytes, JSON array. Fields include id, creatorUsername, closeTime, question, slug, pool, outcomeType BINARY, mechanism cpmm-1, isResolved, volume, totalLiquidity, uniqueBettorCount. Headers: cache-control public max-age=5, Cloudflare. Sample: 2026-12-16.
- Rate limit: 500 requests/minute per IP (several third-party sources; an older mirror says 1000/min). Source: https://docs-mantic.vercel.app/api (snippet, undated). Official Manifold API docs: not fetched. IP rotation prohibited per sources.
- Real money vs play money: Manifold uses play money (Mana). Sweepcash/cash markets status in 2026: NOT FOUND in search results. Data dumps: NOT FOUND in this pass.

## 5. Other venues

| Venue | Status / data | Notes |
|---|---|---|
| PredictIt | Public feed at predictit.org/api/marketdata/all/ per third-party sources; this client got HTTP 403. Terms reportedly prohibit automated trading and scraping (developer guide, as inspected 2026-10-06). | Rate limits NOT FOUND. No trading API. Resolve terms before use. |
| Betfair Exchange | Free Delayed App Key for dev/testing (official docs snippets). Live key one-off fee GBP 299 per Betfair docs; one blog says GBP 499. Delay: 1-60 s and 1-180 s conflict. Commercial use needs approval. | api.developer.betfair.com unreachable from this machine. Not a prediction market for US users (UK-centric). |
| Smarkets | 2% commission on net market profit (several secondary sources). API free, read access likely (unverified). | Smarkets docs not reached. |
| Limitless Exchange | Onchain binary markets on Base. api.limitless.exchange/markets/active returned 200 with public data (includes Chainlink-based BTC up/down markets). Trading endpoints need API key. SDKs: limitless-sdk (PyPI), @limitless-exchange/sdk. | Official OpenAPI spec exists (per snippets). Fees NOT FOUND. Who can trade: NOT FOUND. |
| Myriad | No 2026 info found. | NOT FOUND. |
| Opinion Labs | Supported venue in multi-venue tool pmxt (snippet). Own API docs NOT FOUND. | NOT FOUND. |
| Metaculus | Token auth ("Token" header); requests via api-requests@metaculus.com. Forecast aggregator, no money. api.metaculus.com unreachable. | Rate limits NOT FOUND in official docs. 250/min figure is a third-party wrapper quota, not Metaculus's. |
| Robinhood / Crypto.com (OG) | Robinhood announced 2026-09-08 minority stakes in Crypto.com and OG; routes football event contracts via OG's CFTC-regulated exchange; Kalshi, ForecastEX and Rothera remain suppliers. Source: https://robinhood.com/newsroom/robinhood-cryptocom/ (2026-09-08, snippet). | US only per the framing. No Polymarket tie-in found. |
| Coinbase | Reportedly planning prediction markets via its Kalshi partnership (snippet). No confirmed launch found. | Unverified. |

## 6. Cross-platform arbitrage evidence

- [3P academic] arXiv 2601.01706, "Semantic Non-Fungibility and Violations of the Law of One Price in Prediction Markets" (2024 US election, Polymarket vs Kalshi). Attributes persistent dispersion to heterogeneous resolution rules and institutional segmentation, not to differing beliefs. Execution-adjusted comparison nets spreads, fees, gas and tick size. https://arxiv.org/pdf/2601.01706 (snippet, date not shown).
- [3P academic] arXiv 2608.00666, "Executable Arbitrage and Market Efficiency in Prediction Markets" exists; only its reference list was seen, so no findings.
- [3P practitioner] Vultax: 28 hours of 5-minute samples on matched NFL, college football, Premier League, midterm and Fed contracts. Midterm gaps cleared both venues' fees in about 10% of readings; a Fed longshot in every reading; pre-game sports gaps almost never. https://vultax.com/research/kalshi-polymarket-arbitrage-gaps-after-fees (snippet).
- [3P practitioner] predictmarketcap: median real gap about 0.8c; 0 of 12 headline arbitrages survived a one-day freshness check (stale quotes). https://predictmarketcap.com/analysis/prediction-market-arbitrage-study (snippet).
- [3P] One analysis: largest gap 1 cent per pair pre-fee; no post-fee profit in its best case. https://www.totalis.trade/blogs/prediction-markets/prediction-market-arbitrage (snippet).
- [3P] All-in fees about 3-5 cents per cross-platform pair. https://youcanbuildthings.com/articles/polymarket-kalshi-arbitrage/ (snippet). Slippage shrinks gaps at size.
- Resolution differences [3P]: Kalshi uses a centralized in-house review against fixed sources and settles within hours. Polymarket uses UMA oracle propose/dispute (minimum about 2 hours if uncontested; days to weeks if disputed); about 98% of Polymarket markets reportedly undisputed (one source citing UMA data). Documented divergence: Cardi B Super Bowl halftime (Feb 2026), where the two venues reportedly resolved differently. Sources: https://www.oddsshopper.com/articles/prediction-markets/kalshi-vs-polymarket-settlement-rules (snippet; one specific claim flagged as garbled and unverified), https://www.gamblinginsider.com/news/110468/kalshi-polymarket-cardi-b-halftime-settlement-cftc-complaint (snippet).
- Tools/repos matching equivalent contracts: pmxt (github.com/pmxt-dev/pmxt, multi-venue unified API: Polymarket, Opinion, Limitless writes; snippet only, not inspected). Matching logic in other repos: NOT verified. The Apify actors (prediction-market-data scrapers) are third-party services; not evaluated.
- Capital and settlement [INF]: funds on both venues are locked until resolution; Polymarket dispute windows can extend settlement by days, so a hedge may be open for much longer than Kalshi's hours-scale settlement. Cost of capital not quantified in sources.

## 7. Comparison table

| Venue | Real money? | Public data API | Auth for reads | Rate limits (documented) | Fees | Who can trade | Source + date |
|---|---|---|---|---|---|---|---|
| Polymarket (international) | Yes (USDC/pUSD) | Gamma / CLOB / data-api (not probed) | Public reads not verified from here | Trading: 2,000 req/10s POST /order burst (June 2026); 120,000 per 10 min sustained [snippet] | Taker: shares x feeRate x p x (1-p); crypto 15-min 0.05 [3P]; maker 0; sports NOT FOUND | Not India (ISP block, order dated 2026-05-21); geoblock list per docs | docs.polymarket.com snippets, changelog (2026); ThePrint, Bloomberg (2026-05-18) |
| Polymarket US (QCX) | Yes | polymarket-us-python SDK, public endpoints | Public endpoints no auth; trading Ed25519 key | Not found | Category taker 0-7% and zero maker [3P, unverified]; CFTC filings effective 2026-07-01 | US (per CFTC DCM; India NOT FOUND) | GitHub API 2026-12-17; rivermarkets; CFTC filings |
| Kalshi | Yes (USD) | REST v2 + WebSocket; base api.elections.kalshi.com (unreachable here) | Market data largely public [3P]; WS needs auth session | Tiers: 1 or 5 calls/s per endpoint (current, snippet); legacy 10/30/100 TPS (unverified) | Taker: ceil_cent(0.07 x C x P x (1-P)); maker 0.0175 x ... only on listed series [3P] | International users in 140+ countries except restricted list; US state limits | docs.kalshi.com snippets; help.kalshi.com; fee_rounding snippet (date not shown) |
| Manifold Markets | No (play money; sweepcash status not found) | api.manifold.markets REST | None for GET markets (observed 200) | 500 req/min per IP [3P] | Not applicable | Anyone | api.manifold.markets GET 2026-12-16; docs-mantic snippet |
| PredictIt | Yes | predictit.org/api/marketdata/all (403 from here) | Unknown | NOT FOUND | NOT FOUND | US, per terms [3P] | third-party guides; developer terms (2026-10-06 per snippet) |
| Betfair Exchange | Yes (GBP) | Betfair API-NG; delayed app key free | Session + app key | NOT FOUND | Market commission NOT FOUND (no source retrieved); live key GBP 299 one-off [docs snippet] | Approved users, UK-centric | developer docs snippets (undated); unreachable |
| Smarkets | Yes | API (reportedly free, read unverified) | Unknown | NOT FOUND | 2% on net profit [3P] | UK and others | secondary reviews (undated) |
| Limitless | Yes (on Base) | api.limitless.exchange REST (public markets 200) | Public reads yes; trading needs API key | NOT FOUND | NOT FOUND | Not verified | api.limitless.exchange GET 2026-12-17 |
| Myriad | Unknown | Unknown | Unknown | NOT FOUND | NOT FOUND | NOT FOUND | No source found |
| Opinion Labs | Unknown | Via pmxt only | Unknown | NOT FOUND | NOT FOUND | NOT FOUND | pmxt snippet |
| Metaculus | No (forecasts) | REST API with token (api.metaculus.com unreachable) | Token | NOT FOUND | Free | Anyone | third-party guide; support email per guide |
| Robinhood / Crypto.com OG | Yes | App; OG via CFTC exchange | Account | NOT FOUND | NOT FOUND | US | robinhood newsroom 2026-09-08 (snippet) |

## 8. Open questions / not verified

1. Polymarket fee table for sports and all categories, maker rebate tier table, and the exact formula from the live docs (Polymarket domains not fetched by design).
2. Polymarket geoblock list and whether India is in it (not fetched; India block evidence is press-based).
3. Kalshi official rate-limit page, fee schedule PDF, historical cutoff date, and the "no auth" statement (kalshi.com domains unreachable).
4. Whether Polymarket US shares liquidity with the international book, and whether Polymarket US is available from India.
5. Manifold sweepcash/cash-market status and data dumps (not found).
6. PredictIt rate limits and whether automated reads are allowed (403 from this client; terms conflict between sources).
7. Betfair fee/delay facts (unreachable; sources conflict).
8. Smarkets, Myriad, Opinion, Metaculus API limits and access rules (not found).
9. Quantitative cross-venue gap frequency from a reproducible study (only blog/vendor data; academic paper 2601.01706 not read in full).
10. Settlement-time cost of capital: no source quantifies it.
