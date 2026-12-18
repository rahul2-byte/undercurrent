import type { ReactNode } from "react";
import type { ApiState } from "../../useApi";

// Shared building blocks for the Evaluation page sections.

interface SectionProps {
  id: string;
  title: string;
  verdict: string;
  /** "good" teal, "mixed" muted, "negative" amber (amber = unusual, never red) */
  tone: "good" | "mixed" | "negative";
  state: ApiState<unknown>;
  command: string;
  children: ReactNode;
}

export function Section({ id, title, verdict, tone, state, command, children }: SectionProps) {
  return (
    <section id={id} className="eval-section" aria-labelledby={`${id}-h`}>
      <div className="eval-head">
        <h2 id={`${id}-h`}>{title}</h2>
        <span className={`evbadge evbadge-${tone}`}>{verdict}</span>
      </div>
      {state.loading && <p className="state">Loading {title.toLowerCase()} evaluation…</p>}
      {!state.loading && (state.error || !state.data) && (
        <p className="state">
          Evaluation file not available ({state.error ?? "empty"}). Numbers show as n/a until you run{" "}
          <code>uv run undercurrent {command}</code>.
        </p>
      )}
      {!state.loading && children}
    </section>
  );
}

export interface Col {
  h: string;
  num?: boolean;
}

export function ResultTable({ cols, rows, caption }: { cols: Col[]; rows: string[][]; caption: string }) {
  return (
    <table className="eval-table">
      <caption>{caption}</caption>
      <thead>
        <tr>
          {cols.map((c) => (
            <th key={c.h} className={c.num ? "num" : undefined}>
              {c.h}
            </th>
          ))}
        </tr>
      </thead>
      <tbody>
        {rows.map((r, i) => (
          <tr key={i}>
            {r.map((cell, j) => (
              <td key={j} className={cols[j]?.num ? "num mono" : undefined}>
                {cell}
              </td>
            ))}
          </tr>
        ))}
      </tbody>
    </table>
  );
}

export function Limits({ items, doc }: { items: string[]; doc: string }) {
  return (
    <div className="eval-limits">
      <h3>Limitations</h3>
      <ul>
        {items.map((s) => (
          <li key={s}>{s}</li>
        ))}
      </ul>
      <p className="muted">
        Full method, caveats and every number: <code>{doc}</code>
      </p>
    </div>
  );
}
