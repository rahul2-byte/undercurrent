import { fmtCount, fmtPct0 } from "../../format";
import type { Board } from "../../threadApi";
import { span } from "./words";

// The record of this run. Hits and failures are counted by the same rule, next to what the same
// number of randomly drawn markets did, so that the first number can be judged.

function Row({ label, rate, of, tone }: { label: string; rate: number | null; of: number; tone: string }) {
  return (
    <div className={`score-row ${tone}`}>
      <span className="score-label">{label}</span>
      <span className="score-bar" aria-hidden="true">
        <i style={{ transform: `scaleX(${rate ?? 0})` }} />
      </span>
      <b>{rate === null ? "n/a" : fmtPct0(rate)}</b>
      <span className="score-of">of {fmtCount(of)}</span>
    </div>
  );
}

export default function Score({ board }: { board: Board }) {
  const r = board.record;
  const judged = r.due_true + r.due_false;
  const cells: [string, string][] = [
    ["Time still running", fmtCount(r.open + r.true + r.false - judged)],
    ["Moves we missed", fmtCount(r.missed)],
    ["Typical warning", r.lead_median_s === null ? "n/a" : span(r.lead_median_s)],
  ];
  return (
    <section className="card score" aria-label="Record of this run">
      <h2>{judged ? "Predictions that came true" : "No prediction has run its 6 hours yet"}</h2>
      {judged > 0 ? (
        <>
          <Row label="Our predictions" rate={r.precision} of={judged} tone="ours" />
          <Row label="Random markets" rate={r.control_rate} of={r.control_true + r.control_false} tone="base" />
          <p className="score-note">
            For each prediction, another active market is drawn at random and judged the same way. Only predictions whose 6 hours are over are scored.
          </p>
        </>
      ) : (
        <p className="score-note">
          The first score appears 6 hours and 50 minutes after the first prediction. Hits show up sooner than failures, so an earlier score would flatter the model.
        </p>
      )}
      <dl>
        {cells.map(([k, v]) => (
          <div key={k}>
            <dt>{k}</dt>
            <dd>{v}</dd>
          </div>
        ))}
      </dl>
    </section>
  );
}
