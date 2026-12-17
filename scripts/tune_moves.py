"""Parameter sensitivity of the move detector, on the `tune` split (never the eval split).

Run: uv run scripts/tune_moves.py   (needs data/derived/moves.parquet from detect-moves)
Writes data/derived/eval/moves_tuning.json. Each row changes one parameter from the defaults;
all rows see the same injection sites (paired comparison). The results and the choice made
are recorded in docs/decisions/0006-move-parameters.md.
"""

import json

from undercurrent import config
from undercurrent.moves.core import MoveParams as P
from undercurrent.moves.evaluate import tune


def main() -> None:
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
    out = tune(grid, n_pairs=700, n_inject=4, n_control=2, workers=3, seed=777)
    path = config.derived_dir() / "eval" / "moves_tuning.json"
    path.write_text(json.dumps(out, indent=2))
    for name, v in out["configs"].items():
        print(f"{name:26s} recall {v['recall_overall']:.3f}  "
              f"null info/day {v['null_by_kind']['information'] / v['market_days']:.4f}  "
              f"start err median {v['start_error_s'].get('median_abs', float('nan')):.0f}s")


if __name__ == "__main__":
    main()
