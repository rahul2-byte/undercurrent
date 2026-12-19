import { useId, useRef, type ReactNode } from "react";
import { GLOSSARY, type Entry, type TermKey } from "../glossary";

// A word with its plain-language meaning one click away. It uses the browser's popover, so the
// note is never clipped by a table, closes with Escape or a click elsewhere, and works by keyboard.
export default function Term({ k, children }: { k: TermKey; children?: ReactNode }) {
  const id = useId();
  const button = useRef<HTMLButtonElement>(null);
  const note = useRef<HTMLSpanElement>(null);
  const entry: Entry = GLOSSARY[k];

  function place() {
    const b = button.current?.getBoundingClientRect();
    const n = note.current;
    if (!b || !n) return;
    const width = Math.min(320, window.innerWidth - 24);
    n.style.width = `${width}px`;
    n.style.left = `${Math.max(12, Math.min(b.left, window.innerWidth - width - 12))}px`;
    const below = b.bottom + 8;
    n.style.top = `${below + n.offsetHeight > window.innerHeight - 8 ? Math.max(8, b.top - n.offsetHeight - 8) : below}px`;
  }

  return (
    <>
      <button ref={button} type="button" className="term" popoverTarget={id} aria-label={`${typeof children === "string" ? children : entry.name}: what does this mean?`}>
        {children ?? entry.name}
      </button>
      <span ref={note} id={id} popover="auto" className="term-note" role="note" onToggle={(e) => e.newState === "open" && place()}>
        <strong>{entry.name}</strong>
        <span>{entry.plain}</span>
        {entry.example && <span className="muted">{entry.example}</span>}
      </span>
    </>
  );
}
