"""Locked comparison of the move detector with and without the second trigger (decision 0017).

Run: uv run scripts/eval_move_variant.py --split tune|eval|unseen --out FILE.json
For `unseen`, point UNDERCURRENT_DATA at the unseen data folder (data/unseen, window autumn_2026,
decision 0016); `tune` and `eval` use the development data.

What: baseline rule, current detector and variant on the same planted jumps and control slices,
paired differences with 95% ranges from resampling markets, false alarms on a no-jump copy of
every market, and on the real trades the moves by kind plus the winner check of the move
evaluation, also for the variant's extra moves.

Why this way: the variant is fixed in `core.SECOND_TRIGGER` and nothing here chooses anything, so
the script can be run once on data nobody has looked at. It reads the data folder and writes only
next to --out; the current detector's moves are recomputed here, so it does not depend on an
earlier `detect-moves` (if moves.parquet exists, it is checked to be identical).
"""

from __future__ import annotations

import argparse
import json
import multiprocessing as mp
import os
import shutil
import time
from concurrent.futures import ProcessPoolExecutor
from datetime import UTC, datetime
from pathlib import Path

import duckdb
import numpy as np

from undercurrent import config
from undercurrent.moves import evaluate as ev
from undercurrent.moves import run
from undercurrent.moves.core import SECOND_TRIGGER, MoveParams

METHODS = {"baseline": "baseline", "current": "ours:current", "variant": "ours:variant"}
KINDS = ("information", "reverted", "resolution")
N_PAIRS, N_INJECT, N_CONTROL = 2500, 10, 3  # as in the move evaluation
CORES = 6
WORKERS = 2  # keeps memory near 2.5 GB
CHUNK_TRADES = 600_000


def detect_real(pairs: list[dict], prm: MoveParams, spill: Path) -> tuple[list, list]:
    """Moves (and baseline moves) of every pair, as `detect-moves` computes them."""
    chunks = run.make_chunks(pairs, CHUNK_TRADES)
    with ProcessPoolExecutor(WORKERS, mp_context=mp.get_context("spawn")) as pool:
        res = list(pool.map(run.process_chunk,
                            [(c, prm.as_dict(), str(spill)) for c in chunks]))
    key = ("market_id", "window", "start_ts")
    moves = {m["move_id"]: m for r in res for m in r["moves"]}
    return (sorted(moves.values(), key=lambda m: tuple(m[k] for k in key)),
            [b for r in res for b in r["baseline"]])


def same_as_file(moves: list[dict], pairs: list[dict]) -> bool | None:
    """Are the default parameters' moves bit-identical to moves.parquet for these pairs?"""
    path = config.moves_path()
    if not path.exists():
        return None
    keys = {(r["market_id"], r["win"]) for r in pairs}
    con = duckdb.connect()
    res = con.execute(f"SELECT * FROM read_parquet('{path}')")
    cols = [d[0] for d in res.description]
    old = [dict(zip(cols, r, strict=True)) for r in res.fetchall()]
    con.close()
    old = {m["move_id"]: m for m in old if (m["market_id"], m["window"]) in keys}
    return old == {m["move_id"]: m for m in moves}


def extra_information(variant: list[dict], current: list[dict]) -> tuple[set, dict]:
    """The variant's `information` moves with no overlapping current `information` move of the
    same market and direction."""
    by_key: dict = {}
    for m in current:
        by_key.setdefault((m["market_id"], m["window"], m["direction"]), []).append(m)
    extra, new, other_kind = set(), 0, 0
    for m in variant:
        if m["kind"] != "information":
            continue
        near = [c for c in by_key.get((m["market_id"], m["window"], m["direction"]), [])
                if c["start_ts"] <= m["end_ts"] and m["start_ts"] <= c["end_ts"]]
        if any(c["kind"] == "information" for c in near):
            continue
        extra.add((m["market_id"], m["window"], int(m["start_ts"])))
        new += not near
        other_kind += bool(near)
    return extra, {"extra": len(extra), "no_current_move_there": new,
                   "current_had_another_kind": other_kind}


def injections(rows: list[dict], rng) -> dict:
    market = np.array([r["market_id"] for r in rows])
    found = {n: np.array([r[k] is not None for r in rows]) for n, k in METHODS.items()}
    groups = {"all": np.ones(len(rows), bool)}
    for lo, hi in zip(ev.PP_EDGES[:-1], ev.PP_EDGES[1:], strict=True):
        groups[f"{lo}-{hi}pp"] = np.array([lo <= r["delta_pp"] < hi for r in rows])
    for b in range(len(ev.SIZE_EDGES) - 1):
        groups[f"{ev.SIZE_EDGES[b]}-{ev.SIZE_EDGES[b + 1]}logit"] = np.array(
            [r["bucket"] == b for r in rows])
    out = {}
    for name, g in groups.items():
        out[name] = {"n": int(g.sum()),
                     "recall": {n: float(f[g].mean()) if g.any() else None
                                for n, f in found.items()}}
        for a, b in (("variant", "current"), ("variant", "baseline"), ("current", "baseline")):
            if g.any():
                out[name][f"{a}_minus_{b}"] = ev.paired_difference(
                    market[g], found[a][g], found[b][g], rng=rng)
    return out


def false_alarms(rows: list[dict], rng, n_boot: int = 4000) -> dict:
    """Moves per market-day on the control slices, with a market-resampled range for the
    variant minus the current detector."""
    out = {}
    for arm in ("null", "real"):
        sub = [r for r in rows if r["arm"] == arm]
        _, inv = np.unique([r["market_id"] for r in sub], return_inverse=True)
        days = np.bincount(inv, weights=[r["days"] for r in sub])
        base = sum(r["baseline"] for r in sub) / days.sum()
        out[arm] = {"slices": len(sub), "market_days": round(float(days.sum()), 1),
                    "baseline": {"all": float(base)}}
        counts = {}
        for name in ("current", "variant"):
            for kind in ("all", *KINDS):
                counts[name, kind] = np.bincount(inv, weights=[
                    sum(r[f"ours:{name}"][k] for k in (KINDS if kind == "all" else (kind,)))
                    for r in sub])
            out[arm][name] = {k: float(counts[name, k].sum() / days.sum())
                              for k in ("all", *KINDS)}
            out[arm][name]["information_moves"] = int(counts[name, "information"].sum())
        idx = rng.integers(0, len(days), (n_boot, len(days)))
        d = days[idx].sum(1)
        for kind in ("all", "information"):
            diff = counts["variant", kind] - counts["current", kind]
            out[arm][f"variant_minus_current_{kind}"] = {
                "diff": float(diff.sum() / days.sum()),
                "ci95_by_market": ev._ci(diff[idx].sum(1) / d)}
    return out


def whole_market_alarms(rows: list[dict], rng, n_boot: int = 2000) -> dict:
    """Moves in no-jump copies of every market (all false by construction)."""
    _, inv = np.unique([r["market_id"] for r in rows], return_inverse=True)
    days = np.bincount(inv, weights=[r["days"] for r in rows])
    out = {"markets": int(len(days)), "market_days": round(float(days.sum()), 1),
           "baseline": {"moves": int(sum(r["baseline"] for r in rows))}}
    for name in ("current", "variant"):
        out[name] = {"moves": int(sum(r[name][0] for r in rows)),
                     "information": int(sum(r[name][1] for r in rows))}
    idx = rng.integers(0, len(days), (n_boot, len(days)))
    for k, label in ((0, "moves"), (1, "information")):
        a = np.bincount(inv, weights=[r["current"][k] for r in rows])
        b = np.bincount(inv, weights=[r["variant"][k] for r in rows])
        ratio = b[idx].sum(1) / np.maximum(a[idx].sum(1), 1)
        out[f"variant_over_current_{label}"] = {
            "ratio": float(b.sum() / max(a.sum(), 1)), "ci95_by_market": ev._ci(ratio)}
    return out


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--split", required=True, choices=("tune", "eval", "unseen"))
    ap.add_argument("--out", required=True, type=Path)
    args = ap.parse_args()
    t0 = time.time()
    cores = sorted(os.sched_getaffinity(0))[:CORES]
    os.sched_setaffinity(0, cores)  # workers inherit it
    os.environ.setdefault("OMP_NUM_THREADS", "1")
    os.environ.setdefault("OPENBLAS_NUM_THREADS", "1")
    out_dir = args.out.resolve().parent
    out_dir.mkdir(parents=True, exist_ok=True)
    work = out_dir / f"work_{args.split}"
    work.mkdir(exist_ok=True)
    current, variant = MoveParams(), SECOND_TRIGGER
    seed = 777 if args.split == "tune" else 20260101

    con = run.open_reader(spill=work / "duckdb_tmp")
    pairs = run.universe(con, current)
    if args.split == "unseen":
        pairs = [r for r in pairs if r["win"] == "autumn_2026"]
    else:
        pairs = [r for r in pairs if ev.split_of(r["market_id"]) == args.split
                 and r["win"] != "autumn_2026"]
    if not pairs:
        raise SystemExit(f"no markets for split '{args.split}' in {config.data_dir()}")
    elig = [r for r in pairs if r["n"] >= ev.MIN_PAIR_TRADES
            and r["last_ts"] - r["first_ts"] >= ev.MIN_PAIR_SPAN_S]
    rng = np.random.default_rng(seed)
    if len(elig) > N_PAIRS:
        elig = [elig[k] for k in sorted(rng.choice(len(elig), N_PAIRS, replace=False))]
    print(f"{args.split}: {len(pairs)} markets, {len(elig)} sampled for planted jumps", flush=True)

    # real trades
    moves_current, base = detect_real(pairs, current, work / "duckdb_tmp")
    moves_variant, _ = detect_real(pairs, variant, work / "duckdb_tmp")
    paths = {"current": work / "moves_current.parquet", "variant": work / "moves_variant.parquet",
             "baseline": work / "moves_baseline.parquet"}
    run._write_parquet(moves_current, run.MOVE_COLUMNS, paths["current"],
                       ["market_id", "start_ts"])
    run._write_parquet(moves_variant, run.MOVE_COLUMNS, paths["variant"],
                       ["market_id", "start_ts"])
    run._write_parquet(base, run.BASELINE_COLUMNS, paths["baseline"], ["market_id", "start_ts"])
    print(f"real trades done, {time.time() - t0:.0f} s", flush=True)

    # planted jumps and controls (quiet sites are those without a current-detector move)
    starts = ev.real_move_starts(paths["current"])
    res = ev.collect(elig, {"current": current, "variant": variant}, starts, N_INJECT, N_CONTROL,
                     seed, WORKERS, lambda *_: None, work, CHUNK_TRADES)
    # the order of chunks depends on which worker finishes first; fix it for the bootstrap
    res["inject"].sort(key=lambda r: (r["market_id"], r["delta"]))
    res["control"].sort(key=lambda r: (r["market_id"], r["arm"], r["days"]))
    print(f"planted jumps done: {len(res['inject'])}, {time.time() - t0:.0f} s", flush=True)

    nulls = ev.whole_market_nulls(pairs, {"current": current, "variant": variant}, seed, WORKERS,
                                  work, CHUNK_TRADES)
    nulls.sort(key=lambda r: (r["market_id"], r["days"]))
    print(f"whole-market nulls done, {time.time() - t0:.0f} s", flush=True)

    extra, extra_counts = extra_information(moves_variant, moves_current)
    winner = {}
    for name, sub in (("current", None), ("variant", extra)):
        winner[name] = ev.resolution_check(
            con, paths[name], paths["baseline"], current, seed, workers=WORKERS,
            log=lambda *_: None, subset=sub, spill_root=work, chunk_trades=CHUNK_TRADES)
    con.close()

    sampled = {(r["market_id"], r["win"]) for r in elig}

    def by_kind(moves: list[dict]) -> dict:
        in_sample = [m for m in moves if (m["market_id"], m["window"]) in sampled]
        return {"all_markets": {"total": len(moves),
                                **{k: sum(m["kind"] == k for m in moves) for k in KINDS}},
                "sampled_markets": {"total": len(in_sample),
                                    **{k: sum(m["kind"] == k for m in in_sample) for k in KINDS}}}

    result = {
        "generated_at": datetime.now(UTC).isoformat(timespec="seconds"),
        "split": args.split, "data_dir": str(config.data_dir()), "seed": seed,
        "markets": len(pairs), "markets_sampled_for_injection": len(elig),
        "injections": len(res["inject"]),
        "params": {"current": current.as_dict(), "variant": variant.as_dict()},
        "current_moves_identical_to_moves_parquet": same_as_file(moves_current, pairs),
        "recall": injections(res["inject"], np.random.default_rng(1)),
        "start_error_seconds": {n: ev._err_stats(res["inject"], k, "err_s")
                                for n, k in METHODS.items()},
        "false_alarms_per_market_day": false_alarms(res["control"], np.random.default_rng(2)),
        "false_alarms_all_markets": whole_market_alarms(nulls, np.random.default_rng(3)),
        "real_moves": {"current": by_kind(moves_current), "variant": by_kind(moves_variant),
                       "baseline_total": len(base), "variant_extra_information": extra_counts},
        "winner_check": winner,
        "runtime_seconds": round(time.time() - t0),
    }
    args.out.write_text(json.dumps(result, indent=2))
    shutil.rmtree(work, ignore_errors=True)
    print_summary(result)


def print_summary(r: dict) -> None:
    print(f"\n{'planted jumps':18s}    n  baseline current variant  variant-current (95%)")
    for name, v in r["recall"].items():
        d = v["variant_minus_current"]
        print(f"{name:18s} {v['n']:5d}  {v['recall']['baseline']:8.3f} {v['recall']['current']:7.3f}"
              f" {v['recall']['variant']:7.3f}  {d['diff']:+.3f} ({d['ci95_by_market'][0]:+.3f},"
              f" {d['ci95_by_market'][1]:+.3f})")
    for arm, v in r["false_alarms_per_market_day"].items():
        d = v["variant_minus_current_information"]
        print(f"{arm}: all/day baseline {v['baseline']['all']:.3f} current {v['current']['all']:.3f}"
              f" variant {v['variant']['all']:.3f}; information/day current"
              f" {v['current']['information']:.4f} variant {v['variant']['information']:.4f}"
              f" (diff 95% {d['ci95_by_market'][0]:+.4f}, {d['ci95_by_market'][1]:+.4f})")
    print("no-jump copy of every market:", json.dumps(r["false_alarms_all_markets"]))
    print("real moves:", json.dumps(r["real_moves"]))
    w = r["winner_check"]
    for label, s in (("current information", w["current"]["ours_information"]),
                     ("variant information", w["variant"]["ours_information"]),
                     ("variant extra", w["variant"].get("ours_information_subset"))):
        if s:
            p = s.get("placebo", {})
            print(f"{label}: toward winner {s['observed']:.3f} {s['ci95_by_market']}, n "
                  f"{s['n_moves']}, placebo {p.get('share')}, excess "
                  f"{p.get('excess_over_placebo')} {p.get('excess_ci95_by_market')}")
    print("extra minus shared:", w["variant"].get("subset_minus_rest"))
    print("identical to moves.parquet:", r["current_moves_identical_to_moves_parquet"],
          f"| runtime {r['runtime_seconds']} s")


if __name__ == "__main__":
    main()
