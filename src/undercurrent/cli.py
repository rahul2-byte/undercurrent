"""Command line entry point: `build-warehouse`, `detect-moves`, `evaluate-moves`, `score-trades`,
`score-wallets` and `serve`.

Why a small argparse CLI: one command name for the whole project, no extra dependency, and
each subcommand just calls a normal Python function that tests can call directly.
"""

from __future__ import annotations

import argparse

from undercurrent import config


def main(argv: list[str] | None = None) -> None:
    parser = argparse.ArgumentParser(prog="undercurrent", description="Undercurrent tools")
    sub = parser.add_subparsers(dest="command", required=True)
    sub.add_parser("build-warehouse", help="build data/warehouse.duckdb from the raw parquet files")
    dm = sub.add_parser(
        "detect-moves", help="find price moves; writes data/derived/moves.parquet (then evaluates)"
    )
    dm.add_argument("--limit-markets", type=int, default=None,
                    help="only a reproducible random sample of N (market, window) pairs")
    dm.add_argument("--workers", type=int, default=3, help="worker processes (at most 4)")
    dm.add_argument("--no-eval", action="store_true", help="skip the evaluation step")
    sub.add_parser("evaluate-moves", help="rerun only the evaluation (needs moves.parquet)")
    st = sub.add_parser(
        "score-trades",
        help="score every order (unusual / pre-move); writes data/derived/trade_scores.parquet",
    )
    st.add_argument("--limit-markets", type=int, default=None,
                    help="only a reproducible random sample of N (market, window) pairs")
    st.add_argument("--workers", type=int, default=3, help="worker processes (at most 4)")
    st.add_argument("--keep-work", action="store_true", help="keep data/derived/trade_work/")
    dw = sub.add_parser(
        "detect-wash",
        help="find wash-like volume and linked wallets; writes data/derived/wash_*.parquet",
    )
    dw.add_argument("--limit-markets", type=int, default=None,
                    help="dev run on a random sample of N markets (writes to derived/wash_dev/)")
    dw.add_argument("--workers", type=int, default=3, help="worker processes (at most 3)")
    dw.add_argument("--no-eval", action="store_true", help="skip the evaluation step")
    dw.add_argument("--only-eval", action="store_true",
                    help="skip detection; rerun the evaluation from the last run's summary")
    dw.add_argument("--keep-work", action="store_true", help="keep the work folder")
    sw = sub.add_parser(
        "score-wallets",
        help="order markouts and trader scores; writes data/derived/order_markouts.parquet, "
             "wallet_scores.parquet and eval/traders_eval.json",
    )
    sw.add_argument("--limit-markets", type=int, default=None,
                    help="trial run on N sampled (market, window) pairs; writes to derived/dev/")
    sw.add_argument("--workers", type=int, default=3, help="worker processes (at most 3)")
    sw.add_argument("--keep-work", action="store_true", help="keep data/derived/wallet_work/")
    serve = sub.add_parser("serve", help="run the API on http://localhost:8000")
    serve.add_argument("--port", type=int, default=8000)
    serve.add_argument("--reload", action="store_true", help="auto-restart on code changes")
    args = parser.parse_args(argv)

    if args.command == "build-warehouse":
        from undercurrent.warehouse.build import build_warehouse, format_summary

        print(format_summary(build_warehouse()))
    elif args.command == "detect-moves":
        import json

        from undercurrent.moves.evaluate import evaluate
        from undercurrent.moves.run import detect_moves

        summary = detect_moves(limit_markets=args.limit_markets, workers=args.workers)
        print(json.dumps(summary, indent=2))
        if not args.no_eval and not args.limit_markets:
            res = evaluate(workers=args.workers)
            print(f"evaluation written to {config.moves_eval_path()} "
                  f"({res['runtime_seconds']} s)")
    elif args.command == "evaluate-moves":
        from undercurrent.moves.evaluate import evaluate

        res = evaluate()
        print(f"evaluation written to {config.moves_eval_path()} ({res['runtime_seconds']} s)")
    elif args.command == "score-trades":
        import json

        from undercurrent.trades.run import score_trades

        summary = score_trades(limit_markets=args.limit_markets, workers=args.workers,
                               keep_work=args.keep_work)
        print(json.dumps(summary, indent=2, default=str))
    elif args.command == "detect-wash":
        import json

        from undercurrent.wash.run import detect_wash

        if args.only_eval:
            d = config.derived_dir() / ("wash_dev" if args.limit_markets else "")
            summary = json.loads((d / "wash_summary.json").read_text())
        else:
            summary = detect_wash(limit_markets=args.limit_markets, workers=args.workers,
                                  keep_work=args.keep_work)
        print(json.dumps(summary, indent=2, default=str))
        if not args.no_eval:
            from undercurrent.wash.evaluate import evaluate

            res = evaluate(summary, dev=bool(args.limit_markets))
            print(f"evaluation written to {res['path']}")
    elif args.command == "score-wallets":
        import json

        from undercurrent.wallets.run import score_wallets

        summary = score_wallets(limit_markets=args.limit_markets, workers=args.workers,
                                keep_work=args.keep_work)
        print(json.dumps(summary, indent=2, default=str))
    elif args.command == "serve":
        import uvicorn

        uvicorn.run(
            "undercurrent.api.main:app", host="127.0.0.1", port=args.port, reload=args.reload
        )


if __name__ == "__main__":
    main()
