"""The public demo's files: no real address leaves the script, and the site can find each file."""

import importlib.util
import re
from pathlib import Path

ROOT = Path(__file__).parents[1]
spec = importlib.util.spec_from_file_location("build_demo", ROOT / "scripts" / "build_demo.py")
demo = importlib.util.module_from_spec(spec)
spec.loader.exec_module(demo)

WALLET, CONDITION = "0x" + "aB" * 20, "0x" + "c" * 64


def test_addresses_and_transactions_are_made_up_but_consistent():
    text = f'{{"taker":"{WALLET}","id":"c:{CONDITION}","transaction_hash":"{CONDITION}"}}'
    out = demo.mask(text)
    assert WALLET not in out and out.count(CONDITION) == 1  # the market's id stays
    assert demo.mask(WALLET) == demo.mask(WALLET.lower()) in out
    assert re.fullmatch(r"0x[0-9a-f]{40}", demo.mask(WALLET))
    assert len(demo.mask(WALLET, set())) == 66  # no page: too long to be shown as a link
    assert demo.mask(WALLET, {WALLET.lower()}) == demo.mask(WALLET)
    assert demo.mask(WALLET.lower()) in demo.file_name(f"wallets/{WALLET.lower()}", {})


def test_folder_paths_of_this_computer_are_removed():
    assert demo.mask('{"path":"/home/someone/a/sample.csv"}') == '{"path":"sample.csv"}'


def test_file_names_do_not_depend_on_the_order_of_the_filters():
    a = demo.file_name("live/threads/forecast%3Am1", {"run": "december", "limit": 5})
    assert a == demo.file_name("live/threads/forecast%3Am1", {"limit": 5, "run": "december"})
    assert a == "live_threads_forecast_m1_limit_5_run_december.json"
    # the site names files by the same two steps
    source = (ROOT / "web" / "src" / "demo.ts").read_text()
    assert "[^A-Za-z0-9.-]" in source and ".sort()" in source
