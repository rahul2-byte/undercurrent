import type { ReactNode } from "react";
import { Link } from "react-router";
import type { ApiState } from "../../useApi";
import { TableWrap } from "../Page";
import { Figure } from "./charts";
import { Verdict, type Finding } from "./findings";

// Shared building blocks for the Results page. Every section reads in the same order: the question,
// the answer, the catch, the chart; then further figures; then, folded away, how it was tested with
// every number, and the limits. A reader can stop at any point and still have the right idea.

interface SectionProps {
  id: string;
  area: string;
  /** the first five sections show a finding; the live sections pass their own title and text */
  finding?: Finding;
  title?: string;
  verdict?: Pick<Finding, "verdict" | "mark">;
  intro?: ReactNode;
  state: ApiState<unknown>;
  command: string;
  figures?: ReactNode;
  detail: ReactNode;
  limits: ReactNode;
}

export function Section({ id, area, finding: f, title, verdict, intro, state, command, figures, detail, limits }: SectionProps) {
  const missing = !state.loading && (state.error || !state.data);
  return (
    <section id={id} className="eval-section" aria-labelledby={`${id}-h`}>
      <p className="eval-area">{area}</p>
      <div className="eval-head">
        <h2 id={`${id}-h`}>{f?.claim ?? title}</h2>
        {!missing && (f || verdict) && <Verdict f={f ?? verdict!} />}
      </div>
      {state.loading && <p className="state">Loading…</p>}
      {missing && (
        <p className="state">
          This evaluation has not been run yet ({state.error ?? "empty"}). Create it with <code>uv run undercurrent {command}</code>.
        </p>
      )}
      {!state.loading && !missing && (
        <>
          {f ? (
            <div className="finding">
              <div className="finding-text">
                <p className="finding-q">{f.question}</p>
                <p>{f.body}</p>
                <p>
                  <strong>The catch.</strong> {f.catch}
                </p>
                <p className="step-links">
                  <Link to={f.to}>{f.toLabel}</Link>
                </p>
              </div>
              <Figure caption={f.figure.title} sub={f.figure.sub}>
                {f.figure.chart}
              </Figure>
            </div>
          ) : (
            <div className="prose">{intro}</div>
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
