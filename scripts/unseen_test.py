"""Prepare the unseen weeks and give the locked recipes their one test (decision 0016).

  uv run scripts/unseen_test.py inputs     build the inputs for the old and the new data folder
  uv run scripts/unseen_test.py rehearse   the same code on old data only, to find bugs
  uv run scripts/unseen_test.py run        the test itself; refuses to run twice without --again

UNDERCURRENT_DATA is the main data folder; the unseen window is in its `unseen` subfolder and needs
`build-warehouse` and `detect-moves` first (run those with UNDERCURRENT_DATA=<data>/unseen). The
neural network in the published result was made with code kept under the tag `full-research`.
"""

from __future__ import annotations

import argparse
import json
import os
import subprocess
import sys
import time

import joblib
import numpy as np

from undercurrent import config
from undercurrent.trades import context, feature_sample, recipe, track_record, unseen


def sample_path():
    files = sorted(feature_sample.cache_dir().glob("sample-*.parquet"))
    return files[0] if files else feature_sample.build(workers=3)


def inputs() -> None:
    t0 = time.time()
    sample = sample_path()
    print(sample, context.build(sample), track_record.build(sample, workers=3), sep="\n")
    print(f"{time.time() - t0:.0f} s")


def table() -> recipe.Table:
    return recipe.load_table(sample_path(), config.table_path("moves"))


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("step", choices=["inputs", "rehearse", "run"])
    ap.add_argument("--again", action="store_true", help="allow a second run (say so in the docs)")
    args = ap.parse_args()
    main_dir, unseen_dir = str(config.data_dir()), str(config.unseen_dir())
    if args.step == "inputs":  # every folder in its own process: paths come from the environment
        inputs()
        if "UNDERCURRENT_STEP" not in os.environ:
            subprocess.run([sys.executable, __file__, "inputs"], check=True, env={
                **os.environ, "UNDERCURRENT_DATA": unseen_dir, "UNDERCURRENT_STEP": "unseen"})
        return
    dev = table()
    if args.step == "rehearse":
        print(json.dumps(unseen.rehearse(dev), indent=1))
        return
    out = config.eval_path("unseen_eval")
    if out.exists() and not args.again:
        raise SystemExit(f"{out} exists: the unseen weeks were already used")
    os.environ["UNDERCURRENT_DATA"] = unseen_dir
    new = table()
    os.environ["UNDERCURRENT_DATA"] = main_dir
    extra = config.unseen_dir() / "derived" / "feature_sample" / "tape" / "scores.npz"
    network = dict(np.load(extra)) if extra.exists() else None
    result, order_model, timing_model = unseen.run(dev, new, network)
    out.write_text(json.dumps(result, indent=1))
    joblib.dump({"order": order_model, "move_coming": timing_model},
                config.models_dir() / "trade_models_v2.joblib")
    print(out)


if __name__ == "__main__":
    main()
