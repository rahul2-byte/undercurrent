"""Command line entry point: `build-warehouse`, `detect-moves`, `evaluate-moves`, `score-trades`,
`fix-block-times`, `score-wallets`, `score-wallets-adjusted`, `forecast-moves`,
`score-premove`, the explainer commands
(`build-evidence`, `fetch-news`, `fetch-gkg`, `match-news`, `explain-rules`, `explain-moves`,
`eval-explainer`), the live ones (`live`, `replay`, `eval-live`, `check-drift`,
`retrain-trades`), the chain commands (`chain-check`, `chain-tail`) and `serve`.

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
    sub.add_parser("fix-block-times", help="replace the 2024 trades' wrong times with real block "
                                           "times from the chain (about 10 minutes; run it before "
                                           "build-warehouse)")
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
    sub.add_parser("forecast-moves", help="chance of a price move within 6 h, on orders after "
                   "the model's correction period; writes data/derived/move_forecast.parquet")
    pm = sub.add_parser("score-premove", help="the rebuilt model's score for every order after its "
                                              "training data, for the orders page")
    pm.add_argument("--workers", type=int, default=3, help="worker processes (at most 4)")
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
    sa = sub.add_parser(
        "score-wallets-adjusted",
        help="wallet edge with the price level taken out (needs score-wallets); writes "
             "wallet_scores_adjusted.parquet and eval/traders_adjusted_eval.json",
    )
    sa.add_argument("--out", default=None, help="write there instead of the derived folder")
    sa.add_argument("--no-checks", action="store_true",
                    help="skip the calibration and bucket-width checks")
    be = sub.add_parser("build-evidence", help="evidence packs (no news yet) for the explainer "
                                               "universe; writes derived/explain/packs_base.jsonl")
    be.add_argument("--limit", type=int, default=None, help="only the N largest moves (dev)")
    fn = sub.add_parser("fetch-news", help="GDELT pass: one request every 6 s, cached, resumable")
    fn.add_argument("--n-info", type=int, default=700, help="largest information moves to search")
    fn.add_argument("--n-reverted", type=int, default=100, help="largest reverted moves (contrast)")
    fn.add_argument("--max-minutes", type=float, default=90, help="stop after this long")
    fg = sub.add_parser("fetch-gkg", help="download GDELT raw GKG files into the daily title "
                        "index; resumable, stops if the server refuses")
    fg.add_argument("--range", dest="ranges", action="append",
                    choices=["recent_2026", "election_2024"],
                    help="which window (default: recent_2026, then election_2024)")
    mn = sub.add_parser("match-news", help="match the title index to the moves (run before "
                        "explain-rules)")
    mn.add_argument("--tune", action="store_true", help="instead, compare the title rules on "
                    "real and week-earlier windows; writes derived/eval/news_rule_tuning.json")
    sub.add_parser("explain-rules", help="assemble packs: news, timeline, rule-based explanation, "
                   "grounding, evaluation JSON and the hand-label CSV")
    em = sub.add_parser("explain-moves", help="LLM explanations (Claude Haiku 5.5); needs "
                        "credentials unless --dry-run")
    em.add_argument("--limit", type=int, default=None, help="only the N largest moves")
    em.add_argument("--batch", action="store_true",
                    help="use the Message Batches API (50%% cheaper)")
    em.add_argument("--dry-run", action="store_true",
                    help="write the request payloads and a cost estimate; no API call")
    em.add_argument("--collect", metavar="BATCH_ID", default=None,
                    help="fetch the results of a finished batch started earlier")
    em.add_argument("--provider", choices=["openrouter", "anthropic"], default=None,
                    help="default: openrouter when OPENROUTER_API_KEY is set (env or .env)")
    em.add_argument("--max-usd", type=float, default=5.0,
                    help="stop the run before its reported cost could pass this")
    sub.add_parser("eval-explainer", help="rescore explainer_eval.json (incl. hand labels)")
    cc = sub.add_parser("chain-check", help="compare decoded Polygon logs with the dataset; "
                        "writes derived/eval/chain_eval.json")
    cc.add_argument("--ranges", type=int, default=36, help="random 100-block ranges")
    ct = sub.add_parser("chain-tail", help="follow the chain for a while and print what was seen")
    ct.add_argument("--minutes", type=float, default=15)
    ct.add_argument("--resume", action="store_true",
                    help="continue after the last --resume run instead of from now")
    rp = sub.add_parser("replay", help="run the live engine on past trades from the warehouse; "
                                       "writes data/live/<name>/")
    rp.add_argument("--from", dest="start", required=True, help="UTC, e.g. 2026-12-08")
    rp.add_argument("--to", dest="end", required=True, help="UTC, exclusive, e.g. 2026-12-12")
    rp.add_argument("--speed", default="max", help="max (default), or a multiple of real time")
    rp.add_argument("--name", default="replay-demo", help="run folder under data/live/")
    rp.add_argument("--fresh", action="store_true",
                    help="delete the run's output and start over (default: resume it)")
    rp.add_argument("--metadata", default="chain", choices=("chain", "warehouse"),
                    help="chain (default): market end dates are unknown, as on the live chain; "
                         "warehouse: use them, to compare with the batch job")
    rp.add_argument("--record", action="store_true",
                    help="keep every scored order with its features (for check-drift)")
    lv = sub.add_parser("live", help="run the live engine on the Polygon chain; Ctrl-C saves and "
                                     "stops, the same command resumes")
    lv.add_argument("--name", default="live", help="run folder under data/live/")
    start = lv.add_mutually_exclusive_group()
    start.add_argument("--catch-up", action="store_true",
                       help="the default for a new run: fetch every block since the warehouse "
                            "ends, then follow the head (can take hours)")
    start.add_argument("--quick", action="store_true",
                       help="a new run starts at the head instead; it has no recent history, so "
                            "it scores little for hours and marks alerts as limited")
    lv.add_argument("--history-hours", type=float, default=0,
                    help="with --quick: start this far back, so predictions have their history "
                         "(24 is enough; about 2 hours of catching up)")
    lv.add_argument("--fresh", action="store_true", help="delete the run and start over")
    lv.add_argument("--retention-days", type=float, default=30,
                    help="how long trade files are kept (about 100 MB a day)")
    sub.add_parser("fit-live-forecast", help="train the forecast the live engine publishes")
    cd = sub.add_parser("check-drift", help="compare recent live or replayed orders with the "
                                            "training period; writes derived/eval/drift.json")
    cd.add_argument("--run", default=None, help="run with recorded orders (default: the newest)")
    cd.add_argument("--days", type=float, default=7, help="how much of the run to look at")
    rt = sub.add_parser("retrain-trades", help="train a challenger pre-move model and promote it "
                                               "only if clearly better on later data")
    rt.add_argument("--dry-run", action="store_true", help="report only; write no model")
    rt.add_argument("--live-run", default=None,
                    help="also use this run's trade files after the warehouse ends")
    rt.add_argument("--test-days", type=float, default=7)
    rt.add_argument("--val-days", type=float, default=10)
    ev = sub.add_parser("eval-live", help="replay checks: parity with the batch jobs, alert "
                                          "statistics, speed, later trades, crash recovery")
    ev.add_argument("--from", dest="start", default="2026-12-08")
    ev.add_argument("--to", dest="end", default="2026-12-12")
    ev.add_argument("--only", default=None,
                    help="comma-separated steps: run,parity,stats,speed,later,crash")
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
    elif args.command == "fix-block-times":
        import json

        from undercurrent.warehouse.block_times import fix

        print(json.dumps(fix(log=lambda m: print(m, flush=True)), indent=1))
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
    elif args.command == "forecast-moves":
        import json

        from undercurrent.trades.forecast import build

        print(json.dumps(build(log=lambda m: print(m, flush=True)), indent=1))
    elif args.command == "score-premove":
        import json

        from undercurrent.trades.premove import build

        print(json.dumps(build(workers=args.workers, log=lambda m: print(m, flush=True)),
                         indent=1))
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
    elif args.command == "score-wallets-adjusted":
        from pathlib import Path

        from undercurrent.wallets.adjusted import score_wallets_adjusted

        score_wallets_adjusted(out_dir=Path(args.out) if args.out else None,
                               checks=not args.no_checks,
                               log=lambda m: print(m, flush=True))
    elif args.command == "build-evidence":
        from undercurrent.explain.pack import build_base_packs, write_base_packs

        print("wrote", write_base_packs(build_base_packs(limit=args.limit)))
    elif args.command == "fetch-news":
        import json

        from undercurrent.news.run import run_pass

        print(json.dumps(run_pass(args.n_info, args.n_reverted, log=lambda m: print(m, flush=True),
                                  max_minutes=args.max_minutes),
                         indent=2))
    elif args.command == "fetch-gkg":
        from undercurrent.news.gkg import Downloader

        stats = Downloader(log=lambda m: print(m, flush=True)).run(
            args.ranges or ["recent_2026", "election_2024"])
        raise SystemExit(3 if stats["stopped"] else 0)
    elif args.command == "match-news":
        import json

        from undercurrent.news.match import match_news, tune

        def say(m):
            print(m, flush=True)

        if args.tune:
            res = tune(log=say)
            out = config.derived_dir() / "eval" / "news_rule_tuning.json"
            out.write_text(json.dumps(res, indent=1))
            print(json.dumps(res, indent=1))
        else:
            print(json.dumps(match_news(log=say), indent=1))
    elif args.command in ("explain-rules", "eval-explainer"):
        from undercurrent.explain.pipeline import explain_rules, rescore

        print(explain_rules() if args.command == "explain-rules" else rescore())
    elif args.command == "explain-moves":
        from undercurrent.explain.llm import cli_explain_moves

        raise SystemExit(cli_explain_moves(args.limit, args.batch, args.dry_run, args.collect,
                                           provider=args.provider, max_usd=args.max_usd))
    elif args.command == "chain-check":
        import json

        from undercurrent.live.source import chain_check

        print(json.dumps(chain_check(n_ranges=args.ranges), indent=2))
    elif args.command == "chain-tail":
        import json

        from undercurrent.live.source import chain_tail

        print(json.dumps(chain_tail(args.minutes, resume=args.resume), indent=2))
    elif args.command == "replay":
        import json

        from undercurrent.live.engine_run import parse_time, run_replay
        from undercurrent.live.runner import RunnerError, replay_guard

        speed = None if args.speed == "max" else float(args.speed.rstrip("x"))
        start, end = parse_time(args.start), parse_time(args.end)
        try:
            with replay_guard(args.name, speed=speed, from_ts=start, to_ts=end):
                summary = run_replay(start, end, args.name, speed=speed, fresh=args.fresh,
                                     record=args.record, metadata=args.metadata,
                                     log=lambda m: print(m, flush=True))
        except RunnerError as err:
            raise SystemExit(str(err)) from None
        print(json.dumps(summary, indent=2))
    elif args.command == "live":
        import json

        from undercurrent.live.runner import RunnerError, run_live

        try:
            summary = run_live(args.name, quick=args.quick, fresh=args.fresh,
                               history_hours=args.history_hours,
                               retention_days=args.retention_days,
                               log=lambda m: print(m, flush=True))
        except RunnerError as err:
            raise SystemExit(str(err)) from None
        except KeyboardInterrupt:
            raise SystemExit("aborted; the last saved checkpoint stays") from None
        print(json.dumps(summary, indent=2))
    elif args.command == "fit-live-forecast":
        from undercurrent.live.forecast import fit

        fit(log=lambda m: print(m, flush=True))
    elif args.command == "check-drift":
        from undercurrent.live.drift import check_drift

        check_drift(args.run, args.days, log=lambda m: print(m, flush=True))
    elif args.command == "retrain-trades":
        from undercurrent.live.retrain import retrain

        retrain(dry_run=args.dry_run, live_run=args.live_run, test_days=args.test_days,
                val_days=args.val_days, log=lambda m: print(m, flush=True))
    elif args.command == "eval-live":
        from undercurrent.live.engine_eval import eval_live

        eval_live(args.start, args.end, only=args.only.split(",") if args.only else None)
    elif args.command == "serve":
        import uvicorn

        uvicorn.run(
            "undercurrent.api.main:app", host="127.0.0.1", port=args.port, reload=args.reload
        )


if __name__ == "__main__":
    main()
