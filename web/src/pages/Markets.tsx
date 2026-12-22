// The list of markets (/markets), with search, filters and its table.
import { useEffect, useState } from "react";
import { Link, useSearchParams } from "react-router";
import type { MarketSummary, MarketPage } from "../api";
import { Calm } from "../components/Boat";
import Loading from "../components/Loading";
import { Meter } from "../components/Marks";
import { TableWrap, PageHead, Pager } from "../components/Page";
import Term from "../components/Term";
import { fmtCents, fmtCount, fmtStatus, fmtUsd } from "../format";
import { useApi } from "../useApi";

// The list of markets. The bar is the last YES price on a 0-100¢ scale, so likely and unlikely
// questions can be told apart down the column. There is no picture per row: each one would need its
// own request. On a phone each row becomes a short stack (data.css).
function MarketTable({ items }: { items: MarketSummary[] }) {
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

const PAGE = 50;

// The list of every market, with search and filters in one row. Filters live in the URL
// (?q=&window=&sort=&page=), so a filtered list can be bookmarked and the back button works.
export default function MarketsPage() {
  const [params, setParams] = useSearchParams();
  const q = params.get("q") ?? "";
  const window = params.get("window") ?? "";
  const sort = params.get("sort") ?? "volume";
  const page = Math.max(0, Number(params.get("page") ?? 0) || 0);

  // The text box updates immediately; the URL (and so the request) follows 300 ms later.
  const [draft, setDraft] = useState(q);
  useEffect(() => {
    if (draft === q) return;
    const id = setTimeout(() => update({ q: draft, page: "" }), 300);
    return () => clearTimeout(id);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [draft]);
  // The search box in the header changes the URL from outside; the box here then follows it.
  useEffect(() => setDraft(q), [q]);

  function update(changes: Record<string, string>) {
    const next = new URLSearchParams(params);
    for (const [k, v] of Object.entries(changes)) {
      if (v) next.set(k, v);
      else next.delete(k);
    }
    setParams(next, { replace: true });
  }

  const query = new URLSearchParams({ sort, limit: String(PAGE), offset: String(page * PAGE) });
  if (q) query.set("q", q);
  if (window) query.set("window", window);
  const { data, error, loading } = useApi<MarketPage>(`/api/markets?${query}`, { keepPrevious: true });
  const pager = data && { page, total: data.total, offset: data.offset, count: data.items.length, onPage: (p: number) => update({ page: String(p) }) };

  return (
    <>
      <PageHead title="Markets">
        Every yes/no question in the data, biggest first. Open one to see its price history with the unusual events marked on it. Very short crypto
        markets are left out of this list (<Term k="focus">why?</Term>).
      </PageHead>
      <div className="controls list-bar">
        <input type="search" placeholder="Search question or event" value={draft} onChange={(e) => setDraft(e.target.value)} aria-label="Search markets" />
        <select value={window} onChange={(e) => update({ window: e.target.value, page: "" })} aria-label="Window">
          <option value="">All windows</option>
          <option value="election_2024">Election 2024</option>
          <option value="recent_2026">Recent 2026</option>
        </select>
        <select value={sort} onChange={(e) => update({ sort: e.target.value, page: "" })} aria-label="Sort">
          <option value="volume">Sort: volume</option>
          <option value="trades">Sort: trades</option>
          <option value="recent">Sort: most recent trade</option>
        </select>
        {pager && <Pager {...pager} />}
      </div>
      {error && <p className="state error">Could not load markets: {error}</p>}
      {!error && !data && loading && <Loading what="markets" />}
      {data && data.items.length === 0 && <Calm title="No markets match">Try a shorter search, or choose All windows.</Calm>}
      {data && data.items.length > 0 && (
        <div className={loading ? "stale" : undefined}>
          <MarketTable items={data.items} />
          {pager && <Pager {...pager} foot />}
        </div>
      )}
    </>
  );
}
