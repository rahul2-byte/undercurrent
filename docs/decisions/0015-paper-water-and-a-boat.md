# 0015: Paper-cut water, a boat, and the layout of a prediction market

Replaces the look in [0014](0014-monochrome-redesign.md). Its rules on wording and "findings first" still hold.

## Decision
- **Layout of a prediction market.** White pages, two rows of navigation with search, market cards, one plain line chart, an evidence panel where a trading site has its order box. Visitors who know Polymarket or Kalshi can read it at once. No logo, colour value or text is copied from either.
- **Pictures made from data.** Each market's picture is its own history in three flat layers: sky, water (the price of Yes) and ground (money traded, square root). The same three tones are used in the time charts.
- **One colour code.** Blue is ours, grey the simple alternative, light blue a variant of ours, amber wash-like volume and look-alikes. Green, brown and red only colour short answers (Yes, A little, No). Every mark also has its label and value in words.
- **One character.** A paper boat shows how well a finding held up (floats, sits low, sunk), rides the price on charts and waits on empty pages. It never appears without one of these meanings, except in the footer.
- **Findings are questions with answers**, written once in `web/src/components/eval/findings.tsx`, so the overview and the results page cannot disagree.

## Why
The black-and-white look was accurate but hard to scan, and looked like no product anybody knows. The new one borrows a familiar layout and puts all its personality into two things that carry information.

## Cost
- Geist (OFL) replaces IBM Plex, both self-hosted through @fontsource.
- Ten market cards cost three small API requests each.
- The square-root scale for money makes quiet days visible and understates peaks; exact values are on the market page.
