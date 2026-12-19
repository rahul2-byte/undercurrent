import type { ReactNode } from "react";
import { fmtCount } from "../format";

// Shared page furniture, so that every page opens the same way: a title, what you are looking at
// in one or two sentences, and an optional key to the marks.

export function PageHead({ title, aside, children }: { title: ReactNode; aside?: ReactNode; children?: ReactNode }) {
  return (
    <header className="page-head">
      <h1>{title}</h1>
      {aside && <div>{aside}</div>}
      {children && <p className="lede">{children}</p>}
    </header>
  );
}

/** "How to read this" key. Open from the start only where the page cannot be read without it. */
export function HowTo({ label = "How to read this", open = false, children }: { label?: string; open?: boolean; children: ReactNode }) {
  return (
    <details className="howto" open={open}>
      <summary>{label}</summary>
      <div className="howto-body">{children}</div>
    </details>
  );
}

export function SectionHead({ title, note, children }: { title: ReactNode; note?: ReactNode; children?: ReactNode }) {
  return (
    <div className="section-head">
      <h2>{title}</h2>
      {children}
      {note && <p className="section-note">{note}</p>}
    </div>
  );
}

/** Wide tables scroll inside their own box, so a phone never scrolls the page sideways. */
export function TableWrap({ label, children }: { label: string; children: ReactNode }) {
  return (
    <div className="table-wrap" role="region" aria-label={label} tabIndex={0}>
      {children}
    </div>
  );
}

export function Pager({ page, total, offset, count, onPage }: { page: number; total: number; offset: number; count: number; onPage: (p: number) => void }) {
  const to = offset + count;
  return (
    <div className="pager">
      <span className="muted mono">{total > 0 ? `${fmtCount(offset + 1)}–${fmtCount(to)} of ${fmtCount(total)}` : ""}</span>
      <button type="button" disabled={page === 0} onClick={() => onPage(page - 1)}>
        Previous
      </button>
      <button type="button" disabled={to >= total} onClick={() => onPage(page + 1)}>
        Next
      </button>
    </div>
  );
}
