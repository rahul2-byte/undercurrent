"""The rebuilt pre-move model's score for every order, for the orders page.

What: takes every scored order from 26 November 2026 on and replaces the first model's pre-move
probability with the one of model v2 (decision 0016): the chance that a lasting move in the
order's own direction starts within 6 hours. Then it compares both on exactly these orders.

Why this way:
* The saved model is used as it is. It was fitted on orders before 8 November and corrected on 9 to
  25 November, so every order written here is later than anything it has seen. The first model's
  list mixes training and test orders; this one cannot.
* A finished file with the columns the page shows. The 65 inputs need the market's whole past and
  the wallet's finished orders, which is minutes of work, not something to do inside a request.
* All orders, not the 1-in-10 sample: a page that lists orders must be able to list any of them.
  The inputs come from the same code as the training data (`feature_sample`, `context`,
  `track_record`), pointed at a folder of its own.
"""

from __future__ import annotations

import json
import os
from datetime import UTC, datetime

import duckdb
import joblib
import numpy as np
import pyarrow as pa

from undercurrent import config
from undercurrent.trades import context, feature_sample, recipe, track_record
from undercurrent.trades.forecast import CORRECTED, FITTED_UNTIL, FROM_TS
from undercurrent.trades.unseen import GAP, _at, _best_f1, compare

DAY = 86_400
STEP = 3 * DAY  # orders are scored this many days at a time, to keep memory small
N_BOOT = 200
THREADS = 6


def _quote(path) -> str:
    return "'" + str(path).replace("'", "''") + "'"


def score(sample, model: recipe.ModelV2, start: int, end: int, log=print) -> pa.Table:
    """(block_number, log_index, prob) of every order of the sample in [start, end)."""
    blocks, logs, probs = [], [], []
    con = duckdb.connect()
    for lo in range(start, end, STEP):
        where = f"s.ts >= {lo} AND s.ts < {min(lo + STEP, end)}"
        # load_table sorts by (ts, block, first_log); the keys are read in the same order
        keys = con.execute(f"SELECT block, first_log FROM {_quote(sample)} s WHERE {where} "
                           "ORDER BY ts, block, first_log").to_arrow_table()
        if not keys.num_rows:
            continue
        table = recipe.load_table(sample, config.table_path("moves"), where, THREADS)
        if len(table.ts) != keys.num_rows:
            raise RuntimeError(f"{len(table.ts)} rows of inputs for {keys.num_rows} orders")
        probs.append(model.probability(table.cols(model.features)))
        blocks.append(keys["block"].to_numpy())
        logs.append(keys["first_log"].to_numpy())
        log(f"  {sum(map(len, probs)):,} orders scored")
    con.close()
    return pa.table({"block_number": np.concatenate(blocks), "log_index": np.concatenate(logs),
                     "prob": np.concatenate(probs)})


def write(scores: pa.Table, out) -> int:
    """The rows of trade_scores.parquet with the new probability; the old one as `prob_first`."""
    con = duckdb.connect(config={"memory_limit": "3GB", "threads": THREADS})
    con.execute("SET enable_progress_bar = false")
    con.register("v2", scores)
    tmp = out.with_suffix(".tmp")
    con.execute(f"""
        COPY (SELECT t.* REPLACE (v2.prob AS prob_b, 'test' AS split), t.prob_b AS prob_first
              FROM read_parquet({_quote(config.table_path("trade_scores"))}) t
              JOIN v2 USING (block_number, log_index)
              ORDER BY t.market_id, t.block_number, t.log_index)
        TO {_quote(tmp)} (FORMAT parquet, COMPRESSION zstd, ROW_GROUP_SIZE 50000)""")
    n = con.execute(f"SELECT count(*) FROM read_parquet({_quote(tmp)})").fetchone()[0]
    con.close()
    tmp.replace(out)
    return n


def evaluate(path, n_boot: int = N_BOOT) -> dict:
    """Both models on the orders whose outcome is known, and the alarm at the best cut-off of the
    first half (chosen on earlier orders, measured on later ones)."""
    con = duckdb.connect(config={"memory_limit": "3GB", "threads": THREADS})
    t = con.execute(f"""SELECT market_id, ts, label::INTEGER AS y, prob_b, prob_first
                        FROM read_parquet({_quote(path)}) WHERE label IS NOT NULL
                        ORDER BY ts, block_number, log_index""").to_arrow_table()
    con.close()
    y, new, old = (t[c].to_numpy() for c in ("y", "prob_b", "prob_first"))
    market, ts = t["market_id"].to_numpy(zero_copy_only=False).astype(str), t["ts"].to_numpy()
    out = compare({"v2": new.astype(np.float64), "original": old.astype(np.float64)}, y, market,
                  "v2", n_boot)
    middle = int(np.median(ts))
    early, late = ts < middle - GAP, ts >= middle  # the gap: outcomes must not overlap
    if y[early].any() and y[late].any():
        cut = _best_f1(new[early], y[early])
        out["alarm"] = {"from": middle, **_at(new[late], y[late], cut)}
    return out


def build(workers: int = 3, log=print) -> dict:
    """Inputs, scores, file and evaluation."""
    model = joblib.load(config.models_dir() / "trade_models_v2.joblib")["order"]
    end = config.WINDOW_BOUNDS["recent_2026"][1]
    folder = config.derived_dir() / "premove_inputs"
    folder.mkdir(parents=True, exist_ok=True)
    results = feature_sample.cache_dir() / "order-results.parquet"
    if results.exists() and not (folder / results.name).exists():
        os.link(results, folder / results.name)  # the same file, no second copy
    sample = feature_sample.build(workers=workers, every_order=True, since=FROM_TS, folder=folder,
                                  log=log)
    context.build(sample, workers=workers)
    log("market context done")
    track_record.build(sample, workers=workers)
    log("wallet track record done")
    scores = score(sample, model, FROM_TS, end, log)
    n = write(scores, config.table_path("premove_scores"))
    result = {"generated_at": datetime.now(UTC).isoformat(timespec="seconds"),
              "model": {"fitted_until": FITTED_UNTIL, "corrected_on": list(CORRECTED),
                        "from": FROM_TS, "to": end},
              "orders_scored": scores.num_rows, "orders_written": n,
              **evaluate(config.table_path("premove_scores"))}
    config.eval_path("premove_eval").parent.mkdir(parents=True, exist_ok=True)
    config.eval_path("premove_eval").write_text(json.dumps(result, indent=1))
    log(f"{n:,} orders written to {config.table_path("premove_scores")}")
    return result
