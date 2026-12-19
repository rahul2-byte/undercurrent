"""Per-market and per-wallet state of the live engine.

What: growable numpy buffers for each market's recent fills and orders, and the running history
of every wallet (orders, USD, markets so far), which is what the order features read.

Why this way: the detectors are functions of numpy arrays, so state is kept as arrays that can be
handed to them directly. Memory is bounded by what the detectors look back on: fills for the move
detector's 5-day trailing window, orders for the trade model's last 500 orders and 24 hours.
Wallet history cannot be evicted without changing features, so it is kept compact instead:
sorted arrays, and dicts only for what changed since the last hourly `compact`.
"""

from __future__ import annotations

import hashlib

import numpy as np

from undercurrent import config

# `wa`/`wb` are the low 32 bits of the wallet ids: they only serve to count a move's wallets.
FILL = np.dtype([("ts", "i4"), ("block", "i4"), ("log", "i4"), ("p", "f8"), ("usd", "f8"),
                 ("tok", "f8"), ("wa", "u4"), ("wb", "u4")])
# One taker order. `ts` is the running maximum of order times in the market (block times are not
# perfectly monotone; `trades.core.market_features` takes the same maximum).
ORDER = np.dtype([("ts", "i4"), ("usd", "f8"), ("vwap", "f8"), ("last", "f8"), ("nf", "i4"),
                  ("dir", "i1"), ("buy", "?")])

MASK = (1 << 64) - 1
PAIR_MULT = 0x9E3779B97F4A7C15
KEEP_ORDERS = 501  # the model's window of 500 orders, plus one
KEEP_ORDER_SECONDS = 86_400  # trailing 24 h volume


def wallet_id(address: str) -> int:
    """A 64-bit id of a wallet: the last 16 hex digits of its address (same rule in SQL)."""
    return int(address[-16:], 16)


def market_code(market_id: str) -> int:
    """Integer for a market id: dataset ids are numbers, chain-only ids ("c:0x..") are hashed."""
    if market_id.isdigit():
        return int(market_id)
    return int.from_bytes(hashlib.blake2b(market_id.encode(), digest_size=8).digest()) >> 1


def window_of(ts: int) -> str:
    """The data window a time falls in; anything after the archive counts as the recent one."""
    for name, (lo, hi) in config.WINDOW_BOUNDS.items():
        if lo <= ts < hi:
            return name
    return "recent_2026" if ts >= config.WINDOW_BOUNDS["recent_2026"][0] else "election_2024"


class Buf:
    """A numpy array that grows at the end and can drop from the front."""

    __slots__ = ("a", "n")

    def __init__(self, dtype: np.dtype, cap: int = 4) -> None:
        self.a = np.empty(cap, dtype)
        self.n = 0

    def _grow(self, need: int) -> None:
        # a quarter of spare room, not double: with 100,000s of buffers the slack is what costs
        new = np.empty(max(need, len(self.a) + len(self.a) // 4, 4), self.a.dtype)
        new[: self.n] = self.a[: self.n]
        self.a = new

    def extend(self, rows: np.ndarray) -> None:
        need = self.n + len(rows)
        if need > len(self.a):
            self._grow(need)
        self.a[self.n : need] = rows
        self.n = need

    def append(self, row: tuple) -> None:
        if self.n == len(self.a):
            self._grow(self.n + 1)
        self.a[self.n] = row
        self.n += 1

    def view(self) -> np.ndarray:
        return self.a[: self.n]

    def drop_front(self, k: int) -> None:
        if k > 0:
            self.a = self.a[k : self.n].copy()
            self.n = len(self.a)

    def __len__(self) -> int:
        return self.n

    def __getstate__(self):
        # a view, not a copy: pickle writes it without the spare capacity, and a checkpoint
        # does not hold every buffer twice while it is written
        return self.a[: self.n]

    def __setstate__(self, state):
        self.a, self.n = state, len(state)


class Market:
    """What the engine remembers about one market."""

    __slots__ = ("idx", "mid", "code", "focus", "end_ts", "question", "window", "n_fills", "usd",
                 "fills", "unsorted", "last_fill_ts", "orders", "order_ts_max", "pending",
                 "screen_from", "eligible", "last_ts")

    def __init__(self, idx: int, mid: str, focus: bool | None, end_ts: int | None,
                 question: str | None) -> None:
        self.idx, self.mid, self.code = idx, mid, market_code(mid)
        self.focus, self.end_ts, self.question = focus, end_ts, question
        self.window: str | None = None
        self.n_fills, self.usd = 0, 0.0  # in the current window, for the universe rule
        self.fills: Buf | None = None
        self.unsorted, self.last_fill_ts = False, 0
        self.orders: Buf | None = None
        self.order_ts_max = 0
        self.pending: list[tuple] = []  # orders not scored yet: raw time and wallet history
        self.screen_from: int | None = None  # first minute not yet screened for moves
        self.eligible = False  # reached the move detector's trade and USD minimum
        self.last_ts = 0

    def start_window(self, window: str) -> None:
        if self.window != window:
            self.window = window
            self.n_fills, self.usd, self.eligible = 0, 0.0, False
            self.fills = self.orders = None
            self.pending, self.screen_from, self.order_ts_max = [], None, 0

    def add_fills(self, rows: np.ndarray) -> None:
        if self.fills is None:
            self.fills = Buf(FILL)
        first = int(rows["ts"][0])
        if first < self.last_fill_ts or (len(rows) > 1 and np.any(np.diff(rows["ts"]) < 0)):
            self.unsorted = True
        self.fills.extend(rows)
        self.last_fill_ts = max(self.last_fill_ts, int(rows["ts"].max()))

    def sorted_fills(self) -> np.ndarray:
        """Fills in (time, block, log index) order, the order the move detector expects."""
        v = self.fills.view()
        if self.unsorted:
            v[:] = v[np.lexsort((v["log"], v["block"], v["ts"]))]
            self.unsorted = False
        return v

    def trim_fills(self, before_ts: int) -> None:
        if self.fills is not None and len(self.fills):
            v = self.sorted_fills()
            self.fills.drop_front(int(np.searchsorted(v["ts"], before_ts)))

    def trim_orders(self) -> None:
        """Keep the last 500 orders, everything within 24 h, and one order before that."""
        o = self.orders
        if o is None or len(o) <= 2 * KEEP_ORDERS or self.pending:
            return
        ts = o.view()["ts"]
        day = int(np.searchsorted(ts, ts[-1] - KEEP_ORDER_SECONDS, side="left")) - 1
        cut = min(len(o) - KEEP_ORDERS, day)
        if cut > len(o) // 4:  # copying is only worth it for a real saving
            o.drop_front(cut)


class Wallets:
    """Running history of every wallet, as the order features define it.

    A wallet is a row of five sorted arrays (28 bytes); those touched since the last `compact`
    are lists in a dict. (Wallet, market) USD is kept the same way (16 bytes a pair)."""

    COLS = (("ids", np.uint64), ("first", np.int32), ("n", np.int32), ("usd", np.float64),
            ("mkts", np.int32))

    def __init__(self, cols: dict | None = None, pair_keys: np.ndarray | None = None,
                 pair_usd: np.ndarray | None = None) -> None:
        for name, dtype in self.COLS:  # first: first time seen, as maker or taker
            setattr(self, name, np.asarray(cols[name], dtype) if cols else np.zeros(0, dtype))
        # wallet id -> [first, orders, USD, markets]
        self.delta: dict[int, list] = {}
        self.base_keys = pair_keys if pair_keys is not None else np.zeros(0, np.uint64)
        self.base_usd = pair_usd if pair_usd is not None else np.zeros(0)
        self.new: dict[int, float] = {}  # (wallet, market) -> USD, changed since `compact`

    def _record(self, wallet: int) -> list | None:
        rec = self.delta.get(wallet)
        if rec is None:
            i = int(self.ids.searchsorted(np.uint64(wallet)))
            if i < len(self.ids) and int(self.ids[i]) == wallet:
                rec = self.delta[wallet] = [int(self.first[i]), int(self.n[i]),
                                            float(self.usd[i]), int(self.mkts[i])]
        return rec

    def seen(self, wallet: int, ts: int) -> None:
        rec = self._record(wallet)
        if rec is None:
            self.delta[wallet] = [ts, 0, 0.0, 0]
        elif ts < rec[0]:
            rec[0] = ts

    def seen_many(self, wallets: np.ndarray, ts: np.ndarray) -> None:
        """`seen` for many wallets; those already in the arrays need nothing done."""
        i = self.ids.searchsorted(wallets)
        done = i < len(self.ids)
        done[done] = (self.ids[i[done]] == wallets[done]) & (self.first[i[done]] <= ts[done])
        for w, t in zip(wallets[~done].tolist(), ts[~done].tolist(), strict=True):
            self.seen(w, t)

    def order(self, wallet: int, code: int, usd: float, ts: int) -> tuple:
        """History of the wallet BEFORE this order, then add the order to it.

        Returns (prior orders, prior USD, prior markets, prior USD in this market, age in s)."""
        rec = self._record(wallet)
        key = (wallet * PAIR_MULT + code) & MASK
        here = self.new.get(key)
        if here is None and len(self.base_keys):
            k = np.uint64(key)
            i = int(self.base_keys.searchsorted(k))
            if i < len(self.base_keys) and self.base_keys[i] == k:
                here = float(self.base_usd[i])
        out = (rec[1], rec[2], rec[3], here or 0.0, ts - rec[0])
        rec[1] += 1
        rec[2] += usd
        if here is None:
            rec[3] += 1
        self.new[key] = (here or 0.0) + usd
        return out

    def compact(self) -> None:
        """Move what changed from the dicts into the sorted arrays."""
        if self.delta:
            keys = np.fromiter(self.delta, np.uint64, len(self.delta))
            values = list(self.delta.values())
            order = np.argsort(keys)
            keys = keys[order]
            new = [np.array([v[j] for v in values], dtype)[order]
                   for j, (_, dtype) in enumerate(self.COLS[1:])]
            at = self.ids.searchsorted(keys)
            have = at < len(self.ids)
            have[have] = self.ids[at[have]] == keys[have]
            for (name, _), col in zip(self.COLS[1:], new, strict=True):
                old = getattr(self, name)
                old[at[have]] = col[have]
                setattr(self, name, np.insert(old, at[~have], col[~have]))
            self.ids = np.insert(self.ids, at[~have], keys[~have])
            self.delta = {}
        if self.new:
            keys = np.fromiter(self.new, np.uint64, len(self.new))
            usd = np.fromiter(self.new.values(), np.float64, len(self.new))
            order = np.argsort(keys)
            keys, usd = keys[order], usd[order]
            at = self.base_keys.searchsorted(keys)
            have = at < len(self.base_keys)
            have[have] = self.base_keys[at[have]] == keys[have]
            self.base_usd[at[have]] = usd[have]
            self.base_usd = np.insert(self.base_usd, at[~have], usd[~have])
            self.base_keys = np.insert(self.base_keys, at[~have], keys[~have])
            self.new = {}
