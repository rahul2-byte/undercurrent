import { useEffect, useRef } from "react";
import { fmtDate, fmtUtc } from "../format";
import type { MoveExplanation, TimelineEvent } from "./ExplainTypes";
import "./Explain.css";

// The deterministic timeline: pre-move orders, the start trade, news GDELT saw, the end of the
// move and the persistence checkpoints, sorted by time. Trades are exact (second, block, log
// index); news is "seen ~HH:MM +/-15 min" because GDELT's seen time is quantised to 15 minutes.
// A filled dot is a trade, a hollow one is news and a larger one an unusual order. `highlight` is an
// evidence id picked from the explanation.
function hm(ts: number): string {
  return fmtUtc(ts).slice(11);
}

function When({ e }: { e: TimelineEvent }) {
  if (e.kind === "news") {
    const mins = Math.round(e.uncertainty_s / 60);
    return (
      <span className="tl-time">
        <span className="tl-date">{fmtDate(e.ts)}</span>seen ~{hm(e.ts)} ±{mins} min
      </span>
    );
  }
  return (
    <span className="tl-time">
      <span className="tl-date">{fmtDate(e.ts)}</span>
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

// What was searched, so that "no article" can be read for what it is.
function Searched({ news }: { news: MoveExplanation["news"] }) {
  if (news.coverage !== "gdelt") return null;
  const gap = news.truncated ? " Part of the search is missing, so an article may be absent from this list." : "";
  if (news.source !== "gkg_raw") return <p className="searched muted">News: GDELT search API.{gap}</p>;
  return (
    <p className="searched muted">
      News: article headlines only, GDELT English feed, {news.files_present} of {news.files_expected} 15-minute files from
      24 h before to 6 h after the start.{gap}
    </p>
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
      <Searched news={data.news} />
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
