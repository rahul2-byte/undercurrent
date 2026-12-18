"""A polite GDELT DOC 2.0 client: one connection, throttled, backs off on 429, disk-cached.

Why this shape: GDELT allows about one request per 5 seconds and answers HTTP 429 (with a plain
text message) when asked faster. We send one request at a time, at least 6 s apart (config
MIN_INTERVAL_S), double the wait after each 429, and never run two passes at once (an exclusive
file lock on the cache folder). Every answer is cached on disk, keyed by query + window, so a
rerun costs nothing and an interrupted run resumes where it stopped.

`seendate` is when GDELT's crawler *saw* the article (15-minute batches), not when it was
published; publication is at or before it. See docs/methods/explainer.md for how that enters the
lead-time rule.
"""

from __future__ import annotations

import fcntl
import hashlib
import json
import time
import urllib.error
import urllib.parse
import urllib.request
from collections.abc import Iterator
from contextlib import contextmanager
from datetime import UTC, datetime
from pathlib import Path

from undercurrent import config

API = "https://api.gdeltproject.org/api/v2/doc/doc"
MIN_INTERVAL_S = 6.0
MAX_INTERVAL_S = 30.0
MAX_RECORDS = 250  # the API maximum
BACKOFF_START_S = 30.0
MAX_BACKOFF_S = 120.0
MAX_RETRIES_429 = 5
USER_AGENT = "undercurrent-research/0.1 (local portfolio project)"


def fmt_dt(ts: int) -> str:
    return datetime.fromtimestamp(ts, UTC).strftime("%Y%m%d%H%M%S")


def parse_seendate(s: str) -> int | None:
    """'20261101T143000Z' -> unix seconds."""
    try:
        return int(datetime.strptime(s, "%Y%m%dT%H%M%SZ").replace(tzinfo=UTC).timestamp())
    except (ValueError, TypeError):
        return None


def cache_key(query: str, start_ts: int, end_ts: int) -> str:
    raw = f"{query}|{fmt_dt(start_ts)}|{fmt_dt(end_ts)}|{MAX_RECORDS}|dateasc"
    return hashlib.sha1(raw.encode()).hexdigest()


def cache_path(query: str, start_ts: int, end_ts: int) -> Path:
    key = cache_key(query, start_ts, end_ts)
    return config.news_cache_dir() / key[:2] / f"{key}.json"


class RateLimited(RuntimeError):
    pass


class GdeltClient:
    def __init__(self, min_interval: float = MIN_INTERVAL_S, opener=None, sleep=time.sleep,
                 clock=time.monotonic, log=None):
        self.base_interval = min_interval
        self.min_interval = min_interval  # grows after a 429, shrinks back after successes
        self._log = log or (lambda m: None)
        self._open = opener or self._urlopen
        self._sleep = sleep
        self._clock = clock
        self._last = -1e9
        self.n_requests = 0
        self.n_429 = 0
        self.n_cached = 0

    @staticmethod
    def _urlopen(url: str) -> tuple[int, str]:
        req = urllib.request.Request(url, headers={"User-Agent": USER_AGENT})
        try:
            with urllib.request.urlopen(req, timeout=60) as r:
                return r.status, r.read().decode("utf-8", "replace")
        except urllib.error.HTTPError as e:
            return e.code, e.read().decode("utf-8", "replace")

    def _wait(self) -> None:
        gap = self.min_interval - (self._clock() - self._last)
        if gap > 0:
            self._sleep(gap)

    def request(self, query: str, start_ts: int, end_ts: int) -> tuple[int, str]:
        """One throttled request; retries only on 429, with doubling waits."""
        params = {"mode": "artlist", "format": "json", "maxrecords": MAX_RECORDS,
                  "sort": "dateasc", "startdatetime": fmt_dt(start_ts),
                  "enddatetime": fmt_dt(end_ts), "query": query}
        url = API + "?" + urllib.parse.urlencode(params, quote_via=urllib.parse.quote)
        wait = BACKOFF_START_S
        for _ in range(MAX_RETRIES_429 + 1):
            self._wait()
            status, body = self._open(url)
            self._last = self._clock()
            self.n_requests += 1
            if status != 429 and not body.lstrip().startswith("Please limit requests"):
                self.min_interval = max(self.base_interval, self.min_interval * 0.9)
                return status, body
            self.n_429 += 1
            # be politer after being told off: widen the normal spacing too (capped at 30 s)
            self.min_interval = min(MAX_INTERVAL_S, self.min_interval * 1.5)
            self._log(f"429 from GDELT; waiting {wait:.0f}s, spacing now "
                      f"{self.min_interval:.0f}s")
            self._sleep(wait)
            wait = min(wait * 2, MAX_BACKOFF_S)
        raise RateLimited("GDELT kept answering 429; stop and resume later")

    def search(self, query: str, start_ts: int, end_ts: int) -> dict:
        """Cached search. Returns {articles: [...], truncated, error, cached}."""
        path = cache_path(query, start_ts, end_ts)
        if path.exists():
            self.n_cached += 1
            return {**json.loads(path.read_text()), "cached": True}
        status, body = self.request(query, start_ts, end_ts)
        res = parse_response(status, body)
        res.update(query=query, start_ts=start_ts, end_ts=end_ts,
                   fetched_at=int(time.time()))
        if res["error"] and status >= 500:
            return {**res, "cached": False}  # server trouble: do not cache, try again later
        path.parent.mkdir(parents=True, exist_ok=True)
        tmp = path.with_suffix(".tmp")
        tmp.write_text(json.dumps(res))
        tmp.replace(path)
        return {**res, "cached": False}


def parse_response(status: int, body: str) -> dict:
    """Turn an HTTP answer into articles. An empty body means no articles; plain text is an error
    message (for example 'phrase too short') that is cached so we do not ask again."""
    arts: list[dict] = []
    error = None
    text = body.strip()
    if status >= 400:
        error = f"HTTP {status}: {text[:200]}"
    elif text:
        try:
            data = json.loads(text)
            for a in data.get("articles", []):
                ts = parse_seendate(a.get("seendate", ""))
                if ts is None or not a.get("url"):
                    continue
                arts.append({"url": a["url"], "title": a.get("title", ""), "seen_ts": ts,
                             "domain": a.get("domain", ""), "language": a.get("language", ""),
                             "country": a.get("sourcecountry", "")})
        except json.JSONDecodeError:
            error = text[:200]
    return {"articles": arts, "truncated": len(arts) >= MAX_RECORDS, "error": error}


@contextmanager
def single_run_lock() -> Iterator[None]:
    """Refuse to run two GDELT passes at once (they would double the request rate)."""
    d = config.news_cache_dir()
    d.mkdir(parents=True, exist_ok=True)
    with open(d / ".lock", "w") as f:
        try:
            fcntl.flock(f, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError as e:
            raise SystemExit("another GDELT pass is already running (news_cache/.lock)") from e
        try:
            yield
        finally:
            fcntl.flock(f, fcntl.LOCK_UN)
