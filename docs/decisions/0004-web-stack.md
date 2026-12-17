# 0004: Web stack, FastAPI + React + lightweight-charts

## Context
The project needs a local website with market search, price charts and, later, markers for
price moves and anomalies. The author must be able to explain every part.

## Decision
- API: FastAPI with pydantic response models. Plain SQL in the route functions (no ORM); the
  models give validation and an automatic `/docs` page.
- Frontend: Vite + React + TypeScript, react-router for pages, no UI kit, hand-written CSS
  with a small set of variables. Fonts (IBM Plex) are bundled with `@fontsource`, no CDN.
- Charts: `lightweight-charts` (TradingView, Apache-2.0). It handles dense time series well,
  supports multiple panes (price over volume) and markers, which the later tickets need.
- Dev: Vite proxies `/api` to the API on port 8000.

## Consequences
- Few dependencies: React, react-router, lightweight-charts, two font packages.
- The TypeScript types in `web/src/api.ts` are written by hand to mirror `schemas.py`; if they
  drift, `npm run build` will not notice. Generating them from the OpenAPI schema is a possible
  later step.
- lightweight-charts shows a small TradingView logo; the licence asks to keep it.
