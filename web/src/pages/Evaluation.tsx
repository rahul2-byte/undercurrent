import { useEffect } from "react";
import { Link, useLocation } from "react-router";
import { MarkKey } from "../components/eval/charts";
import ExplainerSection from "../components/eval/ExplainerSection";
import { findings, Verdict } from "../components/eval/findings";
import LiveSection from "../components/eval/LiveSection";
import MovesSection from "../components/eval/MovesSection";
import TradeSection from "../components/eval/TradeSection";
import TradersSection from "../components/eval/TradersSection";
import { useEvalData } from "../components/eval/useEvalData";
import WashSection from "../components/eval/WashSection";
import { fdate, str } from "../components/eval/evalutil";
import { PageHead, TableWrap } from "../components/Page";
import "../eval.css";

// The results page: what each detector was tested on, how it did against a simple alternative, and
// where it falls short, in pipeline order. Every number is read from the /api/eval/* endpoints at
// runtime; a missing file or field shows "n/a".
export default function EvaluationPage() {
  const d = useEvalData();
  const list = findings(d);
  const anyLoading = d.moves.loading || d.trade.loading || d.traders.loading || d.wash.loading || d.explainer.loading;
  const { hash } = useLocation();
  useEffect(() => {
    if (hash && !anyLoading) document.getElementById(hash.slice(1))?.scrollIntoView();
  }, [hash, anyLoading]);
  const f = (id: string) => list.find((x) => x.id === id)!;

  return (
    <>
      <PageHead title="Does any of it work?">
        Nobody publishes a list of suspicious orders or wash trades, so there are no right answers to check against. Instead, every detector is tested on
        patterns we planted, on data where nothing happened, or on a later period, and compared with the simplest method that could do the same job.{" "}
        <Link to="/guide">How these tests work</Link>.
      </PageHead>

      <TableWrap label="Summary of results">
        <table className="score">
          <thead>
            <tr>
              <th>Detector</th>
              <th>Finding</th>
              <th>Verdict</th>
            </tr>
          </thead>
          <tbody>
            {list.map((x) => (
              <tr key={x.id}>
                <td className="score-area">{x.area}</td>
                <td>
                  <a href={`#${x.id}`}>{x.loading ? "Loading…" : x.claim}</a>
                </td>
                <td>
                  <Verdict f={x} />
                </td>
              </tr>
            ))}
            <tr>
              <td>Live</td>
              <td>
                <a href="#live">Do the live detectors match the offline ones?</a> And <a href="#drift">has the data drifted</a>?
              </td>
              <td />
            </tr>
          </tbody>
        </table>
      </TableWrap>
      <MarkKey />

      <MovesSection state={d.moves} finding={f("moves")} />
      <TradeSection state={d.trade} finding={f("trade-anomaly")} />
      <TradersSection state={d.traders} finding={f("traders")} />
      <WashSection state={d.wash} finding={f("wash")} />
      <ExplainerSection state={d.explainer} finding={f("explainer")} />
      <LiveSection />

      <p className="muted eval-note" style={{ marginTop: "var(--s5)" }}>
        Evaluation files: moves {fdate(str(d.moves.data, "generated_at"))}, orders {fdate(str(d.trade.data, "generated_at"))}, traders{" "}
        {fdate(str(d.traders.data, "generated_at"))}, wash-like volume {fdate(str(d.wash.data, "generated_at"))}, explanations{" "}
        {fdate(str(d.explainer.data, "generated_at"))}.
      </p>
    </>
  );
}
