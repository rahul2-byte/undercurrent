// What every page shares: the browser title, page head, table box and pager.
import { useEffect, type ReactNode } from "react";
import { fmtCount } from "../format";

// The browser tab names the page, so several open markets can be told apart.
export function useTitle(title: string | null | undefined) {
  useEffect(() => {
    document.title = title ? `${title} · Undercurrent` : "Undercurrent";
  }, [title]);
}

// Shared page furniture, so that every page opens the same way: a title, what you are looking at
// in one or two sentences, and beside it (`side`) the key to the marks used on the page.

export function PageHead({ title, tab, aside, side, children }: { title: ReactNode; tab?: string; aside?: ReactNode; side?: ReactNode; children?: ReactNode }) {
  useTitle(tab ?? (typeof title === "string" ? title : undefined));
  return (
    <header className={`page-head${side ? " with-side" : ""}`}>
      <div className="page-head-main">
        <h1>{title}</h1>
        {aside && <div>{aside}</div>}
        {children && <p className="lede">{children}</p>}
      </div>
      {side && <div className="page-head-side">{side}</div>}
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

const Chevron = ({ back = false }: { back?: boolean }) => (
  <svg width="8" height="12" viewBox="0 0 8 12" aria-hidden="true">
    <path d={back ? "M6.5 1 1.5 6l5 5" : "M1.5 1l5 5-5 5"} fill="none" stroke="currentColor" strokeWidth="1.5" />
  </svg>
);

/**
 * Where you are in a long list. Above the list it is compact and sits in the row of filters;
 * `foot` is the same control under the list, which also returns to the top of the page.
 */
export function Pager({ page, total, offset, count, onPage, foot = false }: { page: number; total: number; offset: number; count: number; onPage: (p: number) => void; foot?: boolean }) {
  const to = offset + count;
  const go = (p: number) => {
    onPage(p);
    if (foot) window.scrollTo({ top: 0, behavior: "instant" });
  };
  if (foot && page === 0 && to >= total) return null;
  return (
    <nav className={`pager${foot ? " foot" : ""}`} aria-label={foot ? "Pages, below the list" : "Pages"}>
      <span className="pager-count">{total > 0 ? `${fmtCount(offset + 1)} to ${fmtCount(to)} of ${fmtCount(total)}` : ""}</span>
      <button type="button" disabled={page === 0} onClick={() => go(page - 1)} aria-label="Previous page">
        <Chevron back />
        {foot && "Previous"}
      </button>
      <button type="button" disabled={to >= total} onClick={() => go(page + 1)} aria-label="Next page">
        {foot && "Next"}
        <Chevron />
      </button>
    </nav>
  );
}
