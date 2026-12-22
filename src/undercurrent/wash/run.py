"""Run the wash-trading detectors over the whole warehouse: `undercurrent detect-wash`.

What: reads the fills of ALL markets (not only focus markets: wash trading tends to sit in
low-quality markets) in chunks of markets, runs the three detectors of `core.py` and the
co-trading pair finder of `links.py` in worker processes, then aggregates in DuckDB and writes
the derived files:
  wash_pairs.parquet, wash_clusters.parquet, wash_edges.parquet, wallet_links.parquet,
  market_wash.parquet, wallet_wash.parquet (+ eval/wash_eval.json from `evaluate.py`).

Why this way: 147.7M fills do not fit in 15 GB next to a browser, so the work is chunked like
the move detector and the trade anomaly model (about 3M fills per chunk, one DuckDB read per
chunk, per-worker memory limit and spill cap, free-disk guard, at most 3 workers). A market
lives in exactly one chunk, so every per-market result is complete inside its chunk; only the
cross-market pieces (clusters, linked wallets) are joined afterwards. Output is derived data
(docs/decisions/0005): written to temporary names and renamed. Per-fill flags are never
written (147M rows); only flagged pairs, groups and per-market and per-wallet sums are.
"""

from __future__ import annotations

import hashlib
import json
import multiprocessing as mp
import os
import pickle
import shutil
import time
from concurrent.futures import ProcessPoolExecutor, as_completed
from pathlib import Path

import duckdb
import numpy as np
import pyarrow as pa
import pyarrow.parquet as pq

from undercurrent import config
from undercurrent.moves.run import PeakMemory, check_free_disk, make_chunks, open_reader
from undercurrent.wash import core, links

MAX_WORKERS = 3
CHUNK_FILLS = 3_000_000
LINK_MIN_MARKETS = 3  # k: distinct markets a pair must coincide in
LINK_MIN_LIFT = 5.0  # observed / expected coincident markets
LINK_FDR = 0.01  # Benjamini-Hochberg false-discovery rate over the candidate pairs
LINK_MAX_GROUP = 50  # a link component with more wallets is split by dropping weak edges
NULL_REPS = 2  # block-permuted copies of the data (null 1)
SHIFT_REPS = 2  # circularly shifted copies (null 2: each wallet keeps its own timing)
SEED = 20261217
MERGE_MAX_DEGREE = 10  # a wallet in more flagged groups than this does not join clusters


def wash_dir(out_dir: Path | None = None) -> Path:
    return out_dir or config.derived_dir()


def universe(con: duckdb.DuckDBPyConnection, limit: int | None = None) -> list[dict]:
    """Every (market, window) with at least two fills, sorted by market id (global index gk)."""
    sql = """
        SELECT s.market_id, s."window" AS win, s.n_trades AS n, s.usd_volume AS usd,
               coalesce(m.is_focus, false) AS is_focus
        FROM market_stats s LEFT JOIN markets m ON m.id = s.market_id
        WHERE s.n_trades >= 2
    """
    if limit:
        sql += ' ORDER BY hash(s.market_id), s.market_id LIMIT ?'
        res = con.execute(sql, [limit])
    else:
        res = con.execute(sql)
    cols = [d[0] for d in res.description]
    rows = [dict(zip(cols, r, strict=True)) for r in res.fetchall()]
    rows.sort(key=lambda r: r["market_id"])
    for i, r in enumerate(rows):
        r["gk"] = i
    return rows


def load_fills(con: duckdb.DuckDBPyConnection, chunk: list[dict]) -> core.Fills:
    """Fills of the chunk's markets in chain order; k is the index inside the chunk."""
    tbl = pa.table({"k": pa.array(range(len(chunk)), pa.int32()),
                    "m": pa.array([r["market_id"] for r in chunk])})
    con.register("chunk", tbl)
    c = con.execute(
        """
        SELECT c.k, t.timestamp::BIGINT AS ts, t.block_number::BIGINT AS block,
               t.log_index::BIGINT AS li, hash(t.maker) AS mk, hash(t.taker) AS tk,
               (t.taker_direction = 'BUY') AS buys, (t.nonusdc_side = 'token1') AS s1,
               t.token_amount AS q, t.yes_price AS p, t.usd_amount AS usd
        FROM chunk c JOIN trades_by_market t ON t.market_id = c.m
        ORDER BY c.k, t.timestamp, t.block_number, t.log_index
        """
    ).fetchnumpy()
    con.unregister("chunk")
    return core.Fills(
        k=c["k"].astype(np.int64), ts=c["ts"], maker=c["mk"], taker=c["tk"],
        taker_buys=c["buys"].astype(bool), side1=c["s1"].astype(bool), q=c["q"], p=c["p"], usd=c["usd"],  # noqa: E501
        block=c["block"], log_index=c["li"],
    )


def cluster_id(wallets: list[str]) -> str:
    return "c-" + hashlib.blake2b("|".join(sorted(wallets)).encode(), digest_size=5).hexdigest()


def _write_table(table: pa.Table, path: Path) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(path.name + ".tmp")
    pq.write_table(table, tmp, compression="zstd")
    tmp.replace(path)


def write_link_inputs(ev: dict, work: Path, ci: int, seed: int, null_reps: int,
                      shift_reps: int = 0) -> dict:
    """Write the co-trading inputs of one chunk of markets into `work`: the coincident pairs of
    the real data and of `null_reps` block-shuffled copies (coinc-<kind>-<ci>.parquet), plus the
    per-market-day collision probabilities and per-wallet-day order counts for the null model."""
    rng = np.random.default_rng([seed, ci])
    n_pairs = {}
    variants = [("real", ev)] + [(f"null{r}", links.shuffle_blocks(ev, rng))
                                 for r in range(null_reps)]
    variants += [(f"shift{r}", links.shift_blocks(ev, rng)) for r in range(shift_reps)]
    for name, e in variants:
        cp = links.coincident_pairs(e)
        n_pairs[name] = len(cp["u"])
        if len(cp["u"]):
            key = np.stack([cp["u"].view(np.int64), cp["v"].view(np.int64), cp["k"]], axis=1)
            uk, cnt = np.unique(key, axis=0, return_counts=True)
            tbl = pa.table({"u": uk[:, 0].view(np.uint64), "v": uk[:, 1].view(np.uint64),
                            "k": uk[:, 2], "n": cnt.astype(np.int32)})
            _write_table(tbl, work / f"coinc-{name}-{ci:04d}.parquet")
    cs = links.collision_stats(ev)
    wd = links.wallet_day_counts(ev)
    _write_table(pa.table({"gid": cs["gid"], "n": cs["n"], "s": cs["s"]}),
                 work / f"mdstats-{ci:04d}.parquet")
    _write_table(pa.table({"wallet": wd["wallet"], "gid": wd["gid"],
                           "n_plus": wd["n_plus"].astype(np.int32),
                           "n_minus": wd["n_minus"].astype(np.int32)}),
                 work / f"wmd-{ci:04d}.parquet")
    return n_pairs


def process_chunk(args: tuple) -> dict:
    """Worker: all detectors for the markets of one chunk. Cross-market inputs for the link
    statistics go to parquet files in `work`; everything else is returned (it is small)."""
    ci, chunk, prm_dict, spill, work = args
    t0 = time.time()
    prm = core.WashParams(**prm_dict)
    con = open_reader(spill=Path(spill) / f"w{os.getpid()}")
    try:
        f = load_fills(con, chunk)
    finally:
        con.close()
    t_load = time.time() - t0
    res = core.detect(f, prm)
    nm = len(chunk)
    usd = f.usd
    w_self, w_rt = res["self_frac"] * usd, res["rt_frac"] * usd
    w_ring, w_long = res["ring_frac"] * usd, res["rt_long_frac"] * usd
    w_strong = res["rt_strong_frac"] * usd

    def per_market(x: np.ndarray) -> np.ndarray:
        return np.bincount(f.k, weights=x, minlength=nm)

    market_rows = []
    pm = {n: per_market(x) for n, x in (("usd", usd), ("self", w_self), ("rt", w_rt),
                                         ("ring", w_ring), ("rt_long", w_long),
                                         ("rt_strong", w_strong))}
    nf = np.bincount(f.k, minlength=nm)
    for i, r in enumerate(chunk):
        market_rows.append({
            "market_id": r["market_id"], "window": r["win"], "is_focus": bool(r["is_focus"]),
            "n_fills": int(nf[i]), "reported_usd": float(pm["usd"][i]),
            "self_usd": float(pm["self"][i]), "round_trip_usd": float(pm["rt"][i]),
            "ring_usd": float(pm["ring"][i]), "round_trip_24h_usd": float(pm["rt_long"][i]),
            "round_trip_repeat_usd": float(pm["rt_strong"][i]),
        })
    # per wallet wash USD: a wash fill counts for both parties (once for a self-match)
    w_all = w_self + w_rt + w_ring
    hit = np.flatnonzero(w_all > 0)
    wallets = np.concatenate([f.maker[hit], f.taker[hit][f.maker[hit] != f.taker[hit]]])
    wusd = np.concatenate([w_all[hit], w_all[hit][f.maker[hit] != f.taker[hit]]])
    if len(wallets):
        uw, inv = np.unique(wallets, return_inverse=True)
        wsum = np.bincount(inv, weights=wusd, minlength=len(uw))
    else:
        uw, wsum = np.zeros(0, np.uint64), np.zeros(0)
    ids = [r["market_id"] for r in chunk]
    for p in res["pairs"]:
        p["market_id"] = ids[p.pop("k")]
    for r in res["rings"]:
        r["market_id"] = ids[r.pop("k")]

    # --- co-trading inputs (real, and block-shuffled nulls)
    gk = np.array([r["gk"] for r in chunk], np.int64)[f.k]
    direction = np.where(f.taker_gains_yes, 1, -1)
    ev = links.order_events(gk, f.block, f.taker, direction, f.ts)
    n_pairs = write_link_inputs(ev, Path(work), ci, SEED, NULL_REPS, SHIFT_REPS)
    return {
        "ci": ci, "markets": market_rows, "pairs": res["pairs"], "rings": res["rings"],
        "wallet_ids": uw, "wallet_usd": wsum, "n_fills": len(f), "load_s": t_load,
        "total_s": time.time() - t0, "coinc_pairs": n_pairs,
    }


# ------------------------------------------------------------------------------------------
# Aggregation
# ------------------------------------------------------------------------------------------

_FORKED: tuple = ()  # what the workers of `expected_markets` read; set just before they start
UNIT_COST = 2_000_000  # matrix entries read per unit of work


def _expected_part(part: int) -> tuple[np.ndarray, np.ndarray]:
    mat, market, big, small, units, parts = _FORKED
    row_of_big = np.zeros(mat.shape[1])
    where, value = [np.zeros(0, np.int64)], [np.zeros(0)]
    for unit in units[part::parts]:
        b = big[unit[0]]
        span = slice(mat.indptr[b], mat.indptr[b + 1])
        row_of_big[mat.indices[span]] = mat.data[span]
        start = mat.indptr[small[unit]].astype(np.int64)
        size = mat.indptr[small[unit] + 1] - start
        pair = np.repeat(np.arange(len(unit)), size)
        at = np.arange(len(pair)) + np.repeat(start - (np.cumsum(size) - size), size)
        col = mat.indices[at]
        term = mat.data[at] * row_of_big[col]
        row_of_big[mat.indices[span]] = 0.0
        keep = np.flatnonzero(term)
        mu = np.zeros(len(unit))
        if len(keep):
            pair, mk, term = pair[keep], market[col[keep]], term[keep]
            # the columns are in market order, so the days of one market lie next to each other
            first = np.flatnonzero(np.r_[True, (np.diff(pair) != 0) | (np.diff(mk) != 0)])
            lam = np.add.reduceat(term, first)
            mu = np.bincount(pair[first], weights=-np.expm1(-lam), minlength=len(unit))
        where.append(unit)
        value.append(np.maximum(mu, 1e-9))
    return np.concatenate(where), np.concatenate(value)


def expected_markets(mat, market: np.ndarray, ui: np.ndarray, vi: np.ndarray, workers: int = 6
                     ) -> np.ndarray:
    """The null expectation mu of every pair of rows (ui, vi) of the wallet x market-day matrix;
    `market` gives the market of each column and must not decrease.

    This was nearly all of the run time of `detect-wash`. The product is symmetric, so the busier
    wallet of a pair is laid out once as a full row and only the quieter one is read per pair; the
    pairs are shared by forked workers, which read the same matrix in memory."""
    global _FORKED
    mat.eliminate_zeros()
    mat.sort_indices()
    size = np.diff(mat.indptr)
    swap = size[ui] < size[vi]
    big, small = np.where(swap, vi, ui), np.where(swap, ui, vi)
    order = np.argsort(big, kind="stable")
    unit_no = np.cumsum(size[small[order]], dtype=np.int64) // UNIT_COST
    cut = np.flatnonzero((np.diff(big[order]) != 0) | (np.diff(unit_no) != 0)) + 1
    units = [u for u in np.split(order, cut) if len(u)]
    parts = workers * 16 if len(units) > 1000 else 1
    _FORKED = (mat, market, big, small, units, parts)
    out = np.zeros(len(ui))
    try:
        if parts == 1:
            done = [_expected_part(0)]
        else:
            with mp.get_context("fork").Pool(workers) as pool:
                done = pool.map(_expected_part, range(parts), chunksize=1)
    finally:
        _FORKED = ()
    for where, value in done:
        out[where] = value
    return out


def link_pairs(con: duckdb.DuckDBPyConnection, work: Path, kind: str, md_limit_note: str = ""
               ) -> dict:
    """Significant co-trading pairs from the coinc-<kind>-*.parquet files (kind real, nullN or
    shiftN). Observed X = markets with a coincidence; `expected` = mu, the null expectation of X
    (see links.py); p = P(Poisson(mu) >= X).

    Returns {"u","v","n_markets","n_coinc","expected","lift","p","sig"} arrays over all candidate
    pairs (>= LINK_MIN_MARKETS coincident markets) and the number of pairs that pass."""
    pat = str(work / f"coinc-{kind}-*.parquet")
    if not list(work.glob(f"coinc-{kind}-*.parquet")):
        return {"n_candidates": 0, "n_significant": 0, "rows": []}
    con.execute(f"""
        CREATE OR REPLACE TEMP TABLE cand AS
        SELECT u, v, count(*) AS n_markets, sum(n)::BIGINT AS n_coinc
        FROM read_parquet('{pat}') GROUP BY u, v HAVING count(*) >= {LINK_MIN_MARKETS}
    """)
    n_cand = con.execute("SELECT count(*) FROM cand").fetchall()[0][0]
    if n_cand == 0:
        return {"n_candidates": 0, "n_significant": 0, "rows": []}
    con.execute("""
        CREATE OR REPLACE TEMP TABLE cw AS
        SELECT u AS w FROM cand UNION SELECT v FROM cand
    """)
    wmd = str(work / "wmd-*.parquet")
    mds = str(work / "mdstats-*.parquet")
    con.execute(f"""
        CREATE OR REPLACE TEMP TABLE cwmd AS
        SELECT x.wallet, x.gid, (x.gid // {links.GID_MULT}) AS k, x.n_plus, x.n_minus
        FROM read_parquet('{wmd}') x SEMI JOIN cw ON cw.w = x.wallet
    """)
    con.execute(f"""
        CREATE OR REPLACE TEMP TABLE mdp AS
        SELECT gid, CASE WHEN n >= 2 THEN s::DOUBLE / (n::DOUBLE * (n - 1) / 2) ELSE 0 END AS p
        FROM read_parquet('{mds}')
    """)
    # Expected number of markets with a coincidence, mu = sum over markets k of
    # 1 - exp(-Lambda_k), Lambda_k = sum over the market-days g of k of P_g (n_u+ n_v+ + n_u- n_v-).
    # Every market term is >= 0, so the sum over only the markets where the pair DID coincide is a
    # lower bound mu_lb; a pair whose X / mu_lb is already below the minimum lift cannot pass and
    # skips the exact sum (and gets p = 1 in the Benjamini-Hochberg step, which is conservative).
    con.execute(f"""
        CREATE OR REPLACE TEMP TABLE lb AS
        SELECT u, v, sum(1 - exp(-lam)) AS mu_lb FROM (
            SELECT c.u, c.v, c.k,
                   sum((a.n_plus::DOUBLE * b.n_plus + a.n_minus::DOUBLE * b.n_minus) * m.p) AS lam
            FROM (SELECT x.u, x.v, x.k FROM read_parquet('{pat}') x SEMI JOIN cand
                  ON cand.u = x.u AND cand.v = x.v) c
            JOIN cwmd a ON a.wallet = c.u AND a.k = c.k
            JOIN cwmd b ON b.wallet = c.v AND b.gid = a.gid
            JOIN mdp m ON m.gid = a.gid
            GROUP BY c.u, c.v, c.k)
        GROUP BY u, v
    """)
    pairs = con.execute("""
        SELECT c.u, c.v, c.n_markets, c.n_coinc, coalesce(l.mu_lb, 0) AS mu_lb
        FROM cand c LEFT JOIN lb l ON l.u = c.u AND l.v = c.v""").fetchnumpy()
    maybe = pairs["n_markets"] / np.maximum(pairs["mu_lb"], 1e-9) >= LINK_MIN_LIFT
    expected = np.maximum(pairs["mu_lb"], 1e-9).astype(float)
    # exact mu for the pairs that could still pass: with x_u(g) = sqrt(P_g) n_u(g) as a sparse row,
    # x_u(g) x_v(g) is the market-day term, summed over the days of each market. (A SQL join
    # of every candidate with the market-days both wallets share runs for hours on bot-like wallets.)  # noqa: E501
    from scipy.sparse import csr_matrix

    cols = con.execute("""
        SELECT x.wallet, x.gid, x.n_plus, x.n_minus, m.p
        FROM cwmd x JOIN mdp m ON m.gid = x.gid""").fetchnumpy()
    wallets, wi = np.unique(cols["wallet"], return_inverse=True)
    gids, gi = np.unique(cols["gid"], return_inverse=True)
    root = np.sqrt(cols["p"])
    ng = len(gids)
    mat = csr_matrix(
        (np.concatenate([root * cols["n_plus"], root * cols["n_minus"]]),
         (np.concatenate([wi, wi]), np.concatenate([2 * gi, 2 * gi + 1]))),
        shape=(len(wallets), 2 * ng))
    del cols, wi, gi, root
    market = np.repeat(gids // links.GID_MULT, 2)  # gids are sorted, so this never decreases
    idx = np.flatnonzero(maybe)
    ui = np.searchsorted(wallets, pairs["u"][idx])
    vi = np.searchsorted(wallets, pairs["v"][idx])
    expected[idx] = expected_markets(mat, market, ui, vi)
    res = {"u": pairs["u"], "v": pairs["v"], "n_markets": pairs["n_markets"],
           "n_coinc": pairs["n_coinc"], "expected": expected, "screened_out": ~maybe}
    u, v = res["u"], res["v"]
    x = res["n_markets"].astype(float)
    lam = np.maximum(res["expected"].astype(float), 1e-9)
    p = links.poisson_sf(x, lam)
    p[res["screened_out"]] = 1.0
    lift = x / lam
    bh = links.benjamini_hochberg(p, LINK_FDR)
    sig = bh & (lift >= LINK_MIN_LIFT)
    return {"n_candidates": int(n_cand), "n_significant": int(sig.sum()),
            "u": u, "v": v, "n_markets": res["n_markets"], "n_coinc": res["n_coinc"],
            "expected": lam, "lift": lift, "p": p, "sig": sig}


def union_find_clusters(groups: list[tuple[list[str], str]], max_degree: int = MERGE_MAX_DEGREE
                        ) -> list[set[int]]:
    """Merge groups (wallet lists) that share a wallet. A wallet that sits in more than
    `max_degree` groups is a hub (typically a market maker) and does not merge anything.
    Returns, per cluster, the set of group indices."""
    parent = list(range(len(groups)))

    def find(a: int) -> int:
        while parent[a] != a:
            parent[a] = parent[parent[a]]
            a = parent[a]
        return a

    seen: dict[str, list[int]] = {}
    for gi, (ws, _) in enumerate(groups):
        for w in ws:
            seen.setdefault(w, []).append(gi)
    for ws_groups in seen.values():
        if len(ws_groups) > max_degree:
            continue
        r0 = find(ws_groups[0])
        for gi in ws_groups[1:]:
            r = find(gi)
            if r != r0:
                parent[r] = r0
    out: dict[int, set[int]] = {}
    for gi in range(len(groups)):
        out.setdefault(find(gi), set()).add(gi)
    return list(out.values())


def resolve_wallets(con: duckdb.DuckDBPyConnection, hashes: np.ndarray) -> dict[int, tuple[str, float]]:  # noqa: E501
    """hash -> (address, total USD as maker or taker) for the given wallet hashes, one scan of
    trades_by_market for each side."""
    hashes = np.unique(np.asarray(hashes, np.uint64))
    if len(hashes) == 0:
        return {}
    con.register("wset", pa.table({"h": pa.array(hashes, pa.uint64())}))
    out: dict[int, tuple[str, float]] = {}
    for col in ("maker", "taker"):
        rows = con.execute(f"""
            SELECT w.h, any_value(t.{col}) AS addr, sum(t.usd_amount) AS usd
            FROM trades_by_market t JOIN wset w ON w.h = hash(t.{col})
            GROUP BY w.h
        """).fetchall()
        for h, addr, usd in rows:
            prev = out.get(int(h))
            out[int(h)] = (addr, (prev[1] if prev else 0.0) + float(usd))
    con.unregister("wset")
    return out


def detect_wash(
    limit_markets: int | None = None, workers: int = 3, prm: core.WashParams | None = None,
    out_dir: Path | None = None, log=print, keep_work: bool = False, resume: bool = False,
) -> dict:
    """Run everything and write the derived files. Returns summary numbers."""
    prm = prm or core.WashParams()
    workers = max(1, min(workers, MAX_WORKERS))
    if out_dir is None and limit_markets:
        out_dir = config.derived_dir() / "wash_dev"  # a dev run never overwrites real outputs
    out = wash_dir(out_dir)
    config.data_dir().mkdir(parents=True, exist_ok=True)
    check_free_disk(config.data_dir())
    work = config.derived_dir() / ("wash_work_dev" if limit_markets else "wash_work")
    spill = work / "spill"
    ok = False
    if not (resume and (work / "results.pkl").exists()):
        shutil.rmtree(work, ignore_errors=True)
    spill.mkdir(parents=True, exist_ok=True)
    t0 = time.time()
    try:
        con = open_reader(memory="1GB")
        uni = universe(con, limit_markets)
        con.close()
        chunks = make_chunks(uni, CHUNK_FILLS)
        log(f"universe: {len(uni):,} markets, {sum(r['n'] for r in uni):,} fills, "
            f"{len(chunks)} chunks, {workers} workers")
        markets, pairs, rings = [], [], []
        w_ids, w_usd = [], []
        done, fills_done = 0, 0
        if resume and (work / "results.pkl").exists():
            markets, pairs, rings, w_ids, w_usd, fills_done = pickle.loads(
                (work / "results.pkl").read_bytes())
            log("resumed detector results from the work folder")
            chunks = []
        with PeakMemory() as mem, ProcessPoolExecutor(
            max_workers=workers, mp_context=mp.get_context("spawn")
        ) as pool:
            futs = [pool.submit(process_chunk, (i, c, prm.as_dict(), str(spill), str(work)))
                    for i, c in enumerate(chunks)]
            for fut in as_completed(futs):
                r = fut.result()
                markets += r["markets"]
                pairs += r["pairs"]
                rings += r["rings"]
                w_ids.append(r["wallet_ids"])
                w_usd.append(r["wallet_usd"])
                done += 1
                fills_done += r["n_fills"]
                log(f"  chunk {done}/{len(chunks)}: {r['n_fills']:,} fills, load {r['load_s']:.0f} s,"  # noqa: E501
                    f" total {r['total_s']:.0f} s; pairs {len(pairs):,}, rings {len(rings):,};"
                    f" elapsed {time.time() - t0:.0f} s")
        if chunks:
            (work / "results.pkl").write_bytes(pickle.dumps(
                (markets, pairs, rings, w_ids, w_usd, fills_done)))
        log("aggregating: links, clusters, wallets ...")
        summary = aggregate(uni, markets, pairs, rings, np.concatenate(w_ids),
                            np.concatenate(w_usd), work, out, prm, log)
        summary.update({"fills": fills_done, "markets_analysed": len(uni), "workers": workers,
                        "seconds": round(time.time() - t0, 1), "peak_rss_mb": round(mem.peak_mb)})
        (out / "wash_summary.json").write_text(json.dumps(summary, default=str, indent=1))
        ok = True
        return summary
    finally:
        if ok and not keep_work:
            shutil.rmtree(work, ignore_errors=True)


def _wallet_name(info: dict, h: int) -> str:
    return info[int(h)][0] if int(h) in info else f"unresolved-{int(h):x}"


def aggregate(uni, markets, pairs, rings, w_ids, w_usd, work: Path, out: Path,
              prm: core.WashParams, log=print) -> dict:
    """Join the worker results into the derived files."""
    out.mkdir(parents=True, exist_ok=True)
    con = duckdb.connect()
    con.execute(f"ATTACH '{config.warehouse_path()}' AS w (READ_ONLY)")
    con.execute("USE w")
    con.execute("SET memory_limit = '2500MB'")
    spill = work / "spill_agg"
    spill.mkdir(parents=True, exist_ok=True)
    con.execute(f"SET temp_directory = '{spill}'")
    con.execute("SET max_temp_directory_size = '15GB'")

    # ---- co-trading links, real and null
    t = time.time()
    lcon = duckdb.connect(str(work / "links.duckdb"))  # on disk: its tables can spill
    lcon.execute("SET memory_limit = '3000MB'")
    lcon.execute("SET threads = 3")
    lcon.execute("SET preserve_insertion_order = false")
    lcon.execute(f"SET temp_directory = '{spill}'")
    lcon.execute("SET max_temp_directory_size = '15GB'")
    real = link_pairs(lcon, work, "real")
    nulls = [link_pairs(lcon, work, f"null{r}") for r in range(NULL_REPS)]
    shifts = [link_pairs(lcon, work, f"shift{r}") for r in range(SHIFT_REPS)]
    lcon.close()
    (work / "links.duckdb").unlink(missing_ok=True)
    log(f"  links: {real['n_candidates']:,} candidate pairs, {real['n_significant']:,} significant"
        f" (permutation nulls: {[x['n_candidates'] for x in nulls]} candidates, "
        f"{[x['n_significant'] for x in nulls]} significant; shift nulls: "
        f"{[x['n_candidates'] for x in shifts]} candidates, "
        f"{[x['n_significant'] for x in shifts]} significant); {time.time() - t:.0f} s")
    sig_u = real["u"][real["sig"]] if real["n_candidates"] else np.zeros(0, np.uint64)
    sig_v = real["v"][real["sig"]] if real["n_candidates"] else np.zeros(0, np.uint64)
    sig_w = real["n_markets"][real["sig"]] if real["n_candidates"] else np.zeros(0, int)
    lab, n_split = links.link_groups(sig_u, sig_v, sig_w, LINK_MAX_GROUP)

    # ---- all wallets we need names and totals for
    hs = [w_ids, sig_u, sig_v]
    for p in pairs:
        hs.append(np.array([p["w1"], p["w2"]], np.uint64))
    for r in rings:
        hs.append(np.array(r["wallets"], np.uint64))
    t = time.time()
    info = resolve_wallets(con, np.concatenate(hs))
    log(f"  resolved {len(info):,} wallets in {time.time() - t:.0f} s")

    def name(h) -> str:
        return _wallet_name(info, int(h))

    # ---- pairs table
    pair_rows = []
    for p in pairs:
        pair_rows.append({
            "market_id": p["market_id"], "wallet_a": name(p["w1"]), "wallet_b": name(p["w2"]),
            "matched_usd": p["matched_usd"], "n_matches": p["n_matches"],
            "median_lag_s": p["median_lag_s"], "cancellation": p["cancellation"],
            "share": p["share"], "gross_usd": p["gross_usd"],
            "net_shares": abs(p["net_tokens_lo_to_hi"][0]) + abs(p["net_tokens_lo_to_hi"][1]),
            "gross_shares": p["gross_shares"], "n_fills": p["n_fills"],
            "first_ts": p["first_ts"], "last_ts": p["last_ts"],
        })
    pair_schema = pa.schema([
        ("market_id", pa.string()), ("wallet_a", pa.string()), ("wallet_b", pa.string()),
        ("matched_usd", pa.float64()), ("n_matches", pa.int32()), ("median_lag_s", pa.float64()),
        ("cancellation", pa.float64()), ("share", pa.float64()), ("gross_usd", pa.float64()),
        ("net_shares", pa.float64()), ("gross_shares", pa.float64()), ("n_fills", pa.int32()), ("first_ts", pa.int64()),  # noqa: E501
        ("last_ts", pa.int64())])
    pair_rows.sort(key=lambda r: (-r["matched_usd"], r["market_id"], r["wallet_a"]))
    _write_table(pa.Table.from_pylist(pair_rows, schema=pair_schema), out / "wash_pairs.parquet")

    # ---- groups -> clusters
    groups: list[tuple[list[str], str]] = []
    group_meta: list[dict] = []
    for p in pairs:
        ws = [name(p["w1"]), name(p["w2"])]
        groups.append((ws, p["market_id"]))
        group_meta.append({"kind": "round_trip", "market_id": p["market_id"], "usd": p["matched_usd"],  # noqa: E501
                           "cancel": p["cancellation"], "share": 1.0,
                           "edges": [(name(p["w1"]), name(p["w2"]), p["matched_usd"],
                                      p["net_tokens_lo_to_hi"][0], p["net_tokens_lo_to_hi"][1],
                                      p["gross_shares"])]})
    for r in rings:
        ws = [name(x) for x in r["wallets"]]
        groups.append((ws, r["market_id"]))
        group_meta.append({"kind": "ring", "market_id": r["market_id"], "usd": r["usd"],
                           "cancel": r["cancellation"], "share": r["share"],
                           "edges": [(name(a), name(b), c, d1, d2, g)
                                     for a, b, c, d1, d2, g in r["edges"]]})
    merged = union_find_clusters(groups)
    cluster_rows, edge_rows = [], []
    wallet_cluster: dict[str, str] = {}
    for members in merged:
        wallets = sorted({w for gi in members for w in groups[gi][0]})
        cid = cluster_id(wallets)
        mk = sorted({groups[gi][1] for gi in members})
        usd = sum(group_meta[gi]["usd"] for gi in members)
        cancel = sum(group_meta[gi]["cancel"] * group_meta[gi]["usd"] for gi in members) / usd \
            if usd else 0.0
        share = sum(group_meta[gi]["share"] * group_meta[gi]["usd"] for gi in members) / usd \
            if usd else 0.0
        cluster_rows.append({
            "cluster_id": cid, "wallets": wallets, "n_wallets": len(wallets), "markets": mk,
            "n_markets": len(mk), "volume": usd, "cancellation": cancel,
            "score": cancel * share, "n_pairs": sum(group_meta[gi]["kind"] == "round_trip"
                                                    for gi in members),
            "n_rings": sum(group_meta[gi]["kind"] == "ring" for gi in members),
        })
        for w in wallets:
            wallet_cluster.setdefault(w, cid)
        for gi in members:
            g = group_meta[gi]
            for a, b, c, d1, d2, gr in g["edges"]:
                edge_rows.append({"cluster_id": cid, "market_id": g["market_id"], "kind": g["kind"],
                                  "wallet_a": a, "wallet_b": b, "usd": c,
                                  "net_yes_tokens_a_to_b": d1, "net_no_tokens_a_to_b": d2,
                                  "gross_shares": gr})
    cluster_rows.sort(key=lambda r: (-r["volume"], r["cluster_id"]))
    cluster_schema = pa.schema([
        ("cluster_id", pa.string()), ("wallets", pa.list_(pa.string())),
        ("n_wallets", pa.int32()), ("markets", pa.list_(pa.string())), ("n_markets", pa.int32()),
        ("volume", pa.float64()), ("cancellation", pa.float64()), ("score", pa.float64()),
        ("n_pairs", pa.int32()), ("n_rings", pa.int32())])
    _write_table(pa.Table.from_pylist(cluster_rows, schema=cluster_schema),
                 out / "wash_clusters.parquet")
    edge_schema = pa.schema([
        ("cluster_id", pa.string()), ("market_id", pa.string()), ("kind", pa.string()),
        ("wallet_a", pa.string()), ("wallet_b", pa.string()), ("usd", pa.float64()),
        ("net_yes_tokens_a_to_b", pa.float64()), ("net_no_tokens_a_to_b", pa.float64()),
        ("gross_shares", pa.float64())])
    _write_table(pa.Table.from_pylist(edge_rows, schema=edge_schema), out / "wash_edges.parquet")

    # ---- wallet links
    link_rows = []
    link_group_of: dict[str, str] = {}
    link_schema = pa.schema([
        ("group_id", pa.string()), ("wallet_a", pa.string()), ("wallet_b", pa.string()),
        ("n_markets", pa.int32()), ("n_coincidences", pa.int64()), ("expected", pa.float64()),
        ("lift", pa.float64()), ("p_value", pa.float64())])
    if real["n_candidates"]:
        sel = np.flatnonzero(real["sig"])
        gname: dict[int, str] = {}
        members_of: dict[int, set[str]] = {}
        for i, comp in zip(sel, lab, strict=True):
            if comp < 0:
                continue  # an edge that stayed in an oversized component: not grouped
            a, b = name(real["u"][i]), name(real["v"][i])
            members_of.setdefault(int(comp), set()).update((a, b))
            link_rows.append({"comp": int(comp), "wallet_a": a, "wallet_b": b,
                              "n_markets": int(real["n_markets"][i]),
                              "n_coincidences": int(real["n_coinc"][i]),
                              "expected": float(real["expected"][i]), "lift": float(real["lift"][i]),  # noqa: E501
                              "p_value": float(real["p"][i])})
        for comp, ws in members_of.items():
            gname[comp] = "l-" + hashlib.blake2b("|".join(sorted(ws)).encode(),
                                                 digest_size=5).hexdigest()
            for w in ws:
                link_group_of[w] = gname[comp]
        for r in link_rows:
            r["group_id"] = gname[r.pop("comp")]
        link_rows.sort(key=lambda r: (r["group_id"], -r["lift"], r["wallet_a"], r["wallet_b"]))
    _write_table(pa.Table.from_pylist(link_rows, schema=link_schema), out / "wallet_links.parquet")

    # ---- market table
    for m in markets:
        wash = m["self_usd"] + m["round_trip_usd"] + m["ring_usd"]
        m["wash_usd"] = wash
        m["wash_share"] = wash / m["reported_usd"] if m["reported_usd"] > 0 else 0.0
        m["adjusted_usd"] = m["reported_usd"] - wash
    markets.sort(key=lambda m: m["market_id"])
    market_schema = pa.schema([
        ("market_id", pa.string()), ("window", pa.string()), ("is_focus", pa.bool_()),
        ("n_fills", pa.int64()), ("reported_usd", pa.float64()), ("self_usd", pa.float64()),
        ("round_trip_usd", pa.float64()), ("ring_usd", pa.float64()),
        ("round_trip_24h_usd", pa.float64()), ("round_trip_repeat_usd", pa.float64()),
        ("wash_usd", pa.float64()),
        ("wash_share", pa.float64()), ("adjusted_usd", pa.float64())])
    _write_table(pa.Table.from_pylist(markets, schema=market_schema), out / "market_wash.parquet")

    # ---- wallet table (the contract with the wallet pages)
    wash_by_wallet: dict[int, float] = {}
    for h, x in zip(w_ids.tolist(), w_usd.tolist(), strict=True):
        wash_by_wallet[h] = wash_by_wallet.get(h, 0.0) + x
    wrows: dict[str, dict] = {}
    for h, x in wash_by_wallet.items():
        addr, tot = info.get(h, (f"unresolved-{h:x}", 0.0))
        wrows[addr] = {"wallet": addr, "wash_usd": float(x),
                       "wash_share": float(min(1.0, x / tot)) if tot > 0 else 0.0}
    for addr in set(wallet_cluster) | set(link_group_of):
        if addr not in wrows:
            wrows[addr] = {"wallet": addr, "wash_usd": 0.0, "wash_share": 0.0}
    rows_w = []
    for addr, r in sorted(wrows.items()):
        rows_w.append({**r, "cluster_id": wallet_cluster.get(addr),
                       "linked_group_id": link_group_of.get(addr)})
    wallet_schema = pa.schema([
        ("wallet", pa.string()), ("wash_usd", pa.float64()), ("wash_share", pa.float64()),
        ("cluster_id", pa.string()), ("linked_group_id", pa.string())])
    _write_table(pa.Table.from_pylist(rows_w, schema=wallet_schema), out / "wallet_wash.parquet")
    con.close()

    tot = sum(m["reported_usd"] for m in markets)
    summary = {
        "reported_usd": tot,
        "self_usd": sum(m["self_usd"] for m in markets),
        "round_trip_usd": sum(m["round_trip_usd"] for m in markets),
        "ring_usd": sum(m["ring_usd"] for m in markets),
        "round_trip_24h_usd": sum(m["round_trip_24h_usd"] for m in markets),
        "round_trip_repeat_usd": sum(m["round_trip_repeat_usd"] for m in markets),
        "pairs": len(pairs), "rings": len(rings), "clusters": len(cluster_rows),
        "link_candidates": real["n_candidates"], "link_pairs": real["n_significant"],
        "link_groups": len(set(link_group_of.values())),
        "link_components_split": n_split,
        "null_link_candidates": [x["n_candidates"] for x in nulls],
        "null_link_pairs": [x["n_significant"] for x in nulls],
        "shift_link_candidates": [x["n_candidates"] for x in shifts],
        "shift_link_pairs": [x["n_significant"] for x in shifts],
        "wallets_flagged": len(wrows), "out_dir": str(out),
    }
    return summary
