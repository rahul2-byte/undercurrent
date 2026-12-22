import { fmtCount, fmtUsd } from "../format";
import "../data.css";
import { fmtCi, fmtLogit, fmtPercentile, fmtQ, isSignificant, type WalletRow } from "../walletApi";
import Address from "./Address";
import { EdgeMark } from "./Inline";
import { TableWrap } from "./Page";
import { NoReason, sentence } from "./Reasons";
import Term from "./Term";

// The trader feed. Each wallet's edge is drawn with its 95% range on one shared scale around zero:
// a solid dot means the range is clear of zero. Bold marks q < 0.1 and the top 1% unusual score.
// When the list is ranked by edge after price, the drawing and the luck check show that measure,
// and bold needs a pass both before and after the price.
// The column the list is sorted by is the strongest; on a phone each row becomes a short block.
export default function WalletTable({ items, sort = "edge", adjusted = false }: { items: WalletRow[]; sort?: string; adjusted?: boolean }) {
  const byAdj = sort === "edge_adjusted";
  const shown = (w: WalletRow) => (byAdj ? { value: w.edge_adj, lo: w.edge_adj_lo, hi: w.edge_adj_hi } : { value: w.edge, lo: w.edge_lo, hi: w.edge_hi });
  // One scale for the whole page, so rows can be compared; at least ±1 so tiny edges look tiny.
  const scale = Math.max(1, ...items.map(shown).flatMap((e) => [e.lo, e.hi, e.value]).map((v) => Math.abs(v ?? 0)));
  const lead = (key: string) => (sort === key ? " lead" : "");
  return (
    <TableWrap label="Traders">
      <table className="d-table">
        <thead>
          <tr>
            <th>
              <Term k="wallet">Wallet</Term>
            </th>
            <th>{byAdj ? <><Term k="edgeAdj">Edge after price</Term> with 95% range</> : <><Term k="edge">Edge</Term> with 95% range</>}</th>
            {adjusted && <th className="num">After price</th>}
            <th className="num">Edge</th>
            <th className="num">
              Luck check (<Term k="qvalue">q</Term>){byAdj && " after price"}
            </th>
            <th className="num">Orders</th>
            <th className="num">Markets</th>
            <th className="num">Volume</th>
            <th className="num">
              <Term k="unusual">Unusual</Term>
            </th>
            <th>Why it stands out</th>
          </tr>
        </thead>
        <tbody>
          {items.map((w) => (
            <tr key={`${w.wallet}-${w.period}`}>
              <td className="lead">
                <Address value={w.wallet} />
              </td>
              <td className="nowrap">
                <EdgeMark {...shown(w)} scale={scale} />
              </td>
              {adjusted && (
                <td className={`num${lead("edge_adjusted")}`} data-label="After price">
                  {fmtLogit(w.edge_adj)}
                  <span className="sub">{fmtCi(w.edge_adj_lo, w.edge_adj_hi)}</span>
                </td>
              )}
              <td className={`num${lead("edge")}`} data-label="Edge">
                {fmtLogit(w.edge)}
                <span className="sub">{fmtCi(w.edge_lo, w.edge_hi)}</span>
              </td>
              {byAdj ? (
                <td className={`num${isSignificant(w.q_adj) && isSignificant(w.q_value) ? " hot" : ""}`} data-label="Luck check q">
                  {fmtQ(w.q_adj)}
                  {w.q_adj !== null && <span className="sub">before: {fmtQ(w.q_value)}</span>}
                </td>
              ) : (
                <td className={`num${isSignificant(w.q_value) ? " hot" : ""}`} data-label="Luck check q">
                  {fmtQ(w.q_value)}
                </td>
              )}
              <td className="num" data-label="Orders">
                {fmtCount(w.n_orders)}
              </td>
              <td className="num" data-label="Markets">
                {fmtCount(w.n_markets)}
              </td>
              <td className={`num${lead("volume")}`} data-label="Volume">
                {fmtUsd(w.usd)}
              </td>
              <td className={`num${lead("unusual")}${w.anomaly_pct !== null && w.anomaly_pct >= 0.99 ? " hot" : ""}`} data-label="Unusual">
                {fmtPercentile(w.anomaly_pct)}
              </td>
              <td className="reason-cell full">{w.reasons.length === 0 ? <NoReason /> : sentence(w.reasons[0])}</td>
            </tr>
          ))}
        </tbody>
      </table>
    </TableWrap>
  );
}
