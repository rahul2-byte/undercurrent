"""A small neural network that reads a market's last 128 orders one after another.

What: the tree models see 65 hand-made summaries of a market's past. This network gets the raw
"tape" instead (time gap, size and side, price step, price level, levels hit, buy or sell, for the
last 128 orders of that market), runs a GRU over it, and joins the result with the same 65 inputs.
Its scores are written to files that `scripts/unseen_test.py run` compares and blends.

Why this method: the notebook's open question was whether hand-made inputs throw something away. A
GRU is the plain choice for "read a list in order" and trains in about a minute on a laptop GPU.
Signed values are turned to the order's own direction, so the network does not have to learn
buying and selling separately. One pass over the data only: with more it starts to remember single
markets (seen on the old validation weeks).

It is a script, not part of the package, because PyTorch is a large library that the website and
the pipeline do not need. Run it with any Python that has torch, numpy and duckdb:

  UNDERCURRENT_DATA=data uv run python scripts/tape_net.py tape          (no torch needed)
  UNDERCURRENT_DATA=data python scripts/tape_net.py score                (needs torch and a GPU)
"""

from __future__ import annotations

import argparse
import os
import time
from pathlib import Path

import numpy as np

LENGTH, HIDDEN, BATCH, RATE, SEEDS = 128, 96, 2048, 1.5e-3, (0, 1, 2)
SIGNED = [False, True, True, True, False, False]  # tape columns that flip with the direction
GAP = 6 * 3600


def folder(data: Path) -> Path:
    return data / "derived" / "feature_sample" / "tape"


# --- the tape files (run inside the project's environment) ----------------------------------------

def _tape_job(args: tuple) -> int:
    from undercurrent.moves.run import open_reader
    from undercurrent.trades import stages
    from undercurrent.trades.core import LOG_SHIFT, logit

    k, pairs, out = args
    con = open_reader(memory="1GB", spill=Path(out) / f"spill{os.getpid()}")
    con.execute("SET threads = 3")
    o = stages.fetch_orders(con, pairs)
    con.close()
    market = o["k"].astype(np.int64)
    new = np.r_[True, market[1:] != market[:-1]]
    gap = np.log1p(np.maximum(np.diff(o["ts"], prepend=o["ts"][:1]), 0))
    price = logit(o["last_price"])
    step = np.diff(price, prepend=price[:1])
    gap[new] = step[new] = 0
    tape = np.stack([gap / 8, o["direction"] * np.log1p(o["usd"]) / 6, step * 4, price / 3,
                     np.log1p(o["n_fills"]) / 2, o["is_buy"].astype(float) - 0.5], axis=1)
    np.savez(Path(out) / f"part-{k:04d}.npz", tape=tape.astype(np.float16),
             key=(o["block"].astype(np.int64) << LOG_SHIFT) + o["first_log"],
             start=np.flatnonzero(new)[np.cumsum(new) - 1], direction=o["direction"])
    return len(market)


def build_tape() -> None:
    """Every order of the analysed markets in chain order, and where each sampled order sits."""
    import multiprocessing as mp
    import shutil
    from concurrent.futures import ProcessPoolExecutor

    import duckdb

    from undercurrent import config
    from undercurrent.live import feature_sample
    from undercurrent.moves import core as moves_core
    from undercurrent.moves.run import make_chunks, open_reader, universe
    from undercurrent.trades import recipe
    from undercurrent.trades.core import LOG_SHIFT

    out = folder(config.data_dir())
    work = out / "work"
    work.mkdir(parents=True, exist_ok=True)
    con = open_reader()
    chunks = make_chunks(universe(con, moves_core.MoveParams()))
    con.close()
    with ProcessPoolExecutor(3, mp_context=mp.get_context("spawn")) as pool:
        list(pool.map(_tape_job, [(k, c, str(work)) for k, c in enumerate(chunks)]))
    parts = [np.load(f) for f in sorted(work.glob("part-*.npz"))]
    offset = np.cumsum([0] + [len(p["key"]) for p in parts])
    key = np.concatenate([p["key"] for p in parts])
    start = np.concatenate([p["start"] + a for p, a in zip(parts, offset[:-1], strict=True)])
    direction = np.concatenate([p["direction"] for p in parts]).astype(np.int8)
    np.save(out / "tape.npy", np.concatenate([p["tape"] for p in parts]))
    shutil.rmtree(work)

    sample = sorted(feature_sample.cache_dir().glob("sample-*.parquet"))[0]
    t = recipe.load_table(sample, config.moves_path())
    at = duckdb.sql(f"SELECT ts, block, first_log FROM '{sample}' ORDER BY ts, block, first_log"
                    ).fetchnumpy()
    assert (at["ts"] == t.ts).all()
    want = (at["block"].astype(np.int64) << LOG_SHIFT) + at["first_log"]
    order = np.argsort(key)
    pos = order[np.searchsorted(key[order], want)]
    assert (key[pos] == want).all()
    np.save(out / "x.npy", t.x)
    np.savez(out / "rows.npz", pos=pos, start=start[pos], direction=direction[pos], y=t.y,
             y_any=t.y_any, y_lasting=t.y_lasting, ts=t.ts, uniform=t.uniform,
             market=t.market.astype("U32"))
    print(out, len(key), "orders,", len(pos), "sampled")


# --- the network ------------------------------------------------------------------------------

def load(data: Path) -> dict:
    d = folder(data)
    return {"tape": np.load(d / "tape.npy"), "x": np.load(d / "x.npy"),
            **{k: v for k, v in np.load(d / "rows.npz").items()}}


def join(a: dict, rows_a: np.ndarray, b: dict, rows_b: np.ndarray) -> dict:
    """Chosen rows of two data folders as one, with the second tape placed after the first."""
    shift = len(a["tape"])
    out = {"tape": np.concatenate([a["tape"], b["tape"]])}
    for k in a:
        if k != "tape":
            extra = shift if k in ("pos", "start") else 0
            second = b[k][rows_b] + extra if extra else b[k][rows_b]
            out[k] = np.concatenate([a[k][rows_a], second])
    return out


def train_and_score(fit: dict, rows: np.ndarray, test: dict, test_rows: np.ndarray,
                    seeds: tuple[int, ...] = SEEDS) -> np.ndarray:
    """Fit on `rows` of `fit`, return the seeds' average log-odds for `test_rows` of `test`."""
    import torch
    from torch import nn

    device = "cuda"
    signed = torch.tensor(SIGNED, device=device)

    class Net(nn.Module):
        def __init__(self, n_inputs: int) -> None:
            super().__init__()
            self.read = nn.Sequential(nn.Linear(len(SIGNED) + 1, HIDDEN), nn.GELU())
            self.gru = nn.GRU(HIDDEN, HIDDEN, batch_first=True)
            self.focus = nn.Linear(HIDDEN, 1)
            self.table = nn.Sequential(nn.Linear(n_inputs, 256), nn.GELU(), nn.Dropout(0.2),
                                       nn.Linear(256, 128), nn.GELU())
            self.out = nn.Sequential(nn.Dropout(0.2), nn.Linear(2 * HIDDEN + 128, 96), nn.GELU(),
                                     nn.Linear(96, 3))

        def forward(self, tape, table):
            h, _ = self.gru(self.read(tape))
            w = torch.softmax(self.focus(h).squeeze(-1), 1)
            return self.out(torch.cat([h[:, -1], (h * w[..., None]).sum(1), self.table(table)], 1))

    fit_rows = np.flatnonzero(rows)
    pick = np.random.default_rng(0).choice(fit_rows, min(200_000, len(fit_rows)), replace=False)
    cuts = np.nanquantile(fit["x"][pick], np.linspace(0, 1, 65), axis=0)

    def table(x: np.ndarray):
        """Every input as its rank among training orders (-1 to 1) and a missing mark."""
        out = np.empty((len(x), 2 * x.shape[1]), np.float16)
        for j in range(x.shape[1]):
            edge, first = np.unique(cuts[:, j], return_index=True)
            miss = np.isnan(x[:, j])
            rank = np.interp(x[:, j], edge, first / 64) * 2 - 1 if len(edge) > 1 else 0.0
            out[:, 2 * j], out[:, 2 * j + 1] = np.where(miss, 0, rank), miss
        return torch.from_numpy(out).to(device)

    def side(d: dict, i: np.ndarray) -> dict:
        t = {"tape": torch.from_numpy(d["tape"]).to(device), "x": table(d["x"][i])}
        for k in ("pos", "start"):
            t[k] = torch.from_numpy(d[k][i].astype(np.int64)).to(device)
        t["direction"] = torch.from_numpy(d["direction"][i].astype(np.float32)).to(device)
        return t

    def window(t: dict, i):
        at = t["pos"][i][:, None] + torch.arange(-LENGTH + 1, 1, device=device)
        real = at >= t["start"][i][:, None]  # nothing from the market before this one
        q = t["tape"][at.clamp(min=0)].float().clamp(-4, 4)
        q = torch.where(signed, q * t["direction"][i][:, None, None], q) * real[..., None]
        return torch.cat([q, real[..., None].float()], -1)

    _, code, n = np.unique(fit["market"][fit_rows], return_inverse=True, return_counts=True)
    w = np.maximum(n[code], 50.0) ** -0.5
    w = torch.from_numpy((w / w.mean()).astype(np.float32)).to(device)
    y = torch.from_numpy(np.stack([fit[k][fit_rows] for k in ("y", "y_any", "y_lasting")], 1)
                         .astype(np.float32)).to(device)
    part = torch.tensor([1.0, 0.2, 0.5], device=device)  # the two easier questions help it learn
    a, b = side(fit, fit_rows), side(test, np.flatnonzero(test_rows))
    total = np.zeros(int(test_rows.sum()))
    for seed in seeds:
        t0 = time.time()
        torch.manual_seed(seed)
        net = Net(a["x"].shape[1]).to(device)
        opt = torch.optim.AdamW(net.parameters(), RATE, weight_decay=0.02)
        batches = torch.randperm(len(y), device=device).split(BATCH)[: len(y) // BATCH]
        plan = torch.optim.lr_scheduler.OneCycleLR(opt, RATE, total_steps=len(batches) + 1,
                                                   pct_start=0.15)
        for i in batches:
            with torch.autocast("cuda", torch.bfloat16):
                z = net(window(a, i), a["x"][i].float())
            loss = nn.functional.binary_cross_entropy_with_logits(z.float(), y[i], reduction="none")
            opt.zero_grad(set_to_none=True)
            (loss * part * w[i][:, None]).mean().backward()
            nn.utils.clip_grad_norm_(net.parameters(), 1.0)
            opt.step()
            plan.step()
        net.eval()
        with torch.no_grad(), torch.autocast("cuda", torch.bfloat16):
            z = [net(window(b, i), b["x"][i].float())[:, 0].float()
                 for i in torch.arange(len(total), device=device).split(BATCH)]
        total += torch.cat(z).cpu().numpy()
        print(f"  seed {seed}: {len(batches)} batches, {time.time() - t0:.0f} s", flush=True)
    return total / len(seeds)


def score(data: Path) -> None:
    """Scores for both tests of decision 0016, one value per tested order in time order."""
    # the same cut-offs as undercurrent/trades/unseen.py (a test compares them)
    dev_val, unseen_from = 1_794_182_400, 1_788_480_000
    forward_val, forward_test, election_end = 1_790_121_600, 1_790_812_800, 1_733_011_200
    dev, new = load(data), load(data / "unseen")
    lab, lab_new = dev["y"] >= 0, new["y"] >= 0
    test = lab_new & new["uniform"] & (new["ts"] >= unseen_from)
    print("frozen test", flush=True)
    frozen = train_and_score(dev, lab & (dev["ts"] < dev_val - GAP), new, test)
    print("forward test", flush=True)
    both = join(dev, lab & (dev["ts"] < election_end),
                new, lab_new & (new["ts"] < forward_val - GAP))
    later = lab_new & new["uniform"] & (new["ts"] >= forward_test)
    forward = train_and_score(both, np.ones(len(both["y"]), bool), new, later)
    np.savez(folder(data / "unseen") / "scores.npz", frozen=frozen, forward=forward)
    print("saved", folder(data / "unseen") / "scores.npz")


if __name__ == "__main__":
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("step", choices=["tape", "score"])
    step = ap.parse_args().step
    build_tape() if step == "tape" else score(Path(os.environ.get("UNDERCURRENT_DATA", "data")))
