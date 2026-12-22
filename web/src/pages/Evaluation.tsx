import { useEffect } from "react";
import { Link, useLocation } from "react-router";
import { MarkKey } from "../components/eval/charts";
import ClockSection from "../components/eval/ClockSection";
import ExplainerSection from "../components/eval/ExplainerSection";
import { findings } from "../components/eval/findings";
import ForecastSection from "../components/eval/ForecastSection";
import JumpNav from "../components/eval/JumpNav";
import LiveSection from "../components/eval/LiveSection";
import MovesSection from "../components/eval/MovesSection";
import PredictionsSection from "../components/eval/PredictionsSection";
import Scoreboard from "../components/eval/Scoreboard";
import TradeSection from "../components/eval/TradeSection";
import TradersSection from "../components/eval/TradersSection";
import UnseenSection from "../components/eval/UnseenSection";
import { useEvalData } from "../components/eval/useEvalData";
import WashSection from "../components/eval/WashSection";
import { fdate, str } from "../components/eval/evalutil";
import { PageHead } from "../components/Page";
import "../eval.css";

// The results page, what a reader judges the work by: a scoreboard of the six questions, then for
// each what was tested, how it did against a simple alternative and where it falls short, in
// pipeline order. Every number is read from the /api/eval/* endpoints at runtime; a missing file or
// field shows "n/a".
export default function EvaluationPage() {
  const d = useEvalData();
  const list = findings(d);
  const anyLoading = d.moves.loading || d.trade.loading || d.traders.loading || d.wash.loading || d.explainer.loading || d.unseen.loading || d.coming.loading || d.clock.loading || d.predictions.loading;
  const { hash } = useLocation();
  useEffect(() => {
    if (!hash || anyLoading) return;
    // Two frames: the charts above the target size themselves after their first layout.
    let frame = requestAnimationFrame(() => {
      frame = requestAnimationFrame(() => document.getElementById(hash.slice(1))?.scrollIntoView({ behavior: "instant" }));
    });
    return () => cancelAnimationFrame(frame);
  }, [hash, anyLoading]);
  const f = (id: string) => list.find((x) => x.id === id)!;

  return (
    <>
      <PageHead title="Does any of it work?">
        Nobody publishes a list of truly unusual orders or wash trades, so there are no right answers to check against. Instead, every detector is tested on
        patterns we planted, on data where nothing happened, or on a later period, and compared with the simplest method that could do the same job.{" "}
        <Link to="/guide">How these tests work</Link>.
      </PageHead>

      <Scoreboard items={list} />
      <p className="scoreboard-live">
        Also tested: <a href="#predictions">Do the live predictions come true?</a>, <a href="#unseen">Do the improvements hold on new data?</a>, <a href="#clock">Can the data's own clock be trusted?</a> And running live: <a href="#live">Do the live detectors match the offline ones?</a> and <a href="#drift">Has the data drifted?</a>
      </p>

      <JumpNav
        label="Parts of this page"
        items={[...list.map((x): [string, string] => [x.id, x.area]), ["predictions", "Predictions"], ["unseen", "Untouched weeks"], ["clock", "Wrong clock"], ["live", "Live"], ["drift", "Drift"]]}
      />
      <MarkKey />

      <MovesSection state={d.moves} finding={f("moves")} />
      <TradeSection state={d.trade} finding={f("trade-anomaly")} />
      <ForecastSection d={d} finding={f("move-coming")} />
      <TradersSection state={d.traders} finding={f("traders")} />
      <WashSection state={d.wash} finding={f("wash")} />
      <ExplainerSection state={d.explainer} finding={f("explainer")} />
      <PredictionsSection state={d.predictions} record={d.record.data} />
      <UnseenSection d={d} />
      <ClockSection state={d.clock} />
      <LiveSection />

      <p className="muted eval-note eval-files">
        Evaluation files: moves {fdate(str(d.moves.data, "generated_at"))}, orders {fdate(str(d.trade.data, "generated_at"))}, traders{" "}
        {fdate(str(d.traders.data, "generated_at"))}, wash-like volume {fdate(str(d.wash.data, "generated_at"))}, explanations{" "}
        {fdate(str(d.explainer.data, "generated_at"))}.
      </p>
    </>
  );
}
