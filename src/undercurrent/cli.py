"""Command line entry point: `undercurrent build-warehouse` and `undercurrent serve`.

Why a small argparse CLI: one command name for the whole project, no extra dependency, and
each subcommand just calls a normal Python function that tests can call directly.
"""

from __future__ import annotations

import argparse


def main(argv: list[str] | None = None) -> None:
    parser = argparse.ArgumentParser(prog="undercurrent", description="Undercurrent tools")
    sub = parser.add_subparsers(dest="command", required=True)
    sub.add_parser("build-warehouse", help="build data/warehouse.duckdb from the raw parquet files")
    serve = sub.add_parser("serve", help="run the API on http://localhost:8000")
    serve.add_argument("--port", type=int, default=8000)
    serve.add_argument("--reload", action="store_true", help="auto-restart on code changes")
    args = parser.parse_args(argv)

    if args.command == "build-warehouse":
        from undercurrent.warehouse.build import build_warehouse, format_summary

        print(format_summary(build_warehouse()))
    elif args.command == "serve":
        import uvicorn

        uvicorn.run(
            "undercurrent.api.main:app", host="127.0.0.1", port=args.port, reload=args.reload
        )


if __name__ == "__main__":
    main()
