import { Link } from "react-router";
import "../eval.css"; // the boat scene
import "../data.css";
import { FloatScene } from "./Boat";
import { findings, Verdict } from "./eval/findings";
import { useEvalData } from "./eval/useEvalData";

/**
 * How far the page's method can be trusted, said before its data. The words and numbers come from
 * the same place as the overview, so they cannot disagree. Turn `line` or `numbers` off where the
 * page already says the same thing itself.
 */
export default function FindingNote({ id, line = true, numbers = true }: { id: "trade-anomaly" | "traders" | "wash"; line?: boolean; numbers?: boolean }) {
  const f = findings(useEvalData()).find((x) => x.id === id);
  if (!f) return null;
  const rows = numbers ? f.card.rows : [];
  return (
    <aside className={`card finding-note${rows.length ? "" : " no-numbers"}`} aria-label="What our test found">
      <span className={`finding-note-scene${id === "wash" ? " is-wash" : ""}`}>
        <FloatScene level={f.floats} />
      </span>
      <div className="finding-note-text">
        <p className="finding-note-q">
          {f.question} <Verdict f={f} />
        </p>
        <p className="finding-note-claim">{f.claim}</p>
        <p className="finding-note-line">
          {f.floats === null ? f.card.measure : line && f.card.line} {" "}
          <Link className="go" to={`/evaluation#${f.id}`}>
            The full test
          </Link>
        </p>
      </div>
      {rows.length > 0 && (
        <div className="finding-note-numbers">
          <p>{f.card.measure}</p>
          <dl>
            {rows.map((r) => (
              <div key={r.label}>
                <dt>{r.label}</dt>
                <dd>{r.value}</dd>
              </div>
            ))}
          </dl>
        </div>
      )}
    </aside>
  );
}
