"""The time periods wallets are judged in, and why they look like this.

Skill has to be tested out of sample, so the recent window is cut in two with a gap:

  p1  recent_2026 orders before 2026-11-19 00:00 UTC        (the "learn" period)
  gap 2026-11-19 .. 2026-11-20                               (dropped from both)
  p2  recent_2026 orders from 2026-11-20 00:00 UTC           (the "test" period)

The gap is the longest markout horizon (24 h): an order late in p1 would otherwise have a 24 h
markout measured with prices from p2, which would let p2 data leak into a p1 score. With the gap
every p1 markout is fully known by the time p2 starts. `election_2024` (two months in autumn 2024)
is its own case-study period, `p2_new` is p2 restricted to markets that opened after p2 began
(a stricter test: no market is shared with p1), and `recent_2026` is the whole recent window,
used for the website's
default feed only (never for the persistence test).

Each period's scores use that period's data only (the one exception is the unusual-trader model,
which is fitted on p1 and then applied to every period, i.e. it only ever sees the past).
"""

from __future__ import annotations

from undercurrent.config import WINDOW_BOUNDS, _unix

P1_END = _unix("2026-11-19")
P2_START = _unix("2026-11-20")
PERIODS = ("p1", "p2", "p2_new", "election_2024", "recent_2026")
PERIOD_LABELS = {
    "p1": "Recent 2026, part 1 (to 19 Nov)",
    "p2": "Recent 2026, part 2 (from 20 Nov)",
    "p2_new": "Part 2, markets opened after 20 Nov",
    "election_2024": "Election 2024",
    "recent_2026": "Recent 2026 (all)",
}
# A wallet counts as new to the data when its first fill is this long after its window opened
# (a wallet active the day before the data starts would otherwise look "fresh").
FRESH_AFTER_S = 3 * 86400
DATA_START = min(a for a, _ in WINDOW_BOUNDS.values())


def period_start_end(period: str) -> tuple[int, int]:
    """[start, end) of the orders a period contains (unix seconds)."""
    e0, e1 = WINDOW_BOUNDS["election_2024"]
    r0, r1 = WINDOW_BOUNDS["recent_2026"]
    return {"p1": (r0, P1_END), "p2": (P2_START, r1), "p2_new": (P2_START, r1),
            "election_2024": (e0, e1),
            "recent_2026": (r0, r1)}[period]
