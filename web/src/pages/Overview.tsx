import { Link } from "react-router";
import type { Overview } from "../api";
import { Figure, MarkKey } from "../components/eval/charts";
import { findings, Verdict } from "../components/eval/findings";
import { useEvalData } from "../components/eval/useEvalData";
import MarketStory from "../components/MarketStory";
import { SectionHead } from "../components/Page";
import Stat from "../components/Stat";
import Term from "../components/Term";
import TopMarkets, { useWashShares } from "../components/TopMarkets";
import { fmtCount, fmtDay, fmtUsd, WINDOW_LABELS } from "../format";
import "../eval.css";
import { useApi } from "../useApi";

const WORDS = ["None", "One", "Two", "Three", "Four", "Five", "Six", "Seven", "Eight", "Nine", "Ten"];

// The whole project in one page, in reading order: the question, one market as an example, the
// five findings with their catches, then the data itself.
export default function OverviewPage() {
  const { data, error, loading } = useApi<Overview>("/api/overview");
  const list = findings(useEvalData());
  const top = data?.top_markets ?? [];
  const shares = useWashShares(top);
  if (loading) return <p className="state">Loading overview…</p>;
  if (error || !data) return <p className="state error">Could not load the overview: {error}. Is the API running?</p>;
  // Count only when every market has an answer, so a failed request cannot lower the number.
  const mostlyWash = shares && top.every((m) => m.id in shares) ? top.filter((m) => (shares[m.id] ?? 0) > 0.5).length : 0;

  return (
    <>
      <header className="hero">
        <h1>We searched {(data.n_trades / 1e6).toFixed(0)} million Polymarket trades for unusual activity. Then we tested the search.</h1>
        <p className="lede">
          On Polymarket people bet on yes/no questions, and every trade is public. Undercurrent looks for sudden price moves, odd orders, skilled traders and
          trades that only make a market look busy. Some of it works. Some of it does not, and that is here too.
        </p>
        <p className="hero-links">
          <Link to="/evaluation">All results</Link>
          <Link to="/guide">New here? Start with the guide</Link>
        </p>
      </header>

      {top[0] && (
        <Figure
          n="1"
          caption={<>One market, as the detectors see it</>}
          sub={
            <>
              "{top[0].question}" The line is the <Term k="yes">YES price</Term>, which reads like a probability: 60¢ means about a 60% chance.
            </>
          }
        >
          <MarketStory market={top[0]} />
        </Figure>
      )}

      <SectionHead title="What we found" note="Five questions, each answered against a simple alternative. The fill of a mark shows which method it stands for:" />
      <MarkKey />
      <div className="findings">
        {list.map((f, i) => (
          <article key={f.id} className="finding" aria-labelledby={`f-${f.id}`}>
            <div className="finding-text">
              <p className="finding-q">{f.question}</p>
              <h3 id={`f-${f.id}`}>{f.claim}</h3>
              <Verdict f={f} />
              <p>{f.body}</p>
              <p>
                {f.catch && <><strong>The catch.</strong> {f.catch}</>}
              </p>
              <p className="step-links">
                <Link to={`/evaluation#${f.id}`}>The full test</Link>
                <Link to={f.to}>{f.toLabel}</Link>
              </p>
            </div>
            <Figure n={String(i + 2)} caption={f.figure.title} sub={f.figure.sub}>
              {f.figure.chart}
            </Figure>
          </article>
        ))}
      </div>

      <SectionHead title="The data" note={<>Two time windows from a public archive of Polymarket's on-chain trades.</>} />
      <div className="stats">
        <Stat label="Trades" value={fmtCount(data.n_trades)} />
        <Stat label="Volume" value={fmtUsd(data.usd_volume)} />
        <Stat label="Markets" value={fmtCount(data.n_markets)} note={<>{fmtCount(data.n_focus_markets)} are <Term k="focus">focus markets</Term></>} />
        <Stat label="Wallets" value={fmtCount(data.n_wallets)} />
        {data.windows.map((w) => (
          <Stat key={w.window} label={WINDOW_LABELS[w.window] ?? w.window} value={fmtUsd(w.usd_volume)} note={`${fmtDay(w.first_ts)} to ${fmtDay(w.last_ts)}, ${fmtCount(w.n_trades)} trades`} />
        ))}
      </div>
      <Figure
        n={String(list.length + 2)}
        caption={
          mostlyWash > 0
            ? `${WORDS[mostlyWash] ?? mostlyWash} of the ${top.length} biggest markets ${mostlyWash === 1 ? "is" : "are"} mostly wash-like volume`
            : `The ${top.length} biggest markets`
        }
        sub={
          <>
            Reported USD volume. The hatched part is <Term k="wash">wash-like</Term>: a pattern in the trades, not a claim about anyone's intent.
          </>
        }
      >
        <TopMarkets items={top} shares={shares} />
      </Figure>
      <p className="more">
        <Link to="/markets">Browse all markets</Link>
      </p>
    </>
  );
}
