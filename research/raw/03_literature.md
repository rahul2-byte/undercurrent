# 03 Literature review: Polymarket feasibility study

Date of review: 2026-12-17 (IST). Scope: research only, no implementation.

## Verification key

- **ABS-VERIFIED**: I fetched the arXiv abstract page (curl `arxiv.org/abs/<id>`) and checked title, authors, date.
- **SEARCH-VERIFIED**: metadata and claims came from WebSearch snippets or a RePEc/IDEAS listing. The full paper was not opened.
- **PRESS-ONLY**: the only source found is news coverage. No primary paper was located.
- **UNVERIFIED**: could not confirm existence or a specific claim. Nothing in this file is invented; blanks are marked "not found".
- Claim tags per AGENT_RULES: [DOC] official or primary source, [OBS] observed in a live response (none run here), [3P] third-party or press claim, [INF] my inference.
- Polymarket domains are DNS-blocked here, so no Polymarket API was probed. Replicability notes below are based on public documentation claims, not live tests. NBER pages returned HTTP 403 to curl; those entries are SEARCH-VERIFIED.

---

## 1. Arbitrage on Polymarket, combinatorial and cross-market arbitrage, and optimisation methods

### 1.1 Saguillo, Ghafouri, Kiffer, Suarez-Tangil: "Unravelling the Probabilistic Forest: Arbitrage in Prediction Markets" (ABS-VERIFIED)
- **Authors:** Oriol Saguillo, Vahid Ghafouri, Lucianna Kiffer, Guillermo Suarez-Tangil
- **Date:** arXiv 2508.03474, submitted 2025-08-05. Also listed as AFT 2025 (Dagstuhl LIPIcs vol. 354) [SEARCH-VERIFIED].
- **URL:** https://arxiv.org/abs/2508.03474
- **Data:** Polymarket on-chain historical order-book data. Scope is Polymarket only; no Kalshi comparison.
- **Method:** Heuristic reduction of the naive O(2^(n+m)) comparison space using timeliness, topical similarity and combinatorial relations, "further validated by expert input". Two arbitrage types: Market Rebalancing Arbitrage (within a market or condition) and Combinatorial Arbitrage (across markets). Checks when opportunities existed and when they were executed.
- **Key quantitative finding (quoted from abstract):** "We find a realized estimate of 40 million USD of profit extracted."
- **Limitations:** The abstract does not state fee treatment or execution latency. It is a 2025 snapshot and does not cover the 2026 V2 contracts. Aggregate profit is not split by arb type in the abstract.
- **Testable with public data?** Yes in principle. The method needs the on-chain order book and the market/condition metadata. Replication depends on Polymarket historical data availability, which I could not test from this machine. The arXiv "Code, Data and Media" section was not checked for a released dataset.

### 1.2 Kroer, Dudík, Lahaie, Balakrishnan: "Arbitrage-Free Combinatorial Market Making via Integer Programming" (ABS-VERIFIED)
- **Authors:** Christian Kroer, Miroslav Dudík, Sébastien Lahaie, Sivaraman Balakrishnan
- **Date:** arXiv 1606.02825, 2016-06-09. https://arxiv.org/abs/1606.02825
- **Data:** Yahoo! NCAA 2010 basketball tournament prediction market; reported as about 88k trades on 5k securities [SEARCH-VERIFIED, from arXiv summary snippet; not checked in full text].
- **Method:** Market maker for combinatorial securities. An integer-programming oracle handles the hard subproblem. Projection uses Frank-Wolfe (conditional gradient), which only needs linear optimisation over the feasible set, and Bregman projection for a general convex potential.
- **Key finding:** Arbitrage-free pricing is computationally feasible with IP oracles. Exact figures were not extracted here (not found).
- **Limitations:** Market-maker setting, not a trader-arbitrage measurement. Dataset is 2010 and not public as far as I checked (not found).
- **Testable with public data?** Algorithmically yes: Frank-Wolfe plus Bregman projection with an IP oracle is reproducible on a synthetic set of Polymarket condition constraints. Empirical replication needs the Yahoo data, which I did not confirm is available.

### 1.3 Chen & Pennock: "A Utility Framework for Bounded-Loss Market Makers" (ABS-VERIFIED for arXiv; venue SEARCH-VERIFIED)
- **Authors:** Yiling Chen, David M. Pennock
- **Date:** UAI 2007; arXiv 1206.5252, posted 2012-06-20. https://arxiv.org/abs/1206.5252
- **Method:** Market makers that accept orders at risk-neutral prices. Gives conditions for bounded worst-case loss. Shows hyperbolic absolute risk aversion (HARA) utility market makers are equivalent to weighted pseudospherical scoring rule market makers, and that Hanson's logarithmic market scoring rule (LMSR) corresponds to a negative exponential utility market maker [from abstract summary].
- **Key finding:** Liquidity-vs-worst-case-loss tradeoff. Lower bound on worst-case loss for liquidity at least ρ: (N-1)/(2N²ρ), N = number of outcomes [SEARCH-VERIFIED].
- **Limitations:** Theory only. No Polymarket data.
- **Testable with public data?** Yes, for LMSR cost and liquidity calculations on Polymarket order-book depth. Requires only the published formulas.

### 1.4 Hanson: "Logarithmic Market Scoring Rules for Modular Combinatorial Information Aggregation" (SEARCH-VERIFIED)
- **Author:** Robin Hanson
- **Date:** Journal of Prediction Markets 1(1), pp. 3–15, 2007. DOI 10.5750/jpm.v1i1.417. An earlier working paper dated January 2002 exists (SEARCH-VERIFIED).
- **URL:** https://ideas.repec.org/a/buc/jpredm/v1y2007i1p3-15.html
- **Method:** Market scoring rules for combinatorial events. Logarithmic rules preserve the probability of the conditioning event for conditional bets; the cost of eliciting all combinations is no more than the cost of the base pairs (abstract summary).
- **Limitations:** Theory. The earlier "Hanson 2003 combinatorial information market design" paper was not located; I did not verify it (UNVERIFIED).
- **Testable with public data?** The LMSR cost function is directly implementable on public order-book data for a single market. Combinatorial variant is not directly testable on Polymarket, since its markets are not in LMSR form.

### 1.5 Gebele & Matthes: "Semantic Non-Fungibility and Violations of the Law of One Price in Prediction Markets" (ABS-VERIFIED)
- **Authors:** Jonas Gebele, Florian Matthes
- **Date:** arXiv 2601.01706, 2026-01-05. https://arxiv.org/abs/2601.01706
- **Data:** Cross-platform aligned events. The abstract refers to "over 100,000 events across ten venues from 2018 to 2025" [SEARCH-VERIFIED from snippet; not confirmed from abstract text, which was truncated].
- **Method:** Semantic alignment framework: natural-language descriptions, resolution semantics and temporal scope. Human-validated matching.
- **Key finding:** Cross-platform mispricings persist, attributed to structural limits on enforcing arbitrage rather than informational disagreement (abstract text).
- **Limitations:** Matching method may miss events. No exact arb P&L found in the abstract (not found).
- **Testable with public data?** Partially. The matching method is reproducible on public event text. Kalshi and Polymarket public listings are needed; Polymarket is blocked from this machine.

### 1.6 Cross-platform arbitrage (Polymarket vs Kalshi): gap
- No peer-reviewed quantitative Polymarket-Kalshi arbitrage study found. Vendor and hobby writeups (DEV Community, Apify actors, a Devpost project reporting a 6% match rate and 18 matched markets) are [3P] only and not used as evidence.

---

## 2. Polymarket market efficiency, calibration and forecasting accuracy

### 2.1 Tsang & Yang: "The Anatomy of a Blockchain Prediction Market: Polymarket in the 2024 U.S. Presidential Election" (ABS-VERIFIED)
- **Authors:** Kwok Ping Tsang, Zichao Yang
- **Date:** arXiv 2603.03136, 2026-03-03. https://arxiv.org/abs/2603.03136
- **Data:** Complete on-chain settlement ledger of Polymarket's 2024 US presidential election markets, 249 markets.
- **Method:** Transaction-level decomposition separating turnover from net inflow, because the platform mints and burns outcome shares inside trades. Corrected price impact.
- **Key quantitative findings (quoted from abstract):** "in October it reports \$391 million of Trump-market turnover against \$958 million of naive volume." "moving the October forecast by five percentage points cost \$9.1 million rather than \$15.6 million." "The overstatement holds across 249 markets and is largest in thin, young ones."
- **Limitations:** One election; one month focus. Turnover definition depends on the mint/burn accounting.
- **Testable with public data?** Yes, strongly. Uses the public on-chain ledger. Reproduction requires Polygon chain access, which I did not test here.

### 2.2 Dubach: "The Anatomy of a Decentralized Prediction Market: Microstructure Evidence from the Polymarket Order Book" (ABS-VERIFIED)
- **Author:** Philipp D. Dubach
- **Date:** arXiv 2604.24366, 2026-04-27. https://arxiv.org/abs/2604.24366
- **Data:** Continuous tick-level archive of the public order-book feed, 30 billion events over 52 days, joined to the on-chain trade record. Pre-registered stratified panel of 600 markets.
- **Method:** Eight stylized facts, including a longshot spread premium, depth profile, maker-wallet concentration, and a self-counterparty wash share.
- **Key quantitative findings (quoted from abstract):** "a self-counterparty wash share with median 1% and a 22% upper tail." The paper compares this to Cong et al. (2023)'s 25–70% range for unregulated crypto venues and calls it "a sanity bound, not an apples-to-apples reference."
- **Limitations:** 52-day window. The feed alone does not reveal trade direction (SEARCH-VERIFIED).
- **Testable with public data?** Yes. Uses public feed and on-chain trades; the 52-day archive is the author's, so a fresh archive would be required.

### 2.3 Qin & Yang: "Polymarket-v1 Database" (ABS-VERIFIED)
- **Authors:** Boka Qin, Rui Yang
- **Date:** arXiv 2606.04217, 2026-06-02. https://arxiv.org/abs/2606.04217
- **Data:** Complete on-chain trade archive of Polymarket's first-generation CTF Exchange on Polygon, 2022-11-21 to 2026-04-28; 1.20 billion trade records, 1.30 million markets, $61 billion nominal volume.
- **Method:** Ground-truth aggressor direction from the settlement layer; benchmarks of tick rule and bulk volume classification.
- **Key quantitative findings (quoted from abstract):** "the tick rule and bulk volume classification achieve near-random aggregate accuracy (49.83% and 50.51%)". The abstract also links toxic order flow (VPIN) to higher forecast errors (Brier scores), per snippet.
- **Limitations:** V1 contracts only; the V2 migration is not covered. Dataset availability/location not confirmed (not found).
- **Testable with public data?** Yes. This is the most directly usable dataset found for replication, if it is downloadable. Access route not confirmed.

### 2.4 Cutting, Hughes-Berheim, Johnson, Baroud, Goldstein: "Are Betting Markets Better than Polling in Predicting Political Elections?" (ABS-VERIFIED for metadata; claims SEARCH-VERIFIED)
- **Date:** arXiv 2507.08921, 2025-07-11. https://arxiv.org/abs/2507.08921
- **Claim (search snippet):** Polymarket outperformed polls for the 2024 result, especially in swing states. The paper also cites a 95% Trump-win Polymarket figure before election-day midnight, sourced to social media (quoted in the snippet, treat as [3P]).
- **Limitations:** Abstract not read in full; method not confirmed.
- **Testable with public data?** Requires the price history and poll averages for the same markets. Polymarket price history is needed (blocked here).

### 2.5 Crane & Strumpf: "Diversity, Efficiency, and Incentives in Political Prediction Markets" (ABS-VERIFIED for metadata)
- **Date:** arXiv 2610.28277, 2026-10-20. https://arxiv.org/abs/2610.28277
- **Relevance:** Snippet distinguishes accuracy (distance to outcome) from calibration (alignment of stated probabilities with frequencies), and notes a poorly calibrated forecast can be accurate. Use it as a methods reference. Abstract content not fetched.

### 2.6 Le: "Decomposing Crowd Wisdom: Domain-Specific Calibration Dynamics in Prediction Markets" (ABS-VERIFIED for metadata)
- **Author:** Nam Anh Le
- **Date:** arXiv 2602.19520, 2026-02-23. https://arxiv.org/abs/2602.19520
- **Relevance:** Domain-specific calibration. Abstract content not fetched.

### 2.7 Yushkov: "Model Edge or Model Miscalibration? A Prospective Test on Polymarket Tennis" (ABS-VERIFIED)
- **Author:** Dmitrii Yushkov
- **Date:** arXiv 2612.08019, 2026-10-02. https://arxiv.org/abs/2612.08019
- **Data:** Live ensemble forecasts logged before resolution, April–June 2026; 5,498 resolved observations.
- **Key findings (quoted from abstract):** "The market is calibrated before play; the live ensembles are not." "No taker strategy earns a gross return significantly above ze[ro]" (abstract cut off in the fetch).
- **Limitations:** Tennis only; narrow sample.
- **Testable with public data?** Yes. Uses the public price feed, which needs live access, so replication requires fresh collection.

### 2.8 Page & Clemen: "Do Prediction Markets Produce Well-Calibrated Probability Forecasts?" (SEARCH-VERIFIED)
- **Authors:** Lionel Page, Robert T. Clemen
- **Date:** Economic Journal 123(568), pp. 491–513, May 2013. DOI 10.1111/j.1468-0297.2012.02561.x. https://ideas.repec.org/a/ecj/econjl/v123y2013i568p491-513.html
- **Key finding (abstract summary):** Prediction markets are reasonably well calibrated near resolution; prices are "significantly biased for events further away." Favourite-longshot pattern with underpricing of favourites and overpricing of longshots (as cited by later work).
- **Limitations:** Old, screened sample (per secondary summary, not checked).
- **Testable with public data?** Yes. Calibration vs time-to-resolution can be computed directly on Polymarket resolved-market histories.

### 2.9 Rothschild: "Forecasting Elections: Comparing Prediction Markets, Polls, and Their Biases" (SEARCH-VERIFIED)
- **Author:** David Rothschild
- **Date:** Public Opinion Quarterly 73(5), pp. 895–916, 2009. https://typeset.io/pdf/forecasting-elections-comparing-prediction-markets-polls-and-3x8s1z0o7m.pdf (PDF copy; primary DOI not checked).
- **Key finding (abstract summary):** Uses the 2008 US election to compare accuracy of polls and prediction markets after adjusting for each source's known biases. Notes raw prices show favourite-longshot bias.
- **Testable with public data?** Method only. Requires historical poll averages and market prices.

### 2.10 Clinton & Huang: Vanderbilt study of Polymarket, Kalshi, PredictIt and IEM in the 2024 election (PRESS-ONLY; UNVERIFIED primary)
- **Title (per search):** "Prediction Markets? The Accuracy and Efficiency of $2.4 Billion in the 2024 Presidential Election."
- **Platform:** Polymarket, Kalshi, PredictIt (and IEM in the later version).
- **Reported numbers, earlier version (~2,500 markets, five weeks) [3P]:** "93% accuracy for PredictIt, 78% for Kalshi and 67% for Polymarket."
- **Later version [3P]:** adds IEM; reports 86% of markets outperformed a coin flip; after adjusting for market type, Kalshi and Polymarket are not significantly different.
- **Caveat:** Clinton says "the point of our paper was not really about accuracy at all." These are per-market accuracy counts, not calibration.
- **Primary:** SocArXiv, RePEc record osf:socarx:d5yx2 (not fetched).
- **Testable with public data?** Partly. Needs per-market settlement results and prices.

---

## 3. Trader profitability and behaviour (Polymarket and Kalshi)

### 3.1 Bürgi, Deng, Whelan: "Makers and Takers: The Economics of the Kalshi Prediction Market" (SEARCH-VERIFIED; IDEAS title and abstract checked)
- **Authors:** Constantin Bürgi, Wanying Deng, Karl Whelan (per search; the IDEAS author metadata did not parse).
- **Versions:** UCD WP25/19 (July 2025); CESifo WP 12122 (Sept 2025); CEPR DP 20631 (IDEAS listing, https://ideas.repec.org/p/cpr/ceprdp/20631.html); GWU WP 2026-001 "Makers or Takers" (Feb 2026, per search).
- **Data:** Transaction-level data, "over 300,000 contracts" (abstract quote).
- **Key findings (abstract quote):** "Contract prices are informative and become more accurate as markets approach closing, but they display a clear favorite–longshot bias: low-price contracts win far less often than required to break even after fees, while high-price contracts win more often and yield small positive returns." "Makers earn higher returns than Takers, but returns for both exhibit a favorite–longshot pattern."
- **Limitations:** Pre-2025 Kalshi fee structure (charged takers, not makers), per search summary. Kalshi-only, not Polymarket.
- **Testable with public data?** Yes in method. The maker/taker split is only identifiable if Polymarket's CLOB exposes maker/taker flags on trades. Not verified for Polymarket.

### 3.2 French whale (Théo), 2024 election (PRESS-ONLY; no academic paper found)
- **Press reports [3P]:** about $30m on pro-Trump positions. Chainalysis estimated net profit of $78.7m across nine linked accounts. A later Fox Business report gives Chainalysis at about $84m, not $48m, so figures vary across sources.
- **Polymarket statement [3P]:** "taking a directional position based on personal views of the election."
- **Primary:** Chainalysis analysis (URL not located in search; UNVERIFIED).
- **Testable with public data?** Yes. Wallet clustering and P&L from the on-chain ledger, e.g. using the Qin & Yang dataset (2.3). The Chainalysis method is not public.

### 3.3 Ibrahim & Zaki: "Price Dislocations, News Citations, and Epistemic Leverage on Polymarket" (ABS-VERIFIED)
- **Authors:** Hazem Ibrahim, Yasir Zaki
- **Date:** arXiv 2609.06005, 2026-09-05. https://arxiv.org/abs/2609.06005
- **Data:** 173.7 million signed Polymarket trades linked to 6,990 news articles (2024–2025).
- **Key findings (abstract):** 44,976 price dislocations (≥5 percentage-point moves backed by concentrated one-sided trading). LLM-based matcher extracts 1,582 odds-quoting sentences and attributes 918 to a specific market.
- **Snippet only:** median realized impact of about $21.8K to move a token five points, on a selected sample the authors flag as a limitation.
- **Testable with public data?** Yes. Trade data is on-chain; news matching is reproducible in principle but needs an LLM.

---

## 4. Wash trading and manipulation

### 4.1 Sirolly, Ma, Kanoria, Sethi: "Network-Based Detection of Wash Trading" (PRESS-ONLY; no arXiv record found)
- **Authors:** Allen Sirolly, Hongyao Ma, Yash Kanoria, Rajiv Sethi.
- **Date:** dated 2025-11-06 in a third-party PDF copy; Columbia press coverage 2025-11-07 (SEARCH-VERIFIED).
- **Press URL:** https://business.columbia.edu/faculty/press/polymarket-volume-inflated-artificial-activity-study-finds
- **Key findings [3P, press/PDF]:** "nearly 25% of Polymarket's historical volume fits a wash-trading pattern"; flags 14% of 1.26 million wallets that ever traded; Sports 45% of all-time volume vs Election 17%; activity peaked near 60% of volume in December 2024 and was about 20% by early October 2025.
- **Method:** Iterative unsupervised network procedure. Starts with wallets that repeatedly close their positions, then redistributes scores across volume-weighted counterparties.
- **Limitations:** Primary paper not found. The third-party PDF is hosted at gamblingharm.org and should be checked against a Columbia copy before citing.
- **Testable with public data?** Yes in method. The network procedure needs complete trade-level wallet data; the on-chain ledger (2.3) is the likely source.

### 4.2 Cong, Li, Tang, Yang: "Crypto Wash Trading" (ABS-VERIFIED for metadata)
- **Authors:** Lin William Cong, Xi Li, Ke Tang, Yang Yang (author order varies across sources).
- **Date:** arXiv 2108.10984, 2021-08-24. Management Science 69(11), pp. 6427–6454, 2023. https://arxiv.org/abs/2108.10984
- **Data:** Trade data from 29 cryptocurrency exchanges.
- **Method:** Statistical tests on trade-size patterns: first-significant-digit distribution, size rounding, transaction tail distribution.
- **Key finding (SEARCH-VERIFIED from summary):** unregulated exchanges showed wash trading averaging "over 70% of the reported volume."
- **Testable with public data?** Yes. The trade-size tests are cheap to run on Polymarket trade sizes once the on-chain data is available.

### 4.3 Thin-market price impact (see Tsang & Yang 2.1 and Qin & Yang 2.3)
- **Li, Chaliasos, Xu: "A Portfolio Underwriting AMM for Tail Liquidity in Rare-Event Prediction Markets"** (ABS-VERIFIED for metadata, arXiv 2611.41626, 2026-11-30). Snippet: markets with at least $100K of resting liquidity are deep; the other 514 are thin, with 10K shares costing 6.6 times mid at the median, and 27 markets cannot fill that order. Design-oriented, not neutral.
- **Jörnell, Perez, Saguillo** (IMDEA Networks): new-market thinness and category spread/price-impact comparisons (SEARCH-VERIFIED; arXiv ID not confirmed, UNVERIFIED).

---

## 5. Market microstructure, statistical arbitrage and insider trading

### 5.1 Nechepurenko: "ForesightFlow: An Information Leakage Score Framework for Prediction Markets" (ABS-VERIFIED for metadata)
- **Author:** Maksym Nechepurenko
- **Date:** arXiv 2605.00493, 2026-05-01. https://arxiv.org/abs/2605.00493
- **Method (SEARCH-VERIFIED):** Information Leakage Score as a decomposition of the Brier score, combined with microstructure measures and on-chain wallet features. Validation set maps eight publicly documented insider episodes to Polymarket market IDs.
- **SSRN version:** https://papers.ssrn.com/abstract=6687441. Fetch returned HTTP 302 from this machine; contents not verified.
- **Limitations:** Mostly deadline-resolved markets; preprint, not peer reviewed.
- **Testable with public data?** Yes. The validation mapping gives the labelled events needed to test the score.

### 5.2 Nechepurenko: "Per-Market Information Leakage and Order-Flow Skill: Two Methodological Lenses on Informed Trading in Decentralized Prediction Markets" (ABS-VERIFIED for metadata)
- **Date:** arXiv 2605.02287, 2026-05-04. https://arxiv.org/abs/2605.02287
- **Relevance:** Second methodological lens on the same topic. Abstract not fetched.

### 5.3 Yang thesis on NBA insider trading detection (UNVERIFIED)
- escholarship record: https://escholarship.org/content/qt67x6v3qd/qt67x6v3qd.pdf. Claims ML on on-chain Polymarket data isolates insider trading in NBA markets (snippet only). Not opened.

### 5.4 Statistical arbitrage, mean reversion and correlation on Polymarket
- **Not found.** The searches did not return a peer-reviewed study on mean reversion or cross-market correlation for Polymarket. The Clinton & Huang summary (2.10) reports negative serial correlation in 58% of national presidential markets [3P, press only].

---

## 6. Classic foundations

### 6.1 Wolfers & Zitzewitz: "Prediction Markets" (SEARCH-VERIFIED)
- **Date:** Journal of Economic Perspectives 18(2), pp. 107–126, Spring 2004. NBER WP 10504 (May 2004). https://econpapers.repec.org/RePEc:aea:jecper:v:18:y:2004:i:2:p:107-126
- **Key finding (NBER abstract):** "market-generated forecasts are typically fairly accurate and often beat moderately sophisticated benchmarks."

### 6.2 Wolfers & Zitzewitz: "Interpreting Prediction Market Prices as Probabilities" (SEARCH-VERIFIED)
- **Date:** NBER WP 12200 (2006); CEPR DP 5676; FRBSF WP 2006-11; IZA DP 2092. https://www.nber.org/papers/w12200 (NBER returns 403 here; listing via econpapers/IDEAS).
- **Key finding (summary):** Sufficient conditions under which prices equal mean beliefs. Trading is mainly driven by risk aversion and the belief distribution; prices are "usually close to the mean beliefs of traders", though "sometimes biased".

### 6.3 Manski: "Interpreting the Predictions of Prediction Markets" (SEARCH-VERIFIED)
- **Date:** Economics Letters 91(3), pp. 425–429, 2006. NBER WP 10359 (2004). https://ideas.repec.org/a/eee/ecolet/v91y2006i3p425-429.html
- **Key finding (summary):** Under risk-neutral price-taking with heterogeneous beliefs, price does not identify belief dispersion, but partially identifies the mean. Most traders have beliefs above price when price is above 0.5, and below price when below 0.5.

### 6.4 Snowberg & Wolfers: "Explaining the Favorite-Longshot Bias: Is It Risk-Love or Misperceptions?" (SEARCH-VERIFIED)
- **Date:** Journal of Political Economy 118(4), pp. 723–746, August 2010. NBER WP 15923 (April 2010). https://www.nber.org/papers/w15923
- **Data:** 5,610,580 US horse race starts, 1992–2001, including exacta, quinella and trifecta pools.
- **Key finding (summary):** The data favour the behavioural account (misperception of probabilities) over risk-love.

### 6.5 Hanson LMSR (see 1.4) and Chen & Pennock (see 1.3)

---

## GitHub repositories and replication code

No official replication repository for Saguillo et al. (2508.03474) was found. The arXiv "Code, Data and Media" section was not checked directly.

Third-party projects, not verified against any paper's methods (SEARCH-VERIFIED for existence only):
- https://github.com/tufstraka/polybot: multi-market arbitrage bot with an arbitrage_detector module. README says opportunities are rare and small.
- https://github.com/seralifatih/pm-arbitrage: checks multi-outcome sums and filters for pure arbitrage after fees (linked from a Dev.to post).
- https://github.com/realfishsam/prediction-market-arbitrage-bot: educational Polymarket-Kalshi matching bot.

Recommended next step: check the arXiv 2508.03474 code links and the authors' GitHub profiles, and search GitHub for the Polymarket-v1 database and for Kalshi trade-data replication code.

---

## Final table

| Source | Year | Platform | Method | Key finding | Replicable? |
|---|---|---|---|---|---|
| Saguillo et al., arXiv 2508.03474 | 2025 | Polymarket (on-chain order book) | Heuristic reduction + condition-level arbitrage check | "40 million USD of profit extracted" | Yes, if on-chain order-book data is available |
| Kroer et al., arXiv 1606.02825 | 2016 | Yahoo! NCAA market (historic) | IP oracle + Frank-Wolfe + Bregman projection | Arbitrage-free market making is tractable | Algorithm yes; data availability unconfirmed |
| Chen & Pennock, arXiv 1206.5252 (UAI 2007) | 2007 | Theory | Bounded-loss market makers | LMSR = negative exponential utility MM; loss bound (N-1)/(2N²ρ) | Formulas yes |
| Hanson, JPM 1(1) | 2007 | Theory | Logarithmic market scoring rule for combinatorial events | Modular combinatorial elicitation at no extra cost per combination | LMSR cost function yes |
| Gebele & Matthes, arXiv 2601.01706 | 2026 | Cross-platform (10 venues) | Semantic event alignment | Law of One Price violations persist; structural, not informational | Partly; needs Kalshi/Polymarket listings |
| Tsang & Yang, arXiv 2603.03136 | 2026 | Polymarket (on-chain) | Turnover decomposition, corrected price impact | Oct turnover $391M vs $958M naive; 5pp move $9.1M vs $15.6M | Yes, on-chain ledger |
| Dubach, arXiv 2604.24366 | 2026 | Polymarket (order-book feed + on-chain) | Tick-level microstructure, 600-market panel | Self-trade wash share median 1%, 22% upper tail | Yes, with feed archive |
| Qin & Yang, arXiv 2606.04217 | 2026 | Polymarket V1 on-chain | Aggressor-direction ground truth, classifier benchmarks | Tick rule 49.83%, BVC 50.51% accuracy | Yes, if dataset is accessible |
| Cutting et al., arXiv 2507.08921 | 2025 | Polymarket, polls (2024) | Market vs poll comparison | Claims Polymarket beat polls (abstract not read) | Needs price history |
| Crane & Strumpf, arXiv 2610.28277 | 2026 | Political markets | Accuracy vs calibration framework | Not extracted | Methods only |
| Le, arXiv 2602.19520 | 2026 | Prediction markets | Domain-specific calibration | Not extracted | Unknown |
| Yushkov, arXiv 2612.08019 | 2026 | Polymarket tennis | Prospective live forecast test | Market calibrated pre-play; models not; no taker strategy earns significantly above zero gross | Needs live collection |
| Page & Clemen, EJ 2013 | 2013 | Multiple prediction markets | Calibration vs time to resolution | Well calibrated near resolution; biased far out | Yes, on resolved markets |
| Rothschild, POQ 2009 | 2009 | Election markets, polls (2008) | Bias-adjusted comparison | Compares accuracy after adjusting biases | Needs poll and price data |
| Clinton & Huang, SocArXiv (Vanderbilt) | 2025–26 | PredictIt, Kalshi, Polymarket, IEM | Per-market accuracy | Press: 93% / 78% / 67% (earlier); 86% > coin (later) | Partly; primary UNVERIFIED |
| Bürgi, Deng, Whelan, CEPR DP 20631 | 2025 | Kalshi | Maker/taker model, transaction data | Favorite-longshot bias; longshots lose after fees; makers earn more | Method yes; Polymarket maker flags unverified |
| Ibrahim & Zaki, arXiv 2609.06005 | 2026 | Polymarket + news | Price dislocation detection, LLM matching | 44,976 dislocations; 173.7M trades | Yes, on-chain + LLM matcher |
| Sirolly et al. (Columbia) | 2025 | Polymarket | Network wash-trade detection | ~25% of volume wash-like (press) | Yes in method; primary PDF to confirm |
| Cong et al., arXiv 2108.10984 | 2021/2023 | 29 crypto exchanges | Trade-size digit and rounding tests | Wash trading >70% of volume on unregulated venues | Yes, tests are cheap |
| Li, Chaliasos, Xu, arXiv 2611.41626 | 2026 | Polymarket order books | Tail-liquidity AMM design | 514 thin markets; 10K shares cost 6.6x mid | Design paper |
| Nechepurenko, arXiv 2605.00493 | 2026 | Polymarket (insider cases) | Information Leakage Score on Brier decomposition | Validation on eight documented insider episodes | Yes, labelled set given |
| Nechepurenko, arXiv 2605.02287 | 2026 | Decentralized markets | Two methodological lenses | Not extracted | Unknown |
| Wolfers & Zitzewitz, JEP 2004 | 2004 | Classic | Survey | Markets often beat sophisticated benchmarks | Conceptual |
| Wolfers & Zitzewitz, NBER 12200 | 2006 | Theory | Conditions for prices = mean beliefs | Prices usually near mean beliefs | Conceptual |
| Manski, Econ Letters 2006 | 2006 | Theory | Partial identification | Mean belief partially identified; price is midpoint | Conceptual |
| Snowberg & Wolfers, JPE 2010 | 2010 | US horse racing | Risk-love vs misperception tests | Misperception account favoured | Yes, public racing data |

---

## Open questions and things I could not verify

1. Saguillo et al. code and data release: not checked on arXiv.
2. Kroer et al. 2016 dataset availability (Yahoo NCAA 2010): not confirmed.
3. Hanson 2003 "combinatorial information market design" paper: not located.
4. Clinton & Huang (Vanderbilt): primary paper not fetched; figures are press-reported and differ between versions.
5. Sirolly et al. wash-trading paper: no arXiv record; numbers are from press and a third-party PDF.
6. The Théo whale profit estimates conflict across sources ($78.7m vs about $84m). Chainalysis primary not located.
7. Bürgi, Deng, Whelan author metadata not parsed from IDEAS; author names taken from search.
8. Polymarket V2 contracts and CLOB migration: no source covering the 2026 migration was reviewed. All Polymarket-specific findings here cover V1 or earlier periods. Polymarket domains were unreachable, so no live API probe was done.
9. NBER pages returned HTTP 403 to curl; NBER entries are verified through econpapers/IDEAS listings and search snippets only.
10. Several recent arXiv papers (Cutting et al., Crane & Strumpf, Le, Nechepurenko 2605.02287, Li et al.) were verified at metadata level only; their findings should be read in full before use.
11. Replicability claims are inferences [INF] from abstracts. No data was downloaded and no Polymarket endpoint was tested.
