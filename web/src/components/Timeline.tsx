import { useEffect, useRef } from "react";
import { fmtUtc } from "../format";
import type { MoveExplanation, TimelineEvent } from "./ExplainTypes";
import "./Explain.css";

// The deterministic timeline: pre-move orders, the start trade, news GDELT saw, the end of the
// move and the persistence checkpoints, sorted by time. Trades are exact (second, block, log
// index); news is "seen ~HH:MM +/-15 min" because GDELT's seen time is quantised to 15 minutes.
// Unusual orders are amber. `highlight` is an evidence id picked from the explanation.
function hm(ts: number): string {
  return fmtUtc(ts).slice(11);
}

function When({ e }: { e: TimelineEvent }) {
  if (e.kind === "news") {
    const mins = Math.round(e.uncertainty_s / 60);
    return (
      <span className="tl-time">
        <span className="tl-date">{fmtUtc(e.ts).slice(0, 10)}</span>seen ~{hm(e.ts)} ±{mins} min
      </span>
    );
  }
  return (
    <span className="tl-time">
      <span className="tl-date">{fmtUtc(e.ts).slice(0, 10)}</span>
      {fmtUtc(e.ts, true).slice(11)} UTC
    </span>
  );
}

function Label({ e }: { e: TimelineEvent }) {
  if (e.kind === "news" && e.url) {
    return (
      <span className="tl-label">
        <a href={e.url} target="_blank" rel="noopener noreferrer">
          {e.label}
        </a>
        <span className="tl-meta">
          {e.domain} · {e.match} title match{e.background ? " · background, seen long before the start" : ""}
        </span>
      </span>
    );
  }
  const exact = e.block !== null ? ` · block ${e.block.toLocaleString("en-US")} · log ${e.log_index}` : "";
  return (
    <span className="tl-label">
      {e.label}
      {exact && <span className="tl-meta">{exact.slice(3)}</span>}
    </span>
  );
}

export default function Timeline({ data, highlight }: { data: MoveExplanation; highlight: string | null }) {
  const refs = useRef(new Map<string, HTMLLIElement>());
  useEffect(() => {
    if (highlight) refs.current.get(highlight)?.scrollIntoView({ block: "nearest", behavior: "smooth" });
  }, [highlight]);

  return (
    <>
      <p className={`headline${data.headline.claim ? " claim" : ""}`}>{data.headline.text}</p>
      <ol className="tl">
        {data.timeline.map((e) => (
          <li
            key={e.id}
            ref={(el) => {
              if (el) refs.current.set(e.id, el);
              else refs.current.delete(e.id);
            }}
            className={`k-${e.kind}${e.unusual ? " unusual" : ""}${highlight === e.id ? " hl" : ""}`}
          >
            <When e={e} />
            <Label e={e} />
          </li>
        ))}
      </ol>
    </>
  );
}
