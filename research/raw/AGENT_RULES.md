# Shared rules for research agents (Polymarket feasibility study, 2026-12-17)

- RESEARCH ONLY. Do not create repos, apps, API clients, collectors or schemas. Small read-only probes with curl are fine.
- Polymarket domains (polymarket.com, docs.polymarket.com, gamma-api., clob., data-api., ws-subscriptions-clob.) are DNS-blocked
  from this machine (Indian ISP sinkhole). NEVER try to bypass: no VPNs, proxies, alternate DNS/DoH, --resolve, translation
  or CORS proxies, jina/reader proxies, or "save page now" on archive.org. Allowed: GitHub (repos, raw files, API),
  EXISTING Wayback Machine snapshots (web.archive.org/web/<timestamp>/<url>, CDX index), WebSearch result snippets,
  and any other site that is reachable normally.
- WebSearch is a deferred tool: load it first with ToolSearch query "select:WebSearch". If it is missing or denied, say so
  in your report and continue with curl. Fetch pages with curl (zsh: always single-quote URLs). There is no WebFetch.
- Today is 2026-12-17. Your training data may be stale: Polymarket migrated to "V2" contracts/CLOB in 2026, and the old Goldsky
  subgraphs are deprecated. Prefer the newest sources; record the date of every source.
- Cite a URL for every factual claim. Tag each claim: [DOC] official documentation/source code, [OBS] you observed it in a
  live response, [3P] third-party claim, [INF] your inference. Never invent rate limits, record caps or historical depth;
  write "not found" instead.
- Save your findings as Markdown at the path given in your task. Your final reply: the path, a summary of at most 250
  words, and a list of open questions / things you could not verify.
