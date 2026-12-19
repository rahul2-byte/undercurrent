"""The LLM layer through OpenRouter: same prompt, schema, validation and grounding checker as
llm.py, another transport.

Why a second provider: the user's key is an OpenRouter key, and OpenRouter serves the same model
(anthropic/claude-haiku-5.5) with structured outputs. It is a plain HTTPS POST, so the standard
library is enough and no dependency is added. `provider.require_parameters` keeps the request on
endpoints that honour `response_format`; we still validate every reply ourselves.

The key is read from the environment variable OPENROUTER_API_KEY, else from the git-ignored
.env file in the repository root. It is only ever put in the Authorization header: never logged,
never stored in a record.

Errors: 401 (bad key), 402 without Retry-After (no credit) and 403 key-budget messages stop the
run; 429, 502, 503 and the in-flight-budget 402 wait for Retry-After (or back off) and retry;
everything else is recorded for that move and the run goes on. A reply cut off at max_tokens and
a refusal are their own statuses, checked before the text is validated.

Batch: OpenRouter lists a `:batch` variant, but its request and result shapes are different
endpoints that could not be tried without a key, so it is not implemented (decision 0012).
"""

from __future__ import annotations

import json
import os
import time
import urllib.error
import urllib.request
from pathlib import Path

from undercurrent.explain import llm

URL = "https://openrouter.ai/api/v1/chat/completions"
MODEL = "anthropic/claude-haiku-5.5"
PRICE_IN_PER_M = 0.10  # USD per million tokens, models endpoint, 2026-12-19
PRICE_OUT_PER_M = 0.50
CACHE_WRITE_FACTOR = 1.25  # a cache write costs this much more than plain input
PROMPT_OVERHEAD_TOKENS = 1000  # what the provider may add around our text
CONCURRENCY = 8
TIMEOUT_S = 120
MAX_ATTEMPTS = 5
BACKOFF_START_S = 2.0
MAX_WAIT_S = 120.0
RETRY_STATUS = (408, 429, 500, 502, 503, 504, 524, 529)
ENV_FILE = Path(__file__).resolve().parents[3] / ".env"
KEY_NAME = "OPENROUTER_API_KEY"


def find_key(env_file: Path | None = None) -> str | None:
    """OPENROUTER_API_KEY from the environment, else from the .env file."""
    if os.environ.get(KEY_NAME, "").strip():
        return os.environ[KEY_NAME].strip()
    path = env_file or ENV_FILE
    if not path.is_file():
        return None
    for line in path.read_text().splitlines():
        name, sep, value = line.strip().removeprefix("export ").partition("=")
        if sep and name.strip() == KEY_NAME:
            return value.strip().strip("\"'") or None
    return None


def urllib_transport(url: str, headers: dict, body: bytes) -> tuple[int, dict, bytes]:
    req = urllib.request.Request(url, data=body, headers=headers, method="POST")
    try:
        with urllib.request.urlopen(req, timeout=TIMEOUT_S) as r:
            return r.status, dict(r.headers), r.read()
    except urllib.error.HTTPError as e:
        return e.code, dict(e.headers), e.read()


def build_body(pack: dict) -> dict:
    prm = llm.build_params(pack)
    return {
        "model": MODEL,
        "max_tokens": llm.MAX_TOKENS,
        "messages": [
            {"role": "system", "content": [{"type": "text", "text": llm.SYSTEM_PROMPT,
                                            "cache_control": {"type": "ephemeral"}}]},
            {"role": "user", "content": prm["messages"][0]["content"]},
        ],
        "response_format": {"type": "json_schema", "json_schema": {
            "name": "move_explanation", "strict": True, "schema": llm.response_schema()}},
        "reasoning": {"effort": llm.EFFORT},
        "provider": {"require_parameters": True,
                     "max_price": {"prompt": PRICE_IN_PER_M, "completion": PRICE_OUT_PER_M}},
    }


def reserve_usd(pack: dict) -> float:
    """The most one attempt can cost: a token is at least one byte, `max_tokens` bounds the reply
    and `provider.max_price` the price. Every input token is priced as a cache write."""
    tokens_in = len(json.dumps(build_body(pack)).encode()) + PROMPT_OVERHEAD_TOKENS
    return (tokens_in / 1e6 * PRICE_IN_PER_M * CACHE_WRITE_FACTOR
            + llm.MAX_TOKENS / 1e6 * PRICE_OUT_PER_M)


def reserve_with_retries(pack: dict) -> float:
    """Held back while a move is in flight: every attempt could be billed."""
    return MAX_ATTEMPTS * reserve_usd(pack)


def _retry_after(headers: dict) -> float | None:
    for k, v in headers.items():
        if k.lower() == "retry-after":
            try:
                return max(0.0, float(v))
            except ValueError:
                return None
    return None


def _usage(data: dict) -> dict:
    u = data.get("usage") or {}
    if not u:
        return {}
    cost = u.get("cost")
    if cost is None:  # not reported: price it from the token counts
        cost = ((u.get("prompt_tokens") or 0) / 1e6 * PRICE_IN_PER_M
                + (u.get("completion_tokens") or 0) / 1e6 * PRICE_OUT_PER_M)
    details = u.get("prompt_tokens_details") or {}
    return {"input_tokens": u.get("prompt_tokens"), "output_tokens": u.get("completion_tokens"),
            "cache_read_input_tokens": details.get("cached_tokens"), "cost_usd": float(cost)}


class OpenRouterClient:
    def __init__(self, key: str, transport=urllib_transport, sleep=time.sleep):
        self._headers = {"Authorization": f"Bearer {key}", "Content-Type": "application/json",
                         "X-Title": "undercurrent"}
        self._key = key
        self._post = transport
        self._sleep = sleep

    def __repr__(self) -> str:  # never show the headers
        return "OpenRouterClient(...)"

    def call_one(self, pack: dict) -> dict:
        """One move -> one stored record. Raises llm.StopRun when going on is pointless.
        Attempts that died without a cost report may have been billed, so each is counted at its
        maximum (`unreported_usd`)."""
        lost: list[int] = []
        rec = self._call(pack, lost)
        if lost:
            rec["usage"] = {**rec["usage"], "unreported_usd": len(lost) * reserve_usd(pack)}
        return rec

    def _call(self, pack: dict, lost: list[int]) -> dict:
        body = json.dumps(build_body(pack)).encode()
        wait = BACKOFF_START_S
        for attempt in range(1, MAX_ATTEMPTS + 1):
            try:
                status, headers, raw = self._post(URL, self._headers, body)
            except Exception as e:  # network trouble of many kinds
                lost.append(attempt)
                if attempt == MAX_ATTEMPTS:
                    text = f"{type(e).__name__}: {e}".replace(self._key, "[key]")
                    return self._error(pack, "connection_error", text)
                self._sleep(wait)
                wait *= 2
                continue
            try:
                data = json.loads(raw.decode("utf-8", "replace"))
            except ValueError:
                data = {}
            err = data.get("error") or {}
            if status == 200 and err:  # an error reported inside a successful response
                status = int(err.get("code") or 500) if str(err.get("code", "")).isdigit() else 500
            message = str(err.get("message") or raw[:200].decode("utf-8", "replace"))
            after = _retry_after(headers)
            if status == 200:
                return self._record(data, pack)
            if status == 401:
                raise llm.StopRun("OpenRouter rejected the key (401). Check OPENROUTER_API_KEY.")
            if status == 402 and after is None:
                raise llm.StopRun("OpenRouter says there is no credit left (402). Add credit at "
                                  "openrouter.ai/credits, then rerun; finished moves are kept.")
            if status == 403 and (err.get("metadata") or {}).get("error_type") != "refusal":
                raise llm.StopRun(f"OpenRouter refused the request (403): {message[:200]}")
            if status == 403:
                return self._error(pack, "refusal", message)
            if status in RETRY_STATUS or status == 402:
                if status not in (402, 429):  # a failure upstream, perhaps after some output
                    lost.append(attempt)
                if attempt == MAX_ATTEMPTS:
                    if status in (429, 402):
                        raise llm.StopRun(f"Still rate limited (HTTP {status}) after "
                                          f"{MAX_ATTEMPTS} tries; wait and rerun.")
                    return self._error(pack, "api_error", f"HTTP {status}: {message}")
                self._sleep(min(after if after is not None else wait, MAX_WAIT_S))
                wait *= 2
                continue
            return self._error(pack, "api_error", f"HTTP {status}: {message}")
        raise AssertionError("unreachable")  # pragma: no cover

    def _error(self, pack: dict, status: str, error: str) -> dict:
        return {**llm._error_record(pack, status, error, "openrouter"), "model": MODEL}

    def _record(self, data: dict, pack: dict) -> dict:
        choices = data.get("choices") or [{}]
        choice = choices[0]
        msg = choice.get("message") or {}
        finish = choice.get("finish_reason")
        rec = {"move_id": pack["move_id"], "model": data.get("model") or MODEL,
               "via": "openrouter", "created_at": int(time.time()), "stop_reason": finish,
               "request_id": data.get("id"), "usage": _usage(data), "output": None,
               "grounding": None, "status": "ok"}
        if msg.get("refusal") or finish == "content_filter":
            rec.update(status="refusal", error=str(msg.get("refusal") or "content_filter")[:300])
        elif finish == "length":
            rec["status"] = "max_tokens"
        elif finish == "error" or choice.get("error"):
            rec.update(status="api_error", error=str(choice.get("error") or "error")[:300])
        else:
            content = msg.get("content")
            llm.finish_record(rec, content if isinstance(content, str) else "", pack)
        return rec
