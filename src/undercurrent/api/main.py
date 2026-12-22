"""FastAPI application: `undercurrent.api.main:app`.

What: wires the warehouse connection, CORS and the routes together (warehouse routes and
the derived-data move and trade-score routes).
Why: the website needs JSON, not SQL. Keeping the API a thin, read-only layer over the
warehouse means every number on the site can be traced to one SQL query in routes.py.
CORS allows the Vite dev server (it normally proxies /api, so this is a safety net).
"""

from __future__ import annotations

from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from undercurrent.api import (
    evaluation,
    explain,
    forecast,
    live,
    moves,
    threads,
    trades,
    wallets,
    wash,
)
from undercurrent.api.db import open_warehouse
from undercurrent.api.routes import router


@asynccontextmanager
async def lifespan(app: FastAPI) -> AsyncIterator[None]:
    app.state.con = open_warehouse()
    yield
    app.state.con.close()


def create_app() -> FastAPI:
    app = FastAPI(title="Undercurrent API", lifespan=lifespan)
    app.add_middleware(
        CORSMiddleware,
        allow_origins=["http://localhost:5173", "http://127.0.0.1:5173"],
        allow_methods=["GET"],
        allow_headers=["*"],
    )
    app.include_router(router, prefix="/api")
    app.include_router(moves.router, prefix="/api")
    app.include_router(trades.router, prefix="/api")
    app.include_router(wash.router, prefix="/api")
    app.include_router(wallets.router, prefix="/api")
    app.include_router(explain.router, prefix="/api")
    app.include_router(live.router, prefix="/api")
    app.include_router(threads.router, prefix="/api")
    app.include_router(evaluation.router, prefix="/api")
    app.include_router(forecast.router, prefix="/api")
    return app


app = create_app()
