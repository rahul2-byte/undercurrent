import { useEffect } from "react";
import { Link, useLocation } from "react-router";
import ExplainerSection from "../components/eval/ExplainerSection";
import { headlines } from "../components/eval/headlines";
import LiveSection from "../components/eval/LiveSection";
import MovesSection from "../components/eval/MovesSection";
import TradeSection from "../components/eval/TradeSection";
import TradersSection from "../components/eval/TradersSection";
import { useEvalData } from "../components/eval/useEvalData";
import WashSection from "../components/eval/WashSection";
import { fdate, str } from "../components/eval/evalutil";
import "../eval.css";

// The evaluation page: what each model was tested on, what it scored against its baselines,
// and where it falls short. One section per piece in pipeline order. Every number is read from
// the /api/eval/* endpoints at runtime; a missing file or field shows "n/a".
export default function EvaluationPage() {
  const d = useEvalData();
  const heads = headlines(d);
  const anyLoading = d.moves.loading || d.trade.loading || d.traders.loading || d.wash.loading;
  const { hash } = useLocation();
  useEffect(() => {
    if (hash && !anyLoading) document.getElementById(hash.slice(1))?.scrollIntoView();
  }, [hash, anyLoading]);
  return (
    <>
      <h1>Evaluation</h1>
      <p className="lede">
        What each model was tested on, how it did against a simple baseline, and where it does not work. There is no ground truth for
        "informed" or "wash" trading, so every result is a proxy: injected patterns of known size, a later time period, resampled
        markets for the intervals. Negative results are left in on purpose.
      </p>

      <nav className="eval-jump" aria-label="Sections">
        <a href="#moves">Moves</a>
        <a href="#trade-anomaly">Trade anomaly</a>
        <a href="#traders">Trader scores</a>
        <a href="#wash">Wash trading</a>
        <a href="#explainer">Explainer</a>
        <a href="#live">Live</a>
        <a href="#drift">Drift</a>
      </nav>

      <h2 className="eval-first">Headline findings</h2>
      {anyLoading && heads.length === 0 && <p className="state">Loading…</p>}
      <ol className="findings">
        {heads.map((h) => (
          <li key={h.id}>
            <span className="finding-area">{h.area}</span>
            <span className="finding-text">{h.text}</span>
            <span className="finding-verdict muted">{h.verdict}</span>
            <a href={`#${h.anchor}`} className="finding-link">
              details
            </a>
          </li>
        ))}
      </ol>
      <p className="muted eval-note">
        Evaluation files generated: moves {fdate(str(d.moves.data, "generated_at"))}, trade anomaly {fdate(str(d.trade.data, "generated_at"))},
        traders {fdate(str(d.traders.data, "generated_at"))}, wash {fdate(str(d.wash.data, "generated_at"))}. Regenerate them with the{" "}
        <code>detect-moves</code>, <code>score-trades</code>, <code>score-wallets</code> and <code>detect-wash</code> commands. Scores describe statistical patterns in public
        trade data; they say nothing about anyone's intent. See the <Link to="/wash">wash</Link> and <Link to="/wallets">trader</Link> pages for the
        underlying lists.
      </p>

      <MovesSection state={d.moves} />
      <TradeSection state={d.trade} />
      <TradersSection state={d.traders} />
      <WashSection state={d.wash} />
      <ExplainerSection state={d.explainer} />
      <LiveSection />
    </>
  );
}
