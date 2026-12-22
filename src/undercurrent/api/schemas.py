"""Response models (pydantic) for the API.

Why explicit models: FastAPI turns them into validation, the /docs page and the shape the
React app's TypeScript types mirror (web/src/api.ts). Changing a field here is a visible,
reviewable change instead of an accident in some SQL string.
All timestamps are unix seconds in UTC; prices are 0-1 (YES price) and money is USD.
"""

from __future__ import annotations

from pydantic import BaseModel


class WindowStat(BaseModel):
    window: str
    n_trades: int
    usd_volume: float
    n_markets: int
    focus_trades: int
    focus_usd_volume: float
    focus_markets: int
    first_ts: int
    last_ts: int


class MarketSummary(BaseModel):
    id: str
    question: str
    event_title: str | None
    event_slug: str | None
    closed: bool
    winner: str | None
    is_focus: bool
    window: str | None
    n_trades: int
    usd_volume: float
    n_unique_wallets: int
    last_yes_price: float | None
    first_ts: int
    last_ts: int


class MarketDetail(MarketSummary):
    slug: str | None
    condition_id: str | None
    answer1: str | None
    answer2: str | None
    neg_risk: bool
    created_at: str | None
    end_date: str | None


class MarketPage(BaseModel):
    total: int
    limit: int
    offset: int
    items: list[MarketSummary]


class Overview(BaseModel):
    n_trades: int
    usd_volume: float
    n_markets: int
    n_focus_markets: int
    n_wallets: int
    first_ts: int
    last_ts: int
    windows: list[WindowStat]
    top_markets: list[MarketSummary]


class Bar(BaseModel):
    t: int  # start of the bucket, unix seconds UTC
    open: float
    high: float
    low: float
    close: float
    vwap: float | None
    usd_volume: float
    n_trades: int


class BarsResponse(BaseModel):
    market_id: str
    interval: str
    bars: list[Bar]


class Trade(BaseModel):
    timestamp: int
    block_number: int
    log_index: int
    transaction_hash: str
    maker: str
    taker: str
    taker_direction: str
    side: str  # YES or NO: which outcome token was traded
    price: float  # price of the traded token
    yes_price: float  # the same trade expressed as a YES price
    usd_amount: float


class TradesResponse(BaseModel):
    market_id: str
    trades: list[Trade]
    next_cursor: str | None  # pass as ?cursor= to get the next (older) page


class Move(BaseModel):
    """One detected price move (a row of data/derived/moves.parquet). See docs/methods/moves.md."""

    move_id: str
    market_id: str
    window: str
    direction: str  # up | down (of the YES price)
    kind: str  # information | reverted | resolution
    start_ts: int
    start_block: int  # the start trade, exactly: timestamp + block + log index
    start_log_index: int
    end_ts: int
    p_before: float
    p_end: float
    delta_pp: float  # signed, percentage points of YES price
    delta_logit: float  # signed
    z: float  # largest robust z over the horizons that fired
    horizon_min: int  # the horizon (minutes) that gave that z
    usd_volume: float  # in [start, end]
    n_trades: int
    n_wallets: int
    p_1h: float  # YES price 1 h after the end (or last trade available)
    p_6h: float
    p_6h_observed: bool  # false when the data ends before 6 h of follow-up exist
    retained: float  # (p_6h - p_before) / (p_end - p_before)
    start_method: str  # band | anchor_level | fallback (how the start trade was found)


class MoveRow(Move):
    question: str
    event_title: str | None


class MovePage(BaseModel):
    total: int
    limit: int
    offset: int
    items: list[MoveRow]


class MarketMoves(BaseModel):
    market_id: str
    moves: list[Move]


class WalletShare(BaseModel):
    wallet: str
    usd_volume: float  # USD of trades in the move where this wallet is maker or taker
    share: float  # of the move's total USD; each trade has two sides, so shares sum to 2
    n_trades: int
    net_yes_tokens: float  # YES-equivalent tokens bought (+) or sold (-) in the move


class MinutePoint(BaseModel):
    t: int  # minute start, unix seconds
    p: float  # VWAP of YES price in that minute
    usd_volume: float
    n_trades: int


class UnusualOrder(BaseModel):
    """One scored taker order (a row of data/derived/trade_scores.parquet). See
    docs/methods/trade-anomaly.md. `direction` is on the YES scale: +1 pushes the YES price up
    (buys YES or sells NO), -1 pushes it down. `score_a` is the percentile (0-1) of the order's
    Isolation Forest anomaly score among training-period orders; `prob_b` is the calibrated
    probability that an `information` move in the same direction starts within 6 hours."""

    market_id: str
    window: str
    ts: int
    block_number: int
    log_index: int
    taker: str
    direction: int
    usd: float
    price: float  # token-weighted YES price of the order's fills
    n_fills: int
    label: int | None  # weak label (1 preceded a move, 0 did not); null where undefined
    split: str  # train | embargo | val | test
    score_a: float
    prob_b: float  # from the rebuilt model where it has a score, else the first model
    prob_first: float | None = None  # the first model's value, when prob_b is the rebuilt one's
    reasons: list[str]


class UnusualOrderRow(UnusualOrder):
    question: str | None
    event_title: str | None


class UnusualPage(BaseModel):
    total: int
    limit: int
    offset: int
    model: str
    # "rebuilt" when prob_b comes from the model of decision 0016 (orders from `from_ts` on only)
    premove_model: str = "first"
    from_ts: int | None = None
    items: list[UnusualOrderRow]


class MarketUnusual(BaseModel):
    market_id: str
    model: str
    orders: list[UnusualOrder]


class PreMoveOrder(UnusualOrder):
    minutes_before: float  # minutes between the order and the move's start trade


class MoveDetail(BaseModel):
    move: Move
    market: MarketDetail
    total_usd: float
    top_wallets: list[WalletShare]
    first_trades: list[Trade]  # 25 trades from the start trade onward
    series: list[MinutePoint]  # 1-minute prices from 2 h before the start to 2 h after the end
    pre_move_orders: list[PreMoveOrder] = []  # same-direction orders in the 6 h before the start
