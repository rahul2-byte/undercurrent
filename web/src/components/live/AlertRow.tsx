import { sentence } from "../Reasons";
import { fmtCents, fmtPp, fmtUsd } from "../../format";
import type { LiveAlert } from "../../liveApi";
import { Arrow } from "../MoveBits";
import AlertDetail from "./AlertDetail";
import Badges, { type SharedTags } from "./Badges";
import { fmtDelay, fmtWhen } from "./format";

// One alert as a calm row: when, what kind, which market and the figure that matters. The row is a
// button that opens the full record under it.

const TYPE: Record<LiveAlert["type"], [label: string, dot: string]> = { move: ["Price move", "move"], order: ["Unusual order", ""], wash: ["Wash-like", "wash"] };

function Summary({ a }: { a: LiveAlert }) {
  if (a.type === "move") {
    return (
      <>
        {a.direction && <Arrow direction={a.direction} />} {a.delta_pp === null ? "" : fmtPp(a.delta_pp)}
        <span className="muted">
          {" "}
          {fmtCents(a.p_before)} → {fmtCents(a.p_end)}
          {a.usd !== null && ` on ${fmtUsd(a.usd)}`}
        </span>
      </>
    );
  }
  if (a.type === "order") {
    return (
      <>
        {a.direction && <Arrow direction={a.direction} />} {a.usd === null ? "" : fmtUsd(a.usd)}
        <span className="muted">
          {" "}
          at {fmtCents(a.yes_price)}
          {a.reason ? `. ${sentence(a.reason)}` : ""}
        </span>
      </>
    );
  }
  return (
    <>
      {a.usd === null ? "" : fmtUsd(a.usd)}
      <span className="muted"> passed among {a.n_wallets} wallets</span>
    </>
  );
}

export default function AlertRow({
  a,
  run,
  open,
  latest,
  paused,
  shared,
  onToggle,
}: {
  a: LiveAlert;
  run: string;
  open: boolean;
  latest: number | null;
  paused: boolean;
  shared: SharedTags;
  onToggle: () => void;
}) {
  const panel = `alert-${a.id.replace(/[^a-zA-Z0-9]/g, "-")}`;
  return (
    <li className={`live-item${a.status === "withdrawn" ? " withdrawn" : ""}`}>
      <button type="button" className="live-row" aria-expanded={open} aria-controls={panel} onClick={onToggle}>
        <span className="live-when mono muted">{fmtWhen(a.created_ts, latest)}</span>
        <span className="live-type">
          <i className={`dot ${TYPE[a.type][1]}`} aria-hidden="true" />
          {TYPE[a.type][0]}
        </span>
        <span className="live-main">
          <span className="live-question">{a.question ?? <span className="muted">Market not named yet ({a.market_id.slice(0, 14)}…)</span>}</span>
          <span className="live-summary">
            <Summary a={a} />
          </span>
        </span>
        <Badges a={a} shared={shared} />
        <span className="muted live-delay">found after {fmtDelay(a.delay_s)}</span>
        <svg className="live-chevron" width="12" height="8" viewBox="0 0 12 8" aria-hidden="true">
          <path d="M1 1.5l5 5 5-5" fill="none" stroke="currentColor" strokeWidth="1.5" />
        </svg>
      </button>
      <div id={panel} className="live-detail" hidden={!open}>
        {open && <AlertDetail run={run} id={a.id} paused={paused} />}
      </div>
    </li>
  );
}
