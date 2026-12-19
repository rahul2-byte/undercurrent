import { Link } from "react-router";
import type { MarketSummary } from "../api";
import { fmtCents, fmtCount, fmtStatus, fmtUsd } from "../format";
import { Meter } from "./Inline";
import { TableWrap } from "./Page";
import Term from "./Term";

// Market table shared by the Overview (top few) and Markets pages. The bar is the last YES price
// on a 0-100¢ scale.
export default function MarketTable({ items }: { items: MarketSummary[] }) {
  return (
    <TableWrap label="Markets">
      <table>
        <thead>
          <tr>
            <th>Question</th>
            <th className="num">Volume</th>
            <th className="num">Trades</th>
            <th className="num">Wallets</th>
            <th className="num">
              Last <Term k="yes">YES price</Term>
            </th>
            <th>Outcome</th>
          </tr>
        </thead>
        <tbody>
          {items.map((m) => (
            <tr key={m.id}>
              <td className="wide">
                <Link to={`/markets/${m.id}`}>{m.question}</Link>
                {m.event_title && m.event_title !== m.question && <span className="sub">{m.event_title}</span>}
              </td>
              <td className="num">{fmtUsd(m.usd_volume)}</td>
              <td className="num">{fmtCount(m.n_trades)}</td>
              <td className="num">{fmtCount(m.n_unique_wallets)}</td>
              <td className="num">
                {fmtCents(m.last_yes_price)}
                <Meter share={m.last_yes_price} width={56} />
              </td>
              <td className="nowrap">{fmtStatus(m)}</td>
            </tr>
          ))}
        </tbody>
      </table>
    </TableWrap>
  );
}
