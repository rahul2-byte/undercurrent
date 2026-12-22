"""The record of one replayed run: what the live board said, and what happened.

What: reads the threads of a run (`undercurrent replay ... --name december`) and writes
`live_record_eval.json`: how many forecasts came true with a 95% interval, the same for the
control markets drawn at random, moves that had no forecast, how far ahead the hits were, and each
day on its own.

Why this way: `fit-live-forecast` tests the model on a 1-in-10 sample of orders. This tests the
whole loop as a reader sees it: the engine, the posting rules and the detector that judges. The
interval resamples events, not forecasts, because the markets of one match move together. Days on
which the run began or ended are kept; a forecast counts only when its time is up.

Usage: uv run python scripts/live_record.py [run]
"""

import json
import sys
from collections import Counter, defaultdict
from datetime import UTC, datetime

import duckdb
import numpy as np

from undercurrent import config
from undercurrent.api import threads as api
from undercurrent.api.live import _db, _query, _summary
from undercurrent.live.store import verify
from undercurrent.live.threads import GRACE_S
from undercurrent.trades.core import HORIZON_S
from undercurrent.trades.evaluate import categorize

DRAWS = 2000


def share(items: list, events: dict[str, str]) -> dict:
    """How many came true, with an interval from resampled events."""
    groups = defaultdict(list)
    for t in items:
        groups[events.get(t.market_id, t.market_id)].append(t.status == "true")
    hits = np.array([sum(g) for g in groups.values()])
    n = np.array([len(g) for g in groups.values()])
    pick = np.random.default_rng(7).integers(0, len(n), (DRAWS, len(n)))
    draws = hits[pick].sum(1) / n[pick].sum(1)
    return {"n": int(n.sum()), "true": int(hits.sum()), "share": float(hits.sum() / n.sum()),
            "ci95": np.quantile(draws, [0.025, 0.975]).round(4).tolist(), "events": len(n)}


def main() -> None:
    name = sys.argv[1] if len(sys.argv) > 1 else "december"
    s = _summary(name)
    start, _, last = s["state"][:3]
    with _db(name) as con:
        rows = _query(con, f"SELECT {api.COLS}, {api.FIRST} FROM threads t ORDER BY opened_ts")
        found = [api._thread(r, True, set()) for r in rows]
        log = verify(con)
    with duckdb.connect(str(config.warehouse_path()), read_only=True) as w:
        events = dict(w.execute("SELECT id, event_id FROM markets WHERE id IN "
                                "(SELECT unnest(?))", [list({t.market_id for t in found})])
                      .fetchall())
    events = {k: v for k, v in events.items() if v}
    due = [t for t in found if t.opened_ts + HORIZON_S + GRACE_S <= last
           and t.status in ("true", "false")]
    said = [t for t in due if t.type == "forecast"]
    drawn = [t for t in due if t.type == "control"]
    hits = [t for t in said if t.status == "true"]
    if not hits or not drawn:
        raise SystemExit(f"run {name} has no finished predictions to score yet")
    leads = np.array([t.result["lead_s"] for t in hits])
    day = lambda ts: datetime.fromtimestamp(ts, UTC).strftime("%Y-%m-%d")  # noqa: E731
    days, topics = defaultdict(Counter), defaultdict(Counter)
    for t in said:
        days[day(t.opened_ts)][t.status] += 1
        topics[categorize(t.question or "")][t.status] += 1
    for t in found:
        if t.type == "surprise" and t.status == "missed":
            days[day(t.opened_ts)]["missed"] += 1
    record = api._record(found, last)
    out = {
        "generated_at": datetime.now(UTC).isoformat(timespec="seconds"), "run": name,
        "from_ts": start, "to_ts": last, "forecasts": share(said, events),
        "controls": share(drawn, events), "said_mean": float(np.mean([t.p for t in said])),
        "missed": record.missed, "too_late": record.void, "recall": record.recall,
        "lead_s": {f"p{q}": float(np.quantile(leads, q / 100)) for q in (10, 25, 50, 75, 90)},
        "ahead_15_min": float((leads >= 900).mean()),
        "kinds": dict(Counter(t.result.get("kind", "pending") for t in hits)),
        "days": [{"day": k, **{s: v[s] for s in ("true", "false", "missed")}}
                 for k, v in sorted(days.items())],
        "topics": {k: {"true": v["true"], "false": v["false"]} for k, v in topics.items()},
        "log": {"posts": log["posts"], "broken_at": log["broken_at"]}}
    path = config.derived_dir() / "eval" / "live_record_eval.json"
    path.write_text(json.dumps(out, indent=1))
    print(json.dumps(out, indent=1))


if __name__ == "__main__":
    main()
