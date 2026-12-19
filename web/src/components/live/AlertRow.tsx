import { fmtCents, fmtPp, fmtUsd } from "../../format";
import type { LiveAlert } from "../../liveApi";
import { Arrow } from "../MoveBits";
import AlertDetail from "./AlertDetail";
import Badges from "./Badges";
import { fmtDelay, fmtWhen } from "./format";

const TYPE: Record<LiveAlert["type"], string> = { move: "Price move", order: "Unusual order", wash: "Wash-like" };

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
          {a.reason ? `: ${a.reason}` : ""}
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
  onToggle,
}: {
  a: LiveAlert;
  run: string;
  open: boolean;
  latest: number | null;
  paused: boolean;
  onToggle: () => void;
}) {
  const panel = `alert-${a.id.replace(/[^a-zA-Z0-9]/g, "-")}`;
  return (
    <li className={`live-item${a.type === "order" ? " unusual" : ""}${a.status === "withdrawn" ? " withdrawn" : ""}`}>
      <button type="button" className="live-row" aria-expanded={open} aria-controls={panel} onClick={onToggle}>
        <span className="live-when mono muted">{fmtWhen(a.created_ts, latest)}</span>
        <span className="live-type">
          {a.type === "order" && <span className="swatch" aria-hidden />}
          {TYPE[a.type]}
        </span>
        <span className="live-main">
          <span className="live-question">{a.question ?? <span className="muted">Market not named yet ({a.market_id.slice(0, 14)}…)</span>}</span>
          <span className="live-summary">
            <Summary a={a} />
          </span>
        </span>
        <span className="live-side">
          <Badges a={a} />
          <span className="muted live-delay">found after {fmtDelay(a.delay_s)}</span>
        </span>
      </button>
      <div id={panel} className="live-detail" hidden={!open}>
        {open && <AlertDetail run={run} id={a.id} paused={paused} />}
      </div>
    </li>
  );
}
