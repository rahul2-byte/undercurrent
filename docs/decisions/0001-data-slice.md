# 0001: Data slice, two windows and row-group download

## Context
The public dataset `SII-WANGZJ/Polymarket_data` holds every Polymarket trade: `trades.parquet`
is 51 GB and 1.4 billion rows. A laptop project does not need all of it, and downloading all
of it would be slow and wasteful.

## Decision
- Use two windows (UTC): `election_2024` = 2024-10-01 to 2024-12-01 (the US election, a
  well-known period with clear stories to test detectors on) and `recent_2026` = 2026-10-15 to
  2026-12-13 (the newest data, closest to what the site would show live).
- Download only the Parquet row groups whose min/max timestamps overlap a window, using HTTP
  range requests, and drop rows outside the windows. Each row group becomes one `part-*.parquet`
  file, so a failed download resumes where it stopped. The release tag `v2026-12-14` is pinned.

## Consequences
- About 5 GB on disk instead of 51 GB. Everything is reproducible from the pinned release.
- Two separated windows make a natural train/test split for later models (older vs newer).
- A market that spans both windows has trades in both; stats treat it as one market.
- Parts arrive over time, so the warehouse can be rebuilt on whatever has been downloaded.
