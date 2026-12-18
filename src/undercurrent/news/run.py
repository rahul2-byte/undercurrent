"""The GDELT pass: pick the moves worth a news search, query them one at a time, cache.

Which moves: GDELT's DOC API only reaches back about 3 months, so only moves in the recent_2026
window can be searched (`DOC_COVERAGE_START`); election_2024 is out of range (decision 0010).
Within the window the moves are ranked by USD traded inside the move (money is a proxy for how
much attention the market, and so the news, had), `information` moves first and then a smaller
group of `reverted` ones as a contrast. At 6 s per request a full pass over ~4,000 moves would
take ~7 h, so `--n-info`/`--n-reverted` cap it (default 700 + 100, about 80 minutes).

The loop is resumable for free: every answer is cached on disk, so a rerun skips what is done.
"""

from __future__ import annotations

import json
import time
from datetime import UTC, datetime

from undercurrent import config
from undercurrent.explain.pack import read_base_packs
from undercurrent.news.gdelt import GdeltClient, RateLimited, single_run_lock
from undercurrent.news.queries import build_query

LOOKBACK_S = 24 * 3600
LOOKAHEAD_S = 6 * 3600
COOLDOWN_S = 120  # extra pause after the client gave up on repeated 429s
MAX_MINUTES = 90  # a pass stops by itself after this long (progress is cached)
DOC_COVERAGE_START = config.WINDOW_BOUNDS["recent_2026"][0]


def news_window(start_ts: int) -> tuple[int, int]:
    return start_ts - LOOKBACK_S, start_ts + LOOKAHEAD_S


def select_moves(packs: list[dict], n_info: int, n_reverted: int) -> list[dict]:
    """The packs to search, in the order they will be searched."""
    ok = [p for p in packs if p["move"]["window"] == "recent_2026"
          and p["move"]["start_ts"] >= DOC_COVERAGE_START]
    key = lambda p: (-p["move"]["usd_volume"], p["move_id"])  # noqa: E731
    info = sorted((p for p in ok if p["move"]["kind"] == "information"), key=key)[:n_info]
    rev = sorted((p for p in ok if p["move"]["kind"] == "reverted"), key=key)[:n_reverted]
    return info + rev


def run_pass(n_info: int = 700, n_reverted: int = 100, client: GdeltClient | None = None,
             log=print, packs: list[dict] | None = None, sleep=time.sleep,
             max_minutes: float = MAX_MINUTES) -> dict:
    packs = packs if packs is not None else read_base_packs()
    todo = select_moves(packs, n_info, n_reverted)
    client = client or GdeltClient(log=log)
    stats = {"selected": len(todo), "queried": 0, "cached": 0, "no_query": 0, "errors": 0,
             "with_articles": 0, "stopped_rate_limit": False, "stalls": 0}
    t0 = time.time()
    with single_run_lock():
        for i, p in enumerate(todo, 1):
            if time.time() - t0 > max_minutes * 60:
                stats["stopped_time_limit"] = True
                log(f"time limit of {max_minutes} min reached; rerun to continue from the cache")
                break
            m = p["move"]
            q = build_query(m["question"], m["event_title"])
            if q is None:
                stats["no_query"] += 1
                continue
            a, b = news_window(m["start_ts"])
            res = None
            stalls = 0
            while res is None:
                try:
                    res = client.search(q.query, a, b)
                except RateLimited:
                    stalls += 1
                    stats["stalls"] += 1
                    if time.time() - t0 > max_minutes * 60:
                        break
                    log(f"GDELT answers 429 to everything; pausing {COOLDOWN_S} s "
                        f"(stall {stalls})")
                    sleep(COOLDOWN_S)
            if res is None:
                stats["stopped_rate_limit"] = True
                log("GDELT keeps answering 429; stopping. Rerun later: the cache resumes it.")
                break
            stats["cached" if res["cached"] else "queried"] += 1
            stats["errors"] += bool(res["error"])
            stats["with_articles"] += bool(res["articles"])
            if i % 25 == 0 or i == len(todo):
                log(f"{datetime.now(UTC):%H:%M:%S} {i}/{len(todo)} "
                    f"requests={client.n_requests} 429s={client.n_429} cached={stats['cached']} "
                    f"errors={stats['errors']} with_articles={stats['with_articles']} "
                    f"elapsed={(time.time() - t0) / 60:.1f}min")
    stats["requests"] = client.n_requests
    stats["n_429"] = client.n_429
    stats["minutes"] = round((time.time() - t0) / 60, 1)
    out = config.news_cache_dir() / "last_pass.json"
    out.write_text(json.dumps(stats, indent=1))
    return stats
