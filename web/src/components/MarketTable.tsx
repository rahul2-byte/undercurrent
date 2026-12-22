import { Link } from "react-router";
import type { MarketSummary } from "../api";
import { fmtCents, fmtCount, fmtStatus, fmtUsd } from "../format";
import { Meter } from "./Inline";
import { TableWrap } from "./Page";
import Term from "./Term";

// The list of markets. The bar is the last YES price on a 0-100¢ scale, so likely and unlikely
// questions can be told apart down the column. There is no picture per row: each one would need its
// own request. On a phone each row becomes a short stack (market.css).
export default function MarketTable({ items }: { items: MarketSummary[] }) {
  return (
    <TableWrap label="Markets">
      <table className="market-table">
        <thead>
          <tr>
            <th>Question</th>
            <th className="num">Volume</th>
            <th className="num">Trades</th>
            <th className="num">Wallets</th>
            <th className="num">
              Last <Term k="yes">price of Yes</Term>
            </th>
            <th>Outcome</th>
          </tr>
        </thead>
        <tbody>
          {items.map((m) => (
            <tr key={m.id}>
              <td className="wide mk-name">
                <Link to={`/markets/${m.id}`}>{m.question}</Link>
                {m.event_title && m.event_title !== m.question && <span className="sub">{m.event_title}</span>}
              </td>
              <td className="num mk-volume">{fmtUsd(m.usd_volume)}</td>
              <td className="num mk-trades" data-label="trades">
                {fmtCount(m.n_trades)}
              </td>
              <td className="num mk-wallets" data-label="wallets">
                {fmtCount(m.n_unique_wallets)}
              </td>
              <td className="num mk-price">
                {fmtCents(m.last_yes_price)}
                <Meter share={m.last_yes_price} width={56} />
              </td>
              <td className="nowrap mk-outcome">
                {m.winner ? (
                  <>
                    Resolved <b className={m.winner === "Yes" ? "yes" : m.winner === "No" ? "no" : ""}>{m.winner}</b>
                  </>
                ) : (
                  fmtStatus(m)
                )}
              </td>
            </tr>
          ))}
        </tbody>
      </table>
    </TableWrap>
  );
}
