"""Reproducible capacity/storage arithmetic for the Polymarket feasibility report.
Inputs are either measured (M), documented (D) or assumed (A); see report section 3."""
import math
# ---- measured / documented inputs ----
MARKETS = 6_428_845            # M: HF markets.parquet rows, snapshot 2026-12-14
TRADES_HIST = 1_422_998_687    # M: HF trades.parquet rows to 2026-12-12
OF_HIST = 2_279_584_147        # M: HF orderfilled rows
PQ_TRADES_B = 51_203_205_446; PQ_OF_B = 143_154_527_053; PQ_MKT_B = 840_278_409
TRADES_PER_DAY = 67_019_575/30 # M: HF trades Nov-2026 / 30
OF_PER_DAY_CHAIN = 3.06e6      # M: our 12-window drpc sample, 2026-12-15/16
LOGS_PER_DAY = 6.55e6; BYTES_PER_LOG = 922  # M: same sample (raw JSON-RPC)
BLOCKS_PER_DAY = 57_598        # M: 1.5 s blocks over 60k blocks
WS_EVENTS_PER_DAY_DUBACH = 30e9/52  # D: Dubach arXiv 2604.24366 (early-2026 window)
# documented rate limits (req per second), Wayback 2026-12-07
RL = dict(gamma_markets=30, v2_trades=30, v2_prices=20, v2_general=80, clob_books=50, clob_book=150)
# ---- assumptions ----
UTIL = dict(conservative=0.10, moderate=0.30, aggressive=0.70)  # A: share of documented limit actually used
BOOK_JSON_B = 2_300   # A: ~25 levels/side JSON
BOOK_PQ_B = 300       # A: same snapshot, columnar compressed
WS_MSG_B = 250        # A: avg JSON message
BOOKS_BATCH = 500     # D(SDK): tokens per POST /books
def hdur(sec): return f"{sec/86400:.1f} d" if sec>86400 else f"{sec/3600:.1f} h" if sec>3600 else f"{sec/60:.0f} min"
print("== bytes/row measured from HF parquet: trades %.1f B, orderfilled %.1f B, markets %.1f B" % (PQ_TRADES_B/TRADES_HIST, PQ_OF_B/OF_HIST, PQ_MKT_B/MARKETS))
print("== 1. backfill via official API (requests, wall time per scenario)")
jobs = {"Gamma metadata (keyset, 1000/page)": (math.ceil(MARKETS/1000), RL['gamma_markets']),
        "Price history 3h grain, 1 token/market": (MARKETS, RL['v2_prices']),
        "Trades by condition (>=1 req/market + full pages)": (MARKETS + TRADES_HIST//1000, RL['v2_trades'])}
for name,(req,lim) in jobs.items():
    print(f"  {name}: {req:,} requests | " + " | ".join(f"{s} {hdur(req/(lim*u))}" for s,u in UTIL.items()))
print("== 2. daily incremental")
print(f"  trades/day ~{TRADES_PER_DAY/1e6:.2f}M -> API pages/day {TRADES_PER_DAY/1000:,.0f}; on-chain eth_getLogs calls/day (100-block cap) {BLOCKS_PER_DAY/100:,.0f}")
print(f"  raw chain JSON/day {LOGS_PER_DAY*BYTES_PER_LOG/1e9:.1f} GB; decoded OrderFilled parquet/day {OF_PER_DAY_CHAIN*PQ_OF_B/OF_HIST/1e9:.2f} GB; trades parquet/day {TRADES_PER_DAY*PQ_TRADES_B/TRADES_HIST/1e9:.3f} GB")
print("== 3/4. order-book snapshots via POST /books")
for freq,per_day in (("5-min",288),("1-min",1440)):
    for s,n in (("conservative",2_000),("moderate",20_000),("aggressive",100_000)):
        req=math.ceil(n/BOOKS_BATCH)*per_day; rec=n*per_day
        print(f"  {freq} {s:12s} tokens={n:>7,}: req/day {req:>9,} ({req/86400/RL['clob_books']:.1%} of limit) | snapshots/day {rec/1e6:7.2f}M | JSON {rec*BOOK_JSON_B/1e9:7.1f} GB/day | parquet {rec*BOOK_PQ_B/1e9:6.2f} GB/day | parquet/yr {rec*BOOK_PQ_B*365/1e12:5.2f} TB")
print("== 5. WebSocket full-universe")
for s,share in (("conservative (top markets ~10% of events)",0.10),("moderate (~40%)",0.40),("aggressive (all, Dubach rate)",1.0)):
    ev=WS_EVENTS_PER_DAY_DUBACH*share
    print(f"  {s}: {ev/1e6:,.0f}M msgs/day, {ev*30/1e9:,.1f}B/month, raw {ev*WS_MSG_B/1e9:,.0f} GB/day, ~{ev*WS_MSG_B/10/1e9:,.0f} GB/day compressed (10x)")
print("== storage of full trade history by format (1.42B rows)")
for fmt,b in (("JSON (API rows incl. profile fields ~700 B)",700),("CSV (~220 B)",220),("PostgreSQL (~120 B heap + ~150 B for 3 indexes)",270),("DuckDB native (~1.2x parquet)",PQ_TRADES_B/TRADES_HIST*1.2),("Parquet (measured)",PQ_TRADES_B/TRADES_HIST)):
    print(f"  {fmt}: {TRADES_HIST*b/1e9:,.0f} GB total; +{TRADES_PER_DAY*365*b/1e9:,.0f} GB/yr at current rate")
