import { Link } from "react-router";
import { headlines } from "./headlines";
import { useEvalData } from "./useEvalData";

// Compact "Key findings" panel for the Overview page; same live data as the Evaluation page.
export default function KeyFindings() {
  const d = useEvalData();
  const heads = headlines(d);
  const loading = d.moves.loading || d.trade.loading || d.traders.loading || d.wash.loading;
  return (
    <section className="keyfind" aria-labelledby="keyfind-h">
      <div className="section-head">
        <h2 id="keyfind-h">Key findings</h2>
        <Link to="/evaluation">Full evaluation, with baselines and limitations</Link>
      </div>
      {loading ? (
        <p className="state">Loading findings…</p>
      ) : (
        <ul>
          {heads.map((h) => (
            <li key={h.id}>
              <span className="finding-area">{h.area}</span>
              <span>
                {h.text}. <span className="muted">{h.verdict}.</span>
              </span>
            </li>
          ))}
        </ul>
      )}
    </section>
  );
}
