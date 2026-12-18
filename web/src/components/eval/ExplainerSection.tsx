import { NA, fdate, str } from "./evalutil";
import type { Json } from "./useEvalData";
import type { ApiState } from "../../useApi";

// HUB-47 (the LLM move explainer) adds /api/eval/explainer. Until it answers, this section is a
// single "pending" line. When it does answer we do not know its exact shape, so we show every
// scalar it contains as a plain key/value table instead of guessing at fields.

function flatten(o: unknown, prefix = "", depth = 0, out: [string, string][] = []): [string, string][] {
  if (o === null || o === undefined) return out;
  if (typeof o !== "object") {
    out.push([prefix, typeof o === "number" ? (Number.isInteger(o) ? o.toLocaleString("en-US") : o.toPrecision(4)) : String(o)]);
    return out;
  }
  if (Array.isArray(o)) {
    if (o.every((x) => typeof x !== "object")) out.push([prefix, o.join(", ")]);
    return out;
  }
  if (depth > 3) return out;
  for (const [k, v] of Object.entries(o as Record<string, unknown>)) flatten(v, prefix ? `${prefix}.${k}` : k, depth + 1, out);
  return out;
}

export default function ExplainerSection({ state }: { state: ApiState<Json> }) {
  const d = state.data;
  const rows = d ? flatten(d).slice(0, 40) : [];
  return (
    <section id="explainer" className="eval-section" aria-labelledby="explainer-h">
      <div className="eval-head">
        <h2 id="explainer-h">5. Move explainer</h2>
        <span className="evbadge evbadge-mixed">{d ? "Evaluation available" : "Pending"}</span>
      </div>
      {state.loading && <p className="state">Loading explainer evaluation…</p>}
      {!state.loading && !d && (
        <p className="eval-text muted">Explainer evaluation: pending (HUB-47).</p>
      )}
      {d && (
        <>
          <p className="eval-text">
            Results reported by the explainer evaluation (generated {fdate(str(d, "generated_at"))}). Method and limits:{" "}
            <code>docs/methods/explainer.md</code> (in progress).
          </p>
          <table className="eval-table narrow">
            <caption>Explainer evaluation, as reported by /api/eval/explainer</caption>
            <thead>
              <tr>
                <th>Field</th>
                <th className="num">Value</th>
              </tr>
            </thead>
            <tbody>
              {rows.length === 0 && (
                <tr>
                  <td>{NA}</td>
                  <td className="num mono">{NA}</td>
                </tr>
              )}
              {rows.map(([k, v]) => (
                <tr key={k}>
                  <td className="mono">{k}</td>
                  <td className="num mono">{v}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </>
      )}
    </section>
  );
}
