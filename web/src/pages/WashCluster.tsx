import { useMemo } from "react";
import { Link, useParams } from "react-router";
import Address from "../components/Address";
import Loading from "../components/Loading";
import NetworkGraph, { type GraphEdge, type GraphNode } from "../components/NetworkGraph";
import { PageHead, SectionHead, TableWrap } from "../components/Page";
import Term from "../components/Term";
import { fmtShare } from "../components/WashBits";
import type { ClusterDetail } from "../components/WashTypes";
import { fmtCount, fmtUsd } from "../format";
import { useApi } from "../useApi";
import "../data.css";

// One wash-like cluster (`c-...`, from flagged pairs and rings that share wallets) or one linked
// group (`l-...`, from co-trading). The facts about the group stand beside a graph of its wallets and
// the links between them (volume, or shared markets for linked groups).
export default function WashClusterPage() {
  const { id } = useParams();
  const { data, error, loading } = useApi<ClusterDetail>(`/api/wash/clusters/${id}`);

  const graph = useMemo(() => {
    if (!data) return { nodes: [] as GraphNode[], edges: [] as GraphEdge[] };
    const linked = data.kind === "linked";
    const nodes: GraphNode[] = data.members.map((m) => ({
      id: m.wallet,
      size: linked ? m.n_markets : m.volume,
      hot: m.wash_share !== null && m.wash_share >= 0.1,
      lines: linked
        ? [`${m.n_markets} markets`, m.wash_share !== null ? `wash-like share ${fmtShare(m.wash_share)}` : "no wash-like volume"]
        : [`volume ${fmtUsd(m.volume)}`, `net tokens ${m.net_tokens.toFixed(0)} of ${m.gross_tokens.toFixed(0)} gross`,
           `${m.n_markets} markets`, m.wash_share !== null ? `wallet wash-like share ${fmtShare(m.wash_share)}` : ""].filter(Boolean),
    }));
    const edges: GraphEdge[] = data.edges.map((e) => ({
      a: e.wallet_a,
      b: e.wallet_b,
      weight: linked ? e.n_markets : e.usd,
      label: linked ? `${e.n_markets} markets, lift ${e.lift?.toFixed(0)}x` : `${fmtUsd(e.usd)} in ${e.n_markets} market(s)`,
    }));
    return { nodes, edges };
  }, [data]);

  if (loading) return <Loading what="this group" />;
  if (error || !data) return <p className="state error">Could not load this cluster: {error}.</p>;
  const linked = data.kind === "linked";

  return (
    <>
      <p className="crumb"><Link to="/wash">Wash-like volume</Link> / group {data.id}</p>
      <PageHead title={linked ? "Linked wallets" : "Wash-like group"}>
        {linked
          ? `${fmtCount(data.n_wallets)} wallets that place same-direction orders at the same moments far more often than chance. That is a correlation, not proof of one owner.`
          : `${fmtCount(data.n_wallets)} wallets passed tokens among themselves in ${fmtCount(data.n_markets)} ${data.n_markets === 1 ? "market" : "markets"} and ended up holding almost nothing new.`}
      </PageHead>
      <div className="group-grid">
        <div>
          <dl className="group-facts">
            <div>
              <dt>Wallets</dt>
              <dd>{fmtCount(data.n_wallets)}</dd>
            </div>
            <div>
              <dt>Markets{linked && <span className="sub">most for any pair</span>}</dt>
              <dd>{fmtCount(data.n_markets)}</dd>
            </div>
            {!linked && (
              <div>
                <dt>Wash-like USD</dt>
                <dd>{fmtUsd(data.volume ?? 0)}</dd>
              </div>
            )}
            {!linked && (
              <div>
                <dt>
                  <Term k="cancellation" />
                  <span className="sub">1 = nobody ends with tokens</span>
                </dt>
                <dd>{(data.cancellation ?? 0).toFixed(2)}</dd>
              </div>
            )}
            <div>
              <dt>{linked ? "Median lift" : "Score"}</dt>
              <dd>{linked ? `${(data.score ?? 0).toFixed(0)}x` : (data.score ?? 0).toFixed(2)}</dd>
            </div>
          </dl>
          <h2>Why it is flagged</h2>
          <ul className="why">
            {data.reasons.map((r) => <li key={r}>{r.charAt(0).toUpperCase() + r.slice(1)}</li>)}
          </ul>
        </div>
        <figure className="card group-graph">
          <figcaption>
            <h2>Who traded with whom</h2>
            <p className="muted">
              {data.edges_total > data.edges.length ? `Strongest ${fmtCount(data.edges.length)} of ${fmtCount(data.edges_total)} links. ` : ""}
              Amber wallets have at least 10% wash-like volume overall.
            </p>
          </figcaption>
          <NetworkGraph nodes={graph.nodes} edges={graph.edges} linked={linked} />
        </figure>
      </div>

      <SectionHead title="Wallets in the group" note={linked ? undefined : "Net tokens is what a wallet ends up holding from these trades. Near zero means the trades cancel out."} />
      <TableWrap label="Wallets in the group">
      <table className="d-table">
        <thead>
          <tr>
            <th>Wallet</th>
            <th className="num">{linked ? "Markets (best pair)" : "Volume"}</th>
            {!linked && <th className="num">Net tokens</th>}
            {!linked && <th className="num">Gross tokens</th>}
            {!linked && <th className="num">Net / gross</th>}
            {!linked && <th className="num">Markets</th>}
            <th className="num">Wallet wash-like share</th>
          </tr>
        </thead>
        <tbody>
          {data.members.map((m) => (
            <tr key={m.wallet}>
              <td className="mono full"><Address value={m.wallet} /></td>
              <td className="num lead" data-label={linked ? "Markets (best pair)" : "Volume"}>{linked ? fmtCount(m.n_markets) : fmtUsd(m.volume)}</td>
              {!linked && <td className="num" data-label="Net tokens">{fmtCount(Math.round(m.net_tokens))}</td>}
              {!linked && <td className="num" data-label="Gross tokens">{fmtCount(Math.round(m.gross_tokens))}</td>}
              {!linked && <td className="num" data-label="Net / gross">{m.net_share === null ? "n/a" : m.net_share.toFixed(2)}</td>}
              {!linked && <td className="num" data-label="Markets">{fmtCount(m.n_markets)}</td>}
              <td className="num" data-label="Wash-like share">{m.wash_share === null ? "n/a" : fmtShare(m.wash_share)}</td>
            </tr>
          ))}
        </tbody>
      </table>
      </TableWrap>

      {!linked && (
        <>
          <SectionHead title="Markets" note="Where the flagged volume sits." />
          {data.markets.length === 0 && <p className="state">No markets are recorded for this group.</p>}
          {data.markets.length > 0 && (
            <TableWrap label="Markets"><table className="d-table">
              <thead>
                <tr><th>Market</th><th>Pattern</th><th className="num">Volume</th></tr>
              </thead>
              <tbody>
                {data.markets.map((m) => (
                  <tr key={m.market_id}>
                    <td className="wide full"><Link to={`/markets/${m.market_id}`}>{m.question ?? m.market_id}</Link></td>
                    <td>{m.kind.replace("round_trip", "round trip")}</td>
                    <td className="num lead" data-label="Volume">{fmtUsd(m.usd)}</td>
                  </tr>
                ))}
              </tbody>
            </table></TableWrap>
          )}
        </>
      )}
    </>
  );
}
