import type { ReactNode } from "react";
import { Link } from "react-router";
import type { ApiState } from "../../useApi";
import { Calm, FloatScene } from "../Boat";
import Loading from "../Loading";
import { TableWrap } from "../Page";
import { Figure } from "./charts";
import { Verdict, type Finding } from "./findings";

// Shared building blocks for the Results page. Every section reads in the same order: the question,
// the answer, the claim; what held up and, with the same weight, the catch; the chart; then further
// figures; then, folded away, how it was tested with every number, and the limits. A reader can
// stop at any point and still have the right idea.

interface SectionProps {
  id: string;
  /** the first five sections show a finding; the live sections pass their own question, title and text */
  finding?: Finding;
  question?: string;
  title?: string;
  verdict?: Pick<Finding, "verdict" | "floats">;
  intro?: ReactNode;
  state: ApiState<unknown>;
  command: string;
  figures?: ReactNode;
  detail: ReactNode;
  limits: ReactNode;
}

export function Section({ id, finding: f, question, title, verdict, intro, state, command, figures, detail, limits }: SectionProps) {
  const missing = !state.loading && (state.error || !state.data);
  const ask = f?.question ?? question;
  const claim = f?.claim ?? title;
  const answer = !missing && (f ?? verdict);
  return (
    <section id={id} className="eval-section" aria-labelledby={`${id}-h`}>
      <header className={`eval-head${f ? " with-scene" : ""}`}>
        {f && (
          <span className="eval-scene">
            <FloatScene level={f.floats} />
          </span>
        )}
        <h2 id={`${id}-h`}>
          {ask && ask !== claim && (
            <span className="finding-ask">
              {ask} {answer && <Verdict f={answer} />}
            </span>
          )}
          {claim}
        </h2>
      </header>
      {state.loading && <Loading what="this evaluation" rows={4} />}
      {missing && (
        <>
          {state.error && state.error !== "Not found" && <p className="state error">Could not load this evaluation: {state.error}.</p>}
          <Calm title="No result to show yet">
            If this evaluation has not been run yet, create it with <code>uv run undercurrent {command}</code> and reload the page.
          </Calm>
        </>
      )}
      {!state.loading && !missing && (
        <>
          {f ? (
            <div className="finding">
              <div className="finding-text">
                <h3>What we found</h3>
                <p>{f.body}</p>
                {f.catch && (
                  <>
                    <h3>The catch</h3>
                    <p>{f.catch}</p>
                  </>
                )}
                <p className="step-links">
                  <Link className="go" to={f.to}>
                    {f.toLabel}
                  </Link>
                </p>
              </div>
              <div className="card eval-card">
                <Figure caption={f.figure.title} sub={f.figure.sub}>
                  {f.figure.chart}
                </Figure>
              </div>
            </div>
          ) : (
            <div className="prose eval-intro">{intro}</div>
          )}
          {figures && <div className="eval-figs">{figures}</div>}
          <details className="more-detail">
            <summary>How it was tested, with every number</summary>
            {detail}
          </details>
          {limits}
        </>
      )}
    </section>
  );
}

export interface Col {
  h: ReactNode;
  num?: boolean;
}

export function ResultTable({ cols, rows, caption }: { cols: Col[]; rows: string[][]; caption: string }) {
  return (
    <TableWrap label={caption}>
      <table className="eval-table">
        <caption>{caption}</caption>
        <thead>
          <tr>
            {cols.map((c, i) => (
              <th key={i} className={c.num ? "num" : undefined}>
                {c.h}
              </th>
            ))}
          </tr>
        </thead>
        <tbody>
          {rows.map((r, i) => (
            <tr key={i}>
              {r.map((cell, j) => (
                <td key={j} className={cols[j]?.num ? "num" : undefined}>
                  {cell}
                </td>
              ))}
            </tr>
          ))}
        </tbody>
      </table>
    </TableWrap>
  );
}

export function Limits({ items, doc }: { items: string[]; doc: string }) {
  return (
    <details className="more-detail">
      <summary>
        Limits of this result{items.length > 0 && ` (${items.length})`}
      </summary>
      <div className="howto-body">
        <ul>
          {items.map((s) => (
            <li key={s}>{s}</li>
          ))}
        </ul>
        <p className="muted">
          The full method is in the repository: <code>{doc}</code>
        </p>
      </div>
    </details>
  );
}
