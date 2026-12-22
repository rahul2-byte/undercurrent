// What happened around one price move: the rule-based explanation and its timeline.
import { useEffect, useRef, type ReactNode } from "react";
import type { MoveExplanation, TimelineEvent, Explanation } from "../api";
import { fmtDate, fmtUtc } from "../format";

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

export function Timeline({ data, highlight }: { data: MoveExplanation; highlight: string | null }) {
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

// The explanation of a move, written by fixed rules. Evidence ids in the text are buttons;
// picking one highlights the item on the timeline.
const DRIVER_LABELS = { news: "News-led", flow: "Flow-led", unclear: "Unclear" } as const;
const CITE = /\[((?:move|trade|order|wallet|news|persist):[^\]\s]+)\]/g;

function shortId(id: string): string {
  const kind = id.split(":", 1)[0];
  const tail = id.slice(kind.length + 1);
  if (kind === "persist") return `after ${tail.split(":").pop()}`;
  return kind === "wallet" || kind === "news" || kind === "move" ? `${kind} ${tail.slice(0, 6)}` : `${kind} ${tail}`;
}

function Cite({ id, shown, onPick, active }: { id: string; shown: Set<string>; onPick: (id: string) => void; active: string | null }) {
  const on = shown.has(id);
  return (
    <button
      type="button"
      className={`cite${on ? "" : " off"}${active === id ? " on" : ""}`}
      title={on ? `Show ${id} on the timeline` : `${id} (not a timeline item)`}
      onClick={() => on && onPick(id)}
    >
      {shortId(id)}
    </button>
  );
}

function Text({ text, ...rest }: { text: string; shown: Set<string>; onPick: (id: string) => void; active: string | null }) {
  const parts: ReactNode[] = [];
  let last = 0;
  for (const m of text.matchAll(CITE)) {
    parts.push(text.slice(last, m.index));
    parts.push(<Cite key={`${m.index}`} id={m[1]} {...rest} />);
    last = (m.index ?? 0) + m[0].length;
  }
  parts.push(text.slice(last));
  return <p>{parts}</p>;
}

function Body({ e, shown, onPick, active }: { e: Explanation; shown: Set<string>; onPick: (id: string) => void; active: string | null }) {
  const ids = Array.from(new Set(e.timeline.flatMap((t) => t.evidence_ids)));
  return (
    <>
      <Text text={e.summary} shown={shown} onPick={onPick} active={active} />
      {ids.length > 0 && (
        <div className="cited">
          Evidence:
          {ids.map((id) => (
            <Cite key={id} id={id} shown={shown} onPick={onPick} active={active} />
          ))}
        </div>
      )}
      {e.caveats.length > 0 && (
        <ul className="caveats">
          {e.caveats.map((c) => (
            <li key={c}>{c}</li>
          ))}
        </ul>
      )}
      {e.grounding && e.grounding.ok === false && e.grounding.flags && (
        <ul className="flags">
          {e.grounding.flags.map((f) => (
            <li key={f}>Check: {f}</li>
          ))}
        </ul>
      )}
    </>
  );
}

export default function Explain({
  data,
  active,
  onPick,
}: {
  data: MoveExplanation;
  active: string | null;
  onPick: (id: string) => void;
}) {
  const shown = new Set(data.timeline.map((t) => t.id));
  const r = data.rule_explanation;
  return (
    <>
      <div className="card explain-card">
        <h3>
          Rule-based
          <span className={`driver ${r.driver}`}>{DRIVER_LABELS[r.driver]}</span>
          <span className="muted">
            rule {r.rule} · {r.strength} evidence
          </span>
        </h3>
        <Body e={r} shown={shown} onPick={onPick} active={active} />
      </div>
    </>
  );
}
