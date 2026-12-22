import type { ReactNode } from "react";
import type { Explanation, LLMBlock, MoveExplanation } from "./ExplainTypes";
import "./Explain.css";

// The explanation: the rule-based baseline (always shown) and the LLM panel (the model's
// output when it exists, otherwise a plain "not generated yet" note). Evidence ids in the text
// are buttons; picking one highlights the item on the timeline.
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

function LLMPanel({ llm, ...rest }: { llm: LLMBlock; shown: Set<string>; onPick: (id: string) => void; active: string | null }) {
  if (llm.status === "not_generated" || !llm.explanation) {
    return <p className="muted">{llm.status === "not_generated" ? "LLM explanation not generated yet." : (llm.note ?? llm.status)}</p>;
  }
  const e = llm.explanation;
  return (
    <>
      <h3>
        <span className={`driver ${e.driver}`}>{DRIVER_LABELS[e.driver]}</span>
        <span className="muted">
          {e.confidence} confidence · {llm.model}
          {llm.via ? ` · ${llm.via}` : ""}
        </span>
      </h3>
      <Body e={e} {...rest} />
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
      <div className="card explain-card">
        <h3>LLM explanation</h3>
        <LLMPanel llm={data.llm} shown={shown} onPick={onPick} active={active} />
      </div>
    </>
  );
}
