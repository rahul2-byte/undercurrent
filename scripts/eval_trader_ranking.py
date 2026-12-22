"""Compare trader rankings on a pair of periods (decision 0018).

  dev    : score on part 1 (15 Oct - 18 Nov 2026), measure on part 2 (from 20 Nov).
  unseen : score on autumn (1 Sep - 13 Oct 2026), measure on part 1. Run once, after the ranker
           named in LOCKED was committed. The learned part, if any, is fitted on dev.

Reads UNDERCURRENT_DATA. The only file it may create there is the unseen window's
order_markouts.parquet, and only if it is missing.
"""

from __future__ import annotations

import argparse
import json
import time
from datetime import UTC, datetime
from pathlib import Path

import numpy as np

from undercurrent import config
from undercurrent.config import WINDOW_BOUNDS, _unix
from undercurrent.wallets import ranking as rk
from undercurrent.wallets.periods import P1_END, P2_START

# Chosen on dev only (see docs/decisions/0018-trader-ranking.md). None = not locked yet.
LOCKED: str | None = "gbm_d3_rank"
BASELINES = ("hit_rate", "shrunk_edge")


def periods(pair: str) -> tuple[rk.Period, rk.Period]:
    main = config.order_markouts_path()
    r0, r1 = WINDOW_BOUNDS["recent_2026"]
    p1 = rk.Period(main, "recent_2026", r0, P1_END)
    if pair == "dev":
        return p1, rk.Period(main, "recent_2026", P2_START, r1)
    unseen = config.unseen_dir() / "derived" / "order_markouts.parquet"
    autumn = rk.Period(unseen, "autumn_2026", WINDOW_BOUNDS["autumn_2026"][0],
                       _unix("2026-10-14"))
    return autumn, p1


def load(con, pair: str, prefix: str, log) -> tuple[dict, dict, dict]:
    early, late = periods(pair)
    t0 = time.time()
    f, info_f = rk.period_tables(con, early, outcome=False, taker_prefix=prefix)
    log(f"  scored {len(f['wallet']):,} wallets in {time.time() - t0:.0f} s")
    out, info_o = rk.period_tables(con, late, outcome=True, taker_prefix=prefix)
    n_scored = len(f["wallet"])
    f, out = rk.align(f, out)
    log(f"  {len(f['wallet']):,} also active later; {time.time() - t0:.0f} s")
    return f, out, {"earlier": info_f, "later": info_o, "n_scored_earlier": n_scored}


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--pair", choices=("dev", "unseen"), required=True)
    ap.add_argument("--out", type=Path, required=True)
    ap.add_argument("--scratch", type=Path, default=Path("scratch/spill"))
    ap.add_argument("--sample", default="", help="only wallets whose address starts with this")
    ap.add_argument("--n-boot", type=int, default=500)
    args = ap.parse_args()
    log = lambda s: print(s, flush=True)  # noqa: E731

    if args.pair == "unseen":
        if LOCKED is None:
            raise SystemExit("lock a ranker (LOCKED) and commit before running the unseen pair")
        early, _ = periods("unseen")
        if not early.path.exists():
            log("building the unseen window's markouts from its warehouse")
            rk.build_markouts(config.unseen_dir() / "warehouse.duckdb", "autumn_2026",
                              early.path, args.scratch, log=log)

    con = rk.connect(args.scratch)
    res: dict = {"generated_at": datetime.now(UTC).isoformat(timespec="seconds"),
                 "pair": args.pair, "sample": args.sample, "locked": LOCKED}

    log("dev pair: part 1 -> part 2")
    f, out, info = load(con, "dev", args.sample, log)
    x, names = rk.feature_matrix(f)
    y = out["edge"]

    if args.pair == "dev":
        scores = rk.fixed_rankings(f)
        cv = {}
        for name in rk.LEARNERS:
            sc = rk.oof_scores(name, x, y)
            cv[name] = rk.ranking_metrics(sc, out, full=False)
            scores[name] = sc
            log(f"  {name}: gap {cv[name]['gap_edge']:+.4f} "
                f"excess {cv[name]['gap_edge_excess']:+.4f}")
        best_learned = max(cv, key=lambda k: cv[k]["gap_edge"])
        res["learned_cv"] = cv
        res["best_learned"] = best_learned
        full = {*BASELINES, "raw_mean", "t_stat", "hit_rate_shrunk", "excess_hit_shrunk",
                "excess_edge_shrunk", "price_level_only_hit", "blend_hit_t", "random",
                "cents_shrunk", "follow_cents_shrunk", best_learned}
        if LOCKED:
            full.add(LOCKED)
        gaps = {k: rk.ranking_metrics(np.nan_to_num(v, nan=-1e18), out, False)["gap_edge"]
                for k, v in scores.items()}
        best = max(gaps, key=gaps.get)
        full.add(best)
        res["best_on_dev"] = best
        keep = {k: v for k, v in scores.items() if k not in rk.LEARNERS or k == best_learned}
        compare = [(a, b) for a in {best, LOCKED or best} for b in (*BASELINES,) if a != b]
        compare += [("excess_hit_shrunk", "random"), ("hit_rate", "price_level_only_hit")]
        compare += [("excess_edge_shrunk", "random"), ("follow_cents_shrunk", "random")]
    else:
        fu, outu, infou = load(con, "unseen", args.sample, log)
        fixed = rk.fixed_rankings(fu)
        if LOCKED in rk.LEARNERS:
            model = rk.fit_learner(LOCKED, x, y)
            xu, names_u = rk.feature_matrix(fu)
            assert names_u == names
            fixed[LOCKED] = model.predict(xu)
        scores = {k: fixed[k] for k in dict.fromkeys(
            [LOCKED, *BASELINES, "raw_mean", "t_stat", "price_level_only_hit",
             "excess_hit_shrunk", "excess_edge_shrunk", "cents_shrunk", "follow_cents_shrunk", "random"])}
        keep, f, out, info = scores, fu, outu, infou
        full = set(scores)
        compare = [(LOCKED, b) for b in BASELINES if b != LOCKED]
        compare += [("hit_rate", "price_level_only_hit"), ("excess_hit_shrunk", "random"),
                    ("excess_edge_shrunk", "random"), ("follow_cents_shrunk", "random")]

    res["features"] = names
    res["periods"] = info
    res["result"] = rk.evaluate(keep, out, full, compare, n_boot=args.n_boot)
    res["diagnosis"] = rk.diagnose(f, {k: scores[k] for k in full if k in scores})
    args.out.parent.mkdir(parents=True, exist_ok=True)
    args.out.write_text(json.dumps(res, indent=1))
    log(f"wrote {args.out}")


if __name__ == "__main__":
    main()
