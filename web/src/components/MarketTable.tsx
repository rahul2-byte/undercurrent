import { Link } from "react-router";
import type { MarketSummary } from "../api";
import { fmtCents, fmtCount, fmtStatus, fmtUsd } from "../format";

// Dense market table shared by the Overview (top 10) and Markets pages.
export default function MarketTable({ items, showEvent = true }: { items: MarketSummary[]; showEvent?: boolean }) {
  return (
    <table>
      <thead>
        <tr>
          <th>Question</th>
          {showEvent && <th>Event</th>}
          <th className="num">Volume</th>
          <th className="num">Trades</th>
          <th className="num">Wallets</th>
          <th className="num">Last YES</th>
          <th>Status</th>
        </tr>
      </thead>
      <tbody>
        {items.map((m) => (
          <tr key={m.id}>
            <td className="wide">
              <Link to={`/markets/${m.id}`}>{m.question}</Link>
            </td>
            {showEvent && <td className="wide muted">{m.event_title}</td>}
            <td className="num mono">{fmtUsd(m.usd_volume)}</td>
            <td className="num mono">{fmtCount(m.n_trades)}</td>
            <td className="num mono">{fmtCount(m.n_unique_wallets)}</td>
            <td className="num mono">{fmtCents(m.last_yes_price)}</td>
            <td className="nowrap">{fmtStatus(m)}</td>
          </tr>
        ))}
      </tbody>
    </table>
  );
}
