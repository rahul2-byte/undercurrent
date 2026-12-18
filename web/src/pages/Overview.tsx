import { Link } from "react-router";
import type { Overview } from "../api";
import KeyFindings from "../components/eval/KeyFindings";
import MarketTable from "../components/MarketTable";
import Stat from "../components/Stat";
import { fmtCount, fmtDay, fmtUsd, WINDOW_LABELS } from "../format";
import "../eval.css";
import { useApi } from "../useApi";

export default function OverviewPage() {
  const { data, error, loading } = useApi<Overview>("/api/overview");
  if (loading) return <p className="state">Loading overview…</p>;
  if (error || !data) return <p className="state error">Could not load the overview: {error}. Is the API running?</p>;

  return (
    <>
      <h1>Overview</h1>
      <p className="lede">
        Trades from Polymarket's public on-chain history, in two time windows. Short-horizon crypto
        "Up or Down" markets are hidden from the market lists (see docs/decisions/0003-focus-markets.md).
      </p>
      <div className="stats">
        <Stat label="Trades" value={fmtCount(data.n_trades)} />
        <Stat label="Volume" value={fmtUsd(data.usd_volume)} />
        <Stat label="Markets" value={fmtCount(data.n_markets)} note={`${fmtCount(data.n_focus_markets)} in focus`} />
        <Stat label="Wallets" value={fmtCount(data.n_wallets)} />
      </div>

      <KeyFindings />

      <h2>Time windows</h2>
      <table>
        <thead>
          <tr>
            <th>Window</th>
            <th>Span (UTC)</th>
            <th className="num">Trades</th>
            <th className="num">Volume</th>
            <th className="num">Markets</th>
            <th className="num">Focus trades</th>
            <th className="num">Focus volume</th>
          </tr>
        </thead>
        <tbody>
          {data.windows.map((w) => (
            <tr key={w.window}>
              <td>{WINDOW_LABELS[w.window] ?? w.window}</td>
              <td className="mono">
                {fmtDay(w.first_ts)} to {fmtDay(w.last_ts)}
              </td>
              <td className="num mono">{fmtCount(w.n_trades)}</td>
              <td className="num mono">{fmtUsd(w.usd_volume)}</td>
              <td className="num mono">{fmtCount(w.n_markets)}</td>
              <td className="num mono">{fmtCount(w.focus_trades)}</td>
              <td className="num mono">{fmtUsd(w.focus_usd_volume)}</td>
            </tr>
          ))}
        </tbody>
      </table>

      <h2>Top focus markets by volume</h2>
      <MarketTable items={data.top_markets} />
      <p className="more">
        <Link to="/markets">Browse all markets</Link>
      </p>
    </>
  );
}
