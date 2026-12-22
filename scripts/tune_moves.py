"""Parameter sensitivity of the move detector, on the `tune` split (never the eval split).

Run: uv run scripts/tune_moves.py   (needs data/derived/moves.parquet from detect-moves)
Writes data/derived/eval/moves_tuning.json. Each row changes one parameter from the defaults;
all rows see the same injection sites (paired comparison). The results and the choice made
are recorded in docs/decisions/0006-move-parameters.md.

`--second-trigger --out FILE` runs instead the variants of the second trigger (decision 0017),
with more injections and control slices per market because the differences are small, and also
counts false alarms on a no-jump copy of every tune market (short and thin ones too).
"""

import argparse
import json
from pathlib import Path

from undercurrent import config
from undercurrent.moves.core import SECOND_TRIGGER
from undercurrent.moves.core import MoveParams as P
from undercurrent.moves import evaluate, run
from undercurrent.moves.evaluate import tune


def second_trigger_grid() -> dict[str, P]:
    grid = {"default": P()}
    jump = {"jump_pp": 10.0}
    for z in (2.0, 3.0, 4.0, 5.0):
        grid[f"jump z{z:g}"] = P(**jump, jump_z_min=z)
    grid["jump z3 usd1000 tr10"] = P(**jump, jump_usd=1000.0, jump_trades=10)
    for n in (2, 3):
        grid[f"jump z3 hold{n}"] = P(**jump, jump_hold=n)
    grid["jump z4 hold2"] = P(**jump, jump_z_min=4.0, jump_hold=2)
    for s in (0.1, 0.15, 0.25):
        grid[f"jump z3 unknown{s}"] = P(**jump, jump_sigma_unknown=s)
    grid["jump z3 hold3 unknown0.15"] = P(**jump, jump_hold=3, jump_sigma_unknown=0.15)
    for n in (3, 5, 10, 15):
        grid[f"min_samples={n}"] = P(sigma_min_samples=n)
    for z in (4.0, 5.0):
        grid[f"ms10 jump z{z:g}"] = P(sigma_min_samples=10, **jump, jump_z_min=z)
    for n in (2, 3):
        grid[f"ms10 jump z3 hold{n}"] = P(sigma_min_samples=10, **jump, jump_hold=n)
    grid["ms10 jump z3 hold3 unknown0.15"] = P(sigma_min_samples=10, **jump, jump_hold=3,
                                               jump_sigma_unknown=0.15)
    grid["jump z2 hold3 (chosen)"] = SECOND_TRIGGER
    return grid


def all_markets(grid: dict[str, P], spill_root: Path) -> dict:
    """False alarms of every variant on a no-jump copy of every market of the tune split."""
    con = run.open_reader()
    pairs = [r for r in run.universe(con, P()) if evaluate.split_of(r["market_id"]) == "tune"]
    con.close()
    rows = evaluate.whole_market_nulls(pairs, grid, 5, 3, spill_root, 500_000)
    days = sum(r["days"] for r in rows)
    return {name: {"moves": sum(r[name][0] for r in rows),
                   "information": sum(r[name][1] for r in rows), "market_days": days}
            for name in grid}


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--second-trigger", action="store_true")
    ap.add_argument("--out", type=Path, help="result file (default: the data folder)")
    args = ap.parse_args()
    path = args.out or config.derived_dir() / "eval" / (
        "moves_tuning_second.json" if args.second_trigger else "moves_tuning.json")
    path.parent.mkdir(parents=True, exist_ok=True)
    grid = {"default": P()}
    for z in (4, 5, 8, 10, 12):
        grid[f"z_min={z}"] = P(z_min=z)
    for f in (0.02, 0.08):
        grid[f"sigma_floor={f}"] = P(sigma_floor=f)
    for u in (100, 1000):
        grid[f"min_horizon_usd={u}"] = P(min_horizon_usd=u)
    for pp in (3.0, 8.0):
        grid[f"min_pp={pp}"] = P(min_pp=pp)
    for k in (2.0, 4.0):
        grid[f"band_k={k}"] = P(band_k=k)
    for b in (0.05, 0.2):
        grid[f"band_floor={b}"] = P(band_floor=b)
    for pad in (15, 60):
        grid[f"start_pad_min={pad}"] = P(start_pad_min=pad)
    grid["horizons=(5,30)"] = P(horizons_min=(5, 30))
    grid["horizons=(5,30,120,360)"] = P(horizons_min=(5, 30, 120, 360))
    n_inject, n_control = 4, 2
    if args.second_trigger:
        grid, n_inject, n_control = second_trigger_grid(), 10, 6
    out = tune(grid, n_pairs=700, n_inject=n_inject, n_control=n_control, workers=3, seed=777,
               spill_root=path.parent)
    if args.second_trigger:
        out["whole_market_nulls"] = all_markets(grid, path.parent)
    path.write_text(json.dumps(out, indent=2))
    for name, v in out["configs"].items():
        print(f"{name:26s} recall {v['recall_overall']:.3f}  "
              f"null info/day {v['null_by_kind']['information'] / v['market_days']:.4f}  "
              f"start err median {v['start_error_s'].get('median_abs', float('nan')):.0f}s")


if __name__ == "__main__":
    main()
