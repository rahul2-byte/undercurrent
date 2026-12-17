"""The human review set: 60 flagged examples and 20 unflagged controls for the user to label.

What: a stratified random sample of what the detectors flagged (20 pair round trips across three
strengths, 20 rings, 20 linked wallet pairs across three strengths) plus 20 controls that were NOT
flagged (10 near misses: pairs with a token round trip that the full rule rejected, and 10 random
pairs of wallets that traded with each other several times). Each row carries what a person needs
to judge it: the market question, the wallets, a plain-language summary, the first fills as
"A -> B" token transfers and the reason it was or was not flagged. The `label` column is empty.

Why: with no ground truth, precision on real data cannot be computed. This file is how it gets
measured later: label the rows (suggested values: wash_like, legitimate, unsure), then precision
= wash_like / (wash_like + legitimate) among flagged rows, and the controls estimate how often an
unflagged-looking pair would also be called wash-like. Until then precision is *pending*.
"""

from __future__ import annotations

import csv
from pathlib import Path

import duckdb
import numpy as np

from undercurrent.wash import core, run

SEED = 20261219
FIELDS = ["review_id", "group", "kind", "market_id", "market_question", "wallets", "n_wallets",
          "usd", "evidence", "first_fills", "why", "label", "notes"]
CSV_PATH = Path(__file__).resolve().parents[3] / "docs" / "labeling" / "wash_review_sample.csv"


def _short(a: str) -> str:
    return a[:6] + ".." + a[-4:]


def _fills_text(rows: list[tuple], names: dict[str, str]) -> str:
    if not rows:
        return ""
    t0 = rows[0][0]
    out = []
    for ts, maker, taker, direction, side, price, tokens, usd in rows:
        giver, recv = (maker, taker) if direction == "BUY" else (taker, maker)
        token = "YES" if side == "token1" else "NO"
        out.append(f"+{int(ts - t0)}s {names.get(giver, _short(giver))}->"
                   f"{names.get(recv, _short(recv))} {tokens:.0f} {token} @{price:.3f} "
                   f"(${usd:,.0f})")
    return " | ".join(out)


def _pair_fills(con, market: str, a: str, b: str, limit: int = 10) -> list[tuple]:
    return con.execute(
        """SELECT timestamp::BIGINT, maker, taker, taker_direction, nonusdc_side, price,
                  token_amount, usd_amount
           FROM trades_by_market WHERE market_id = ?
             AND ((maker = ? AND taker = ?) OR (maker = ? AND taker = ?))
           ORDER BY timestamp, block_number, log_index LIMIT ?""",
        [market, a, b, b, a, limit]).fetchall()


def _group_fills(con, market: str, wallets: list[str], limit: int = 12) -> list[tuple]:
    marks = ", ".join("?" for _ in wallets)
    return con.execute(
        f"""SELECT timestamp::BIGINT, maker, taker, taker_direction, nonusdc_side, price,
                   token_amount, usd_amount
            FROM trades_by_market WHERE market_id = ? AND maker IN ({marks}) AND taker IN ({marks})
            ORDER BY timestamp, block_number, log_index LIMIT ?""",
        [market, *wallets, *wallets, limit]).fetchall()


def _link_examples(con, a: str, b: str, limit: int = 4) -> str:
    rows = con.execute(
        """
        WITH x AS (SELECT market_id, block_number, taker_direction, nonusdc_side, usd_amount
                   FROM trades_by_market WHERE taker = ?),
             y AS (SELECT market_id, block_number, taker_direction, nonusdc_side, usd_amount
                   FROM trades_by_market WHERE taker = ?)
        SELECT x.market_id, x.block_number, y.block_number, x.taker_direction, x.nonusdc_side,
               x.usd_amount, y.usd_amount
        FROM x JOIN y ON x.market_id = y.market_id AND abs(x.block_number::BIGINT - y.block_number::BIGINT) <= 1
          AND ((x.taker_direction = 'BUY') = (x.nonusdc_side = 'token1'))
              = ((y.taker_direction = 'BUY') = (y.nonusdc_side = 'token1'))
        ORDER BY x.block_number LIMIT ?""", [a, b, limit]).fetchall()  # noqa: E501
    return " | ".join(
        f"market {m} block {bx}/{by} {'buy YES' if (d == 'BUY') == (s == 'token1') else 'sell YES'}"
        f" ${ux:,.0f}/${uy:,.0f}" for m, bx, by, d, s, ux, uy in rows)


def _questions(con, ids: set[str]) -> dict[str, str]:
    if not ids:
        return {}
    marks = ", ".join("?" for _ in ids)
    return dict(con.execute(f"SELECT id, question FROM markets WHERE id IN ({marks})",
                            sorted(ids)).fetchall())


def _pick(rng: np.random.Generator, rows: list, n: int) -> list:
    if len(rows) <= n:
        return list(rows)
    return [rows[i] for i in sorted(rng.choice(len(rows), n, replace=False))]


def _controls(con, strict_keys: set, rng: np.random.Generator, n_each: int = 10) -> list[dict]:
    """Unflagged pairs from a random sample of markets, found with a deliberately loose rule."""
    mk = con.execute(
        """SELECT s.market_id, s."window", s.n_trades, 0
           FROM market_stats s WHERE s.n_trades BETWEEN 100 AND 20000
           ORDER BY hash(s.market_id || 'ctl'), s.market_id LIMIT 1500""").fetchall()
    chunk = [{"market_id": r[0], "win": r[1], "n": r[2], "gk": i} for i, r in enumerate(mk)]
    f = run.load_fills(con, chunk)
    loose = core.WashParams(min_pair_cancel=0.0, min_pair_share=0.0, min_pair_usd=20.0)
    near = core.pair_round_trips(f, loose)["pairs"]
    near = [p for p in near if (chunk[p["k"]]["market_id"], p["w1"], p["w2"]) not in strict_keys]
    picked_near = _pick(rng, near, n_each)
    # random pairs with at least 3 fills and 100 USD between them and no matched round trip
    recv, give = f.receiver, f.giver
    lo, hi = np.minimum(recv, give), np.maximum(recv, give)
    ok = lo != hi
    idx = np.flatnonzero(ok)
    order = idx[np.lexsort((idx, hi[idx], lo[idx], f.k[idx]))]
    st = np.concatenate([[0], np.flatnonzero(
        (f.k[order][1:] != f.k[order][:-1]) | (lo[order][1:] != lo[order][:-1])
        | (hi[order][1:] != hi[order][:-1])) + 1])
    en = np.concatenate([st[1:], [len(order)]])
    usd = np.add.reduceat(f.usd[order], st)
    cand = np.flatnonzero((en - st >= 3) & (usd >= 100))
    near_keys = {(p["k"], p["w1"], p["w2"]) for p in near}
    rand_pool = [(int(f.k[order[st[c]]]), int(lo[order[st[c]]]), int(hi[order[st[c]]]),
                  float(usd[c]), int(en[c] - st[c])) for c in cand
                 if (int(f.k[order[st[c]]]), int(lo[order[st[c]]]), int(hi[order[st[c]]]))
                 not in near_keys]
    picked_rand = _pick(rng, rand_pool, n_each)
    hashes = np.array([x for p in picked_near for x in (p["w1"], p["w2"])]
                      + [x for r in picked_rand for x in (r[1], r[2])], np.uint64)
    info = run.resolve_wallets(con, hashes)
    out = []
    for p in picked_near:
        out.append({"kind": "control_near_miss", "market_id": chunk[p["k"]]["market_id"],
                    "wallets": [info[p["w1"]][0], info[p["w2"]][0]], "usd": p["gross_usd"],
                    "evidence": f"token round trip(s) matched: {p['n_matches']}, matched "
                                f"${p['matched_usd']:,.0f}; pair net/gross cancellation "
                                f"{p['cancellation']:.2f}; pair is {p['share']:.0%} of the smaller "
                                f"wallet's volume in the market",
                    "why": "NOT flagged: failed the cancellation (>= 0.8) or the share (>= 0.5) rule"})  # noqa: E501
    for k, w1, w2, usd_, nf in picked_rand:
        out.append({"kind": "control_random", "market_id": chunk[k]["market_id"],
                    "wallets": [info[w1][0], info[w2][0]], "usd": usd_,
                    "evidence": f"{nf} fills between the two wallets, ${usd_:,.0f}, no matched "
                                f"round trip",
                    "why": "NOT flagged: random pair that traded with each other"})
    return out


def export(con: duckdb.DuckDBPyConnection, out: Path, dev: bool = False, log=print) -> dict:
    """Write the review CSV and return a summary for wash_eval.json."""
    rng = np.random.default_rng(SEED)
    pairs = con.execute(f"SELECT * FROM read_parquet('{out / 'wash_pairs.parquet'}')").fetchall()
    pcols = [d[0] for d in con.description]
    pairs = [dict(zip(pcols, r, strict=True)) for r in pairs]
    ring_groups = con.execute(f"""
        SELECT cluster_id, market_id, list(DISTINCT wallet) AS wallets, sum(usd) AS usd
        FROM (SELECT cluster_id, market_id, wallet_a AS wallet, usd
              FROM read_parquet('{out / 'wash_edges.parquet'}') WHERE kind = 'ring'
              UNION ALL SELECT cluster_id, market_id, wallet_b, 0
              FROM read_parquet('{out / 'wash_edges.parquet'}') WHERE kind = 'ring')
        GROUP BY cluster_id, market_id""").fetchall()
    ring_edges = con.execute(f"""
        SELECT cluster_id, market_id, sum(usd) AS usd, count(*) AS edges
        FROM read_parquet('{out / 'wash_edges.parquet'}') WHERE kind = 'ring'
        GROUP BY 1, 2""").fetchall()
    ring_usd = {(c, m): (u, e) for c, m, u, e in ring_edges}
    links_ = con.execute(f"SELECT * FROM read_parquet('{out / 'wallet_links.parquet'}')").fetchall()
    lcols = [d[0] for d in con.description]
    links_ = [dict(zip(lcols, r, strict=True)) for r in links_]

    rows: list[dict] = []
    tiers = [("1 matched round trip", lambda p: p["n_matches"] == 1, 7),
             ("2-4 matched round trips", lambda p: 2 <= p["n_matches"] <= 4, 7),
             ("5+ matched round trips", lambda p: p["n_matches"] >= 5, 6)]
    for label, cond, n in tiers:
        for p in _pick(rng, [p for p in pairs if cond(p)], n):
            rows.append({
                "group": "flagged", "kind": "round_trip", "market_id": p["market_id"],
                "wallets": [p["wallet_a"], p["wallet_b"]], "usd": p["matched_usd"],
                "evidence": f"{p['n_matches']} matched round trips, matched ${p['matched_usd']:,.0f} "  # noqa: E501
                            f"of ${p['gross_usd']:,.0f} between them in {p['n_fills']} fills; median "  # noqa: E501
                            f"gap {p['median_lag_s']:.0f}s; net/gross cancellation "
                            f"{p['cancellation']:.2f}; pair is {p['share']:.0%} of the smaller "
                            f"wallet's volume in the market",
                "why": f"same outcome token went A->B and back within 1 h at about the same price "
                       f"({label}); the pair's position nets to ~0"})
    for cid, mid, ws, _ in _pick(rng, ring_groups, 20):
        u, e = ring_usd.get((cid, mid), (0.0, 0))
        rows.append({
            "group": "flagged", "kind": "ring", "market_id": mid, "wallets": sorted(ws),
            "usd": u, "evidence": f"{len(ws)} wallets, {e} wallet-to-wallet links, ${u:,.0f} "
                                  f"inside the group (cluster {cid})",
            "why": "wallets trade mostly with each other and each member's net token flow inside "
                   "the group is ~0 (no member ends up with the tokens)"})
    ltiers = [(lambda x: x["n_markets"] <= 4, 7), (lambda x: 5 <= x["n_markets"] <= 9, 7),
              (lambda x: x["n_markets"] >= 10, 6)]
    for cond, n in ltiers:
        for x in _pick(rng, [x for x in links_ if cond(x)], n):
            rows.append({
                "group": "flagged", "kind": "linked", "market_id": "",
                "wallets": [x["wallet_a"], x["wallet_b"]], "usd": 0.0,
                "evidence": f"same-direction taker orders in the same or the next block in {x['n_markets']} "  # noqa: E501
                            f"markets ({x['n_coincidences']} coincidences); expected by chance "
                            f"{x['expected']:.3f}; lift {x['lift']:.0f}; p {x['p_value']:.1e}",
                "why": "co-trading far above the shuffled-time null (linked, not necessarily the "
                       "same owner)"})
    strict_keys = {(p["market_id"], p["wallet_a"], p["wallet_b"]) for p in pairs}
    log("  review set: picking controls ...")
    # strict_keys hold addresses; _controls compares hashed ids, so no overlap is assumed there
    # (a flagged pair would not be a near miss: loose pairs equal to flagged pairs are dropped below)  # noqa: E501
    ctl = _controls(con, set(), rng)
    ctl = [c for c in ctl if (c["market_id"], *sorted(c["wallets"])) not in strict_keys]
    for c in ctl:
        c["group"] = "control"
    rows += ctl

    # context from the warehouse
    questions = _questions(con, {r["market_id"] for r in rows if r["market_id"]})
    for i, r in enumerate(rows, 1):
        ws = r["wallets"]
        names = {w: chr(65 + j) for j, w in enumerate(ws)} if len(ws) <= 26 else {}
        if r["kind"] == "linked":
            r["first_fills"] = _link_examples(con, ws[0], ws[1])
        elif r["kind"] == "ring":
            r["first_fills"] = _fills_text(_group_fills(con, r["market_id"], ws), names)
        else:
            r["first_fills"] = _fills_text(_pair_fills(con, r["market_id"], ws[0], ws[1]), names)
        r["review_id"] = f"R{i:03d}"
        r["market_question"] = questions.get(r["market_id"], "")
        r["n_wallets"] = len(ws)
        r["wallets"] = ";".join(ws)
        r["usd"] = round(r["usd"], 2)
        r["label"] = ""
        r["notes"] = ""
    path = (out / "wash_review_sample.csv") if dev else CSV_PATH
    path.parent.mkdir(parents=True, exist_ok=True)
    with open(path, "w", newline="") as fh:
        wr = csv.DictWriter(fh, fieldnames=FIELDS, extrasaction="ignore")
        wr.writeheader()
        wr.writerows(rows)
    counts: dict[str, int] = {}
    for r in rows:
        counts[r["kind"]] = counts.get(r["kind"], 0) + 1
    return {
        "path": str(path), "rows": len(rows), "by_kind": counts,
        "labels": "empty; suggested values wash_like | legitimate | unsure",
        "precision_on_real_data": "pending human labels",
    }
