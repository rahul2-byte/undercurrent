"""The `undercurrent` command: one subcommand per step, in the order the steps are run.

Why a small argparse table: one command name for the whole project, no extra dependency, and each
subcommand only calls a Python function that tests call directly. Imports sit inside the functions
so that `serve` does not load scikit-learn and `--help` is instant.
"""

from __future__ import annotations

import argparse
import json


def say(message) -> None:
    print(message, flush=True)


def show(result: dict) -> None:
    say(json.dumps(result, indent=2, default=str))


# --- the batch steps, in order -----------------------------------------------------------------


def fix_block_times(args) -> None:
    """replace the 2024 trades' wrong times with real block times from the chain (10 min)"""
    from undercurrent.warehouse.block_times import fix

    show(fix(log=say))


def build_warehouse(args) -> None:
    """build data/warehouse.duckdb from the raw parquet files"""
    from undercurrent.warehouse.build import build_warehouse, format_summary

    say(format_summary(build_warehouse()))


def detect_moves(args) -> None:
    """find price moves and evaluate the detector"""
    from undercurrent.moves import evaluate, run

    show(run.detect_moves(workers=args.workers))
    evaluate.evaluate(workers=args.workers)


def score_trades(args) -> None:
    """score every order: how unusual, and how likely before a move"""
    from undercurrent.trades.run import score_trades

    show(score_trades(workers=args.workers))


def score_wallets(args) -> None:
    """trader scores, then the same scores with the buying price taken out"""
    from undercurrent.wallets.adjusted import score_wallets_adjusted
    from undercurrent.wallets.run import score_wallets

    show(score_wallets(workers=args.workers))
    score_wallets_adjusted(log=say)


def detect_wash(args) -> None:
    """find wash-like volume and linked wallets, and evaluate both"""
    from undercurrent.wash import evaluate, run

    summary = run.detect_wash(workers=args.workers)
    show(summary)
    evaluate.evaluate(summary)


def score_premove(args) -> None:
    """the rebuilt model's score for every order after its training data"""
    from undercurrent.trades.premove import build

    show(build(workers=args.workers, log=say))


def forecast_moves(args) -> None:
    """chance of a price move within 6 hours, for the market pages"""
    from undercurrent.trades.forecast import build

    show(build(log=say))


def fetch_gkg(args) -> None:
    """download GDELT's raw news files into a daily title index; resumable"""
    from undercurrent.news.gkg import Downloader

    raise SystemExit(3 if Downloader(log=say).run(["recent_2026", "election_2024"])["stopped"]
                     else 0)


def explain(args) -> None:
    """explain every move: evidence, news, rules and the checks"""
    from undercurrent.explain.run import explain_moves

    show(explain_moves(log=say))


# --- the live engine and the website -----------------------------------------------------------


def fit_live_forecast(args) -> None:
    """train the forecast the live engine publishes (about a minute)"""
    from undercurrent.live.forecast import fit

    fit(log=say)


def replay(args) -> None:
    """run the live engine on past trades; the same command resumes"""
    from undercurrent.live.engine_run import parse_time, run_replay
    from undercurrent.live.runner import replay_guard

    speed = None if args.speed == "max" else float(args.speed.rstrip("x"))
    start, end = parse_time(args.start), parse_time(args.end)
    with replay_guard(args.name, speed=speed, from_ts=start, to_ts=end):
        show(run_replay(start, end, args.name, speed=speed, fresh=args.fresh, log=say))


def live(args) -> None:
    """run the live engine on the Polygon chain; Ctrl-C saves, the same command resumes"""
    from undercurrent.live.runner import run_live

    try:
        show(run_live(args.name, quick=args.quick, fresh=args.fresh,
                      history_hours=args.history_hours, log=say))
    except KeyboardInterrupt:
        raise SystemExit("aborted; the last saved checkpoint stays") from None


def serve(args) -> None:
    """run the API on http://localhost:8000"""
    import uvicorn

    uvicorn.run("undercurrent.api.main:app", host="127.0.0.1", port=args.port,
                reload=args.reload)


def option(*names, **kwargs):
    return names, kwargs


WORKERS = option("--workers", type=int, default=3, help="worker processes")
FRESH = option("--fresh", action="store_true", help="delete the run and start over")
COMMANDS = {
    fix_block_times: [], build_warehouse: [], detect_moves: [WORKERS], score_trades: [WORKERS],
    score_wallets: [WORKERS], detect_wash: [WORKERS], score_premove: [WORKERS],
    forecast_moves: [], fetch_gkg: [], explain: [], fit_live_forecast: [],
    replay: [
        option("--from", dest="start", required=True, help="UTC, e.g. 2026-12-08"),
        option("--to", dest="end", required=True, help="UTC, exclusive, e.g. 2026-12-12"),
        option("--speed", default="max", help="max (default), or a multiple of real time"),
        option("--name", default="replay-demo", help="run folder under data/live/"), FRESH],
    live: [
        option("--name", default="live", help="run folder under data/live/"),
        option("--quick", action="store_true", help="start a new run near the head of the chain "
               "instead of where the warehouse ends"),
        option("--history-hours", type=float, default=0, help="with --quick: start this far back; "
               "24 gives the predictions their full history"), FRESH],
    serve: [option("--port", type=int, default=8000),
            option("--reload", action="store_true", help="restart when the code changes")],
}


def main(argv: list[str] | None = None) -> None:
    parser = argparse.ArgumentParser(prog="undercurrent", description="Undercurrent tools")
    sub = parser.add_subparsers(dest="command", required=True)
    for function, options in COMMANDS.items():
        p = sub.add_parser(function.__name__.replace("_", "-"), help=function.__doc__)
        p.set_defaults(function=function)
        for names, kwargs in options:
            p.add_argument(*names, **kwargs)
    args = parser.parse_args(argv)
    args.function(args)


if __name__ == "__main__":
    main()
