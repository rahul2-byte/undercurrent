"""Build the public demo: the site plus a saved answer for every request it can make.

What: builds the site in demo mode into web/dist-demo and asks the API, inside this process, for
every page reachable from the front pages. Each answer becomes one JSON file, named by the rule in
web/src/demo.ts. The result is a folder of plain files that any static host can serve.

Why saved files and not the API: the warehouse is 4 GB and the engine needs a machine that never
sleeps, while a folder of files is free to host, cannot be overloaded and shows the same numbers.

Privacy: every wallet address and transaction hash is replaced by a made-up one. The key for that is
random and is thrown away, so the site never puts "unusual" next to a real address. Wallets without
a saved page get a longer made-up value, which the site shows as plain text instead of a link.

Usage: uv run python scripts/build_demo.py [replay run]     (default: december; needs Node)
"""

import hashlib
import json
import re
import secrets
import shutil
import subprocess
import sys
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from urllib.parse import quote, unquote, urlencode

from fastapi.testclient import TestClient

from undercurrent.api.evaluation import FILES
from undercurrent.api.main import app

WEB = Path(__file__).parents[1] / "web"
OUT = WEB / "dist-demo"
KEY = secrets.token_bytes(32)
ADDRESS = re.compile(r"0x[0-9a-fA-F]{40}(?![0-9a-fA-F])")
TX = re.compile(r'("transaction_hash":\s*")(0x[0-9a-fA-F]{64})')
FOLDERS = re.compile(r'/home/[^"\s]*/')  # where a results file was written, on this computer
GUIDE_MARKET = "253591"
TRADES = 20  # newest trades kept per market


def made_up(value: str, size: int) -> str:
    return "0x" + hashlib.blake2b(value.lower().encode(), key=KEY, digest_size=size).hexdigest()


def mask(text: str, pages: set[str] | None = None) -> str:
    """`pages`: the wallets that have a page (lower case); None treats every wallet as one."""
    def wallet(m: re.Match) -> str:
        return made_up(m[0], 20 if pages is None or m[0].lower() in pages else 32)
    text = TX.sub(lambda m: m[1] + made_up(m[2], 32), text)
    return FOLDERS.sub("", ADDRESS.sub(wallet, text))


def file_name(path: str, params: dict) -> str:
    query = "&".join(sorted(f"{k}={v}" for k, v in params.items()))
    name = mask(unquote(path)) + (f"?{query}" if query else "")
    return re.sub(r"[^A-Za-z0-9.-]", "_", name) + ".json"


class Recorder:
    """Asks each question once and keeps the answers as text until all are in."""

    def __init__(self, client: TestClient) -> None:
        self.client, self.answers, self.missing = client, {}, 0

    def get(self, path: str, change=None, **params):
        name = file_name(path, params)
        if name not in self.answers:
            r = self.client.get(f"/api/{path}?{urlencode(params)}")
            found = r.json() if r.status_code == 200 else None
            self.missing += found is None
            if found is not None and change:
                change(found)
            self.answers[name] = json.dumps(found, separators=(",", ":"))
        return json.loads(self.answers[name])


def addresses(answer) -> set[str]:
    return {a.lower() for a in ADDRESS.findall(json.dumps(answer))}


def record(api: Recorder, run: str) -> set[str]:
    """Fill `api.answers`; returns the wallets that get a page: those the lists, the groups, the
    listed moves and the board name."""
    markets, moves, wallets = {GUIDE_MARKET}, set(), set()

    api.get("overview")
    for name in FILES:
        api.get(f"eval/{name}")
    # the lists, with every button that stays visible in the demo
    paging = {"limit": 50, "offset": 0}
    markets |= {m["id"] for m in api.get("overview")["top_markets"]}
    markets |= {m["id"] for m in api.get("markets", sort="volume", **paging)["items"]}
    for kind in ("information", "reverted", "resolution", None):
        page = api.get("moves", sort="size", **paging, **({"kind": kind} if kind else {}))
        moves |= {m["move_id"] for m in page["items"]}
        markets |= {m["market_id"] for m in page["items"]}
    for model in "ab":
        page = api.get("unusual-trades", model=model, min_usd=100, **paging)
        markets |= {t["market_id"] for t in page["items"]}
        wallets |= addresses(page)
    for sort in ("edge_adjusted", "edge", "unusual", "volume"):
        page = api.get("wallets", sort=sort, window="recent_2026", min_orders=30, **paging)
        wallets |= addresses(page)
    for sort in ("usd", "share"):
        page = api.get("wash/markets", min_volume=1000, sort=sort, limit=25, offset=0)
        markets |= {m["market_id"] for m in page["items"]}
    for kind in ({}, {"kind": "cluster"}, {"kind": "linked"}):
        for c in api.get("wash/clusters", limit=15, offset=0, **kind)["items"]:
            wallets |= addresses(c) | addresses(api.get(f"wash/clusters/{c['id']}"))

    # the board: one finished replay, also as the answer to "which run?"
    def only_run(runs):
        runs[:] = [r for r in runs if r["name"] == run]
    api.get("live/runs", change=only_run)
    api.get("live/board", run=run)
    api.answers[file_name("live/board", {})] = api.answers[file_name("live/board", {"run": run})]
    api.get("live/verify", run=run)
    api.get("live/threads", run=run, limit=300, type="forecast", status="open")
    for tab in ({"type": "forecast"}, {"type": "forecast", "status": "open"},
                {"type": "forecast", "status": "true"}, {"type": "forecast", "status": "false"},
                {"type": "surprise", "status": "missed"}, {"type": "order"}):
        for t in api.get("live/threads", run=run, limit=100, **tab):
            wallets |= addresses(api.get(f"live/threads/{quote(t['id'], safe='')}", run=run))
            if t["market_known"]:
                markets.add(t["market_id"])

    def newest(d):
        d["trades"], d["next_cursor"] = d["trades"][:TRADES], None

    def market(m: str) -> set[str]:
        api.get(f"markets/{m}")
        api.get(f"markets/{m}/bars", interval="1h")
        api.get(f"markets/{m}/wash")
        api.get(f"markets/{m}/forecast")
        api.get(f"markets/{m}/trades", change=newest, limit=100)
        for model in "ab":
            api.get(f"markets/{m}/unusual-trades", model=model, min_usd=100, limit=25)
        return {x["move_id"] for x in api.get(f"markets/{m}/moves")["moves"]}

    def move(m: str) -> set[str]:
        found = addresses(api.get(f"moves/{m}")) | addresses(api.get(f"moves/{m}/explanation"))
        return found if m in listed else set()

    listed = set(moves)
    with ThreadPoolExecutor(4) as pool:
        moves = moves.union(*pool.map(market, sorted(markets)))
        print(f"{len(markets)} markets saved", flush=True)
        wallets = wallets.union(*pool.map(move, sorted(moves)))
        print(f"{len(moves)} moves saved", flush=True)
        list(pool.map(lambda w: api.get(f"wallets/{w}"), sorted(wallets)))
        print(f"{len(wallets)} wallets saved", flush=True)
    return wallets


def main() -> None:
    run = sys.argv[1] if len(sys.argv) > 1 else "december"
    shutil.rmtree(OUT, ignore_errors=True)
    node = shutil.which("node")
    subprocess.run([node, "node_modules/vite/bin/vite.js", "build", "--mode", "demo",
                    "--outDir", OUT.name], cwd=WEB, check=True)
    shutil.copy(OUT / "index.html", OUT / "404.html")  # so that a link to any page works
    with TestClient(app) as client:
        api = Recorder(client)
        pages = record(api, run)
    (OUT / "data").mkdir()
    size = 0
    for name, text in api.answers.items():
        if text != "null":
            size += (OUT / "data" / name).write_text(mask(text, pages))
    print(f"{len(api.answers) - api.missing:,} answers, {size / 1e6:.0f} MB, "
          f"{api.missing} not found, in {OUT}")


if __name__ == "__main__":
    main()
