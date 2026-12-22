import { type Finding, Verdict } from "./findings";

// The five results at a glance, for a reader with one minute: each question with its answer, what
// was measured and our number beside the alternative. It reads the same Finding cards as the
// overview, so the two pages cannot disagree.
export default function Scoreboard({ items }: { items: Finding[] }) {
  return (
    <ol className="card scoreboard" aria-label="Summary of results">
      {items.map((f, i) => (
        <li key={f.id}>
          <div className="scoreboard-q">
            <a href={`#${f.id}`}>{f.question}</a>
            <span>
              {i + 1}. {f.area}
            </span>
          </div>
          <div className="scoreboard-answer">
            <Verdict f={f} />
          </div>
          <div className="scoreboard-numbers">
            <p>{f.card.measure}</p>
            {f.card.rows.length > 0 && (
              <dl>
                {f.card.rows.map((r) => (
                  <div key={r.label} className={r.tone}>
                    <dt>
                      <i aria-hidden="true" />
                      {r.label}
                    </dt>
                    <dd>{r.value}</dd>
                  </div>
                ))}
              </dl>
            )}
          </div>
        </li>
      ))}
    </ol>
  );
}
