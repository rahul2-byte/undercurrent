import { useEffect, useState } from "react";
import { Link, useNavigate, useParams } from "react-router";
import type { BarsResponse, MarketDetail, MarketMoves, MarketUnusual, Trade, TradesResponse } from "../api";
import Address from "../components/Address";
import { Calm } from "../components/Boat";
import ForecastStrip from "../components/ForecastStrip";
import { Meter } from "../components/Inline";
import Loading from "../components/Loading";
import MarketPicture from "../components/MarketPicture";
import { Arrow, KIND_WORDS } from "../components/MoveBits";
import MoveTable from "../components/MoveTable";
import { PageHead, SectionHead, TableWrap } from "../components/Page";
import PriceChart from "../components/PriceChart";
import Stat from "../components/Stat";
import Term from "../components/Term";
import UnusualTable from "../components/UnusualTable";
import { fmtShare } from "../components/WashBits";
import type { MarketWash } from "../components/WashTypes";
import { fmtCents, fmtCount, fmtDate, fmtStatus, fmtUsd, fmtUsdExact, fmtUtc, WINDOW_LABELS } from "../format";
import "../market.css";
import { useApi } from "../useApi";

const TRADES_PAGE = 100;
const PANEL_MOVES = 3;

// One market, laid out like a prediction market: the price and its chart on the left, and on the
// right (where a trading site has its order box) what the detectors flagged and the plain facts.
// On a phone it is one column with those panels after the chart.
export default function MarketPage() {
  const { id } = useParams();
  const market = useApi<MarketDetail>(`/api/markets/${id}`);
  const [interval, setInterval] = useState<"5m" | "1h">("1h");
  // Hourly bars are always fetched because the market's picture is drawn from them.
  const hourly = useApi<BarsResponse>(`/api/markets/${id}/bars?interval=1h`);
  const fine = useApi<BarsResponse>(interval === "5m" ? `/api/markets/${id}/bars?interval=5m` : null);
  const bars = interval === "1h" ? hourly : fine;
  const moves = useApi<MarketMoves>(`/api/markets/${id}/moves`);
  const [unusualModel, setUnusualModel] = useState<"a" | "b">("a");
  const unusual = useApi<MarketUnusual>(`/api/markets/${id}/unusual-trades?model=${unusualModel}&min_usd=100&limit=25`);
  const wash = useApi<MarketWash>(`/api/markets/${id}/wash`);
  const navigate = useNavigate();

  if (market.loading) return <Loading what="the market" />;
  if (market.error || !market.data) return <p className="state error">Could not load this market: {market.error}.</p>;
  const m = market.data;
  const washShare = wash.data?.available ? (wash.data.wash_share ?? 0) : 0;
  const hasBars = m.is_focus && bars.data !== null && bars.data.bars.length > 0;

  return (
    <>
      <div className="market-layout">
        <div className="market-top">
          <div className="market-title">
            <span className="market-thumb">
              <MarketPicture bars={hourly.data?.bars} wash={washShare > 0.5} detail={24} w={72} h={72} />
            </span>
            <PageHead title={<span className="long">{m.question}</span>} tab={m.question} aside={<Outcome m={m} />} />
          </div>

          <div className="price-row">
            <div>
              <div className="price-label">
                Last <Term k="yes">price of Yes</Term>
              </div>
              <div className="price-now">{fmtCents(m.last_yes_price)}</div>
            </div>
            {m.is_focus && (
              <div className="toggle" role="group" aria-label="Bar size">
                {(["5m", "1h"] as const).map((i) => (
                  <button key={i} type="button" className={i === interval ? "on" : ""} aria-pressed={i === interval} onClick={() => setInterval(i)}>
                    {i === "5m" ? "5 minutes" : "1 hour"}
                  </button>
                ))}
              </div>
            )}
          </div>

          {!m.is_focus && <Calm title="No price chart for this market">Price bars are only built for focus markets. The list of markets has ones with a chart.</Calm>}
          {m.is_focus && bars.error && <p className="state error">Could not load the chart: {bars.error}</p>}
          {m.is_focus && !bars.error && (bars.loading || (hasBars && moves.loading)) && <Loading what="the chart" rows={6} />}
          {m.is_focus && bars.data && bars.data.bars.length === 0 && <Calm title="No price bars for this market">The tables below still list its orders and trades.</Calm>}
          {hasBars && !moves.loading && (
            <PriceChart
              bars={bars.data!.bars}
              moves={moves.data?.moves ?? []}
              unusual={unusual.data?.orders ?? []}
              barSeconds={interval === "1h" ? 3600 : 300}
              onMoveClick={(moveId) => navigate(`/moves/${moveId}`)}
            />
          )}
          {hasBars && (
            <p className="legend">
              <span>
                <i className="sw price" /> Price of Yes
              </span>
              <span>
                <i className="sw ground" /> Money traded
              </span>
              {(moves.data?.moves.length ?? 0) > 0 && (
                <span>
                  <Arrow direction="up" />
                  <span>
                    A <Term k="move">price move</Term> started. Darkest: lasting. Click an arrow to open it.
                  </span>
                </span>
              )}
              {(unusual.data?.orders.length ?? 0) > 0 && (
                <span>
                  <span className="swatch" style={{ margin: 0 }} /> One of the {unusual.data!.orders.length} highest-scored orders of $100 or more
                </span>
              )}
              <span className="muted">Times in UTC</span>
            </p>
          )}
          {m.is_focus && moves.data && <ForecastStrip key={m.id} marketId={m.id} moves={moves.data.moves} onMoveClick={(moveId) => navigate(`/moves/${moveId}`)} />}
        </div>

        <aside className="market-side" aria-label="Summary of this market">
          <section className="card panel">
            <h2>What was flagged</h2>
            <ul className="flagged">
              <FlaggedMoves focus={m.is_focus} moves={moves.data} error={moves.error} />
              <li>
                <div className="flagged-head">
                  <span>Unusual orders</span>
                  <b>{!unusual.data ? "" : unusual.data.orders.length > 0 ? <a href="#orders">See below</a> : "None scored"}</b>
                </div>
                <p>In testing, being unusual did not predict price moves.</p>
              </li>
              {wash.data?.available && <FlaggedWash wash={wash.data} />}
            </ul>
          </section>
          <section className="card panel">
            <h2>About this market</h2>
            <dl className="facts">
              <Fact label="Money traded" value={fmtUsd(m.usd_volume)} />
              <Fact label="Trades" value={fmtCount(m.n_trades)} />
              <Fact label="Wallets" value={fmtCount(m.n_unique_wallets)} />
              <Fact label="First trade" value={fmtDate(m.first_ts)} />
              <Fact label="Last trade" value={fmtDate(m.last_ts)} />
              {m.window && <Fact label="Window" value={WINDOW_LABELS[m.window] ?? m.window} />}
            </dl>
          </section>
        </aside>

        <div className="market-moves">
          {m.is_focus && (
            <>
              <SectionHead title="Price moves" />
              {moves.error && <p className="state error">Could not load moves: {moves.error}</p>}
              {moves.loading && <Loading what="moves" rows={3} />}
              {moves.data && moves.data.moves.length === 0 && (
                <Calm title="No price moves found">
                  The price never jumped further than is normal for this market. The <Link to="/moves">list of price moves</Link> shows markets where it did.
                </Calm>
              )}
              {moves.data && moves.data.moves.length > 0 && <MoveTable items={[...moves.data.moves].sort((a, b) => b.start_ts - a.start_ts)} />}
            </>
          )}
        </div>
      </div>

      <div id="orders">
        <SectionHead title="Orders that stand out" note="The 25 highest-scored orders of $100 or more in this market.">
          <div className="toggle" role="group" aria-label="Score">
            <button type="button" className={unusualModel === "a" ? "on" : ""} aria-pressed={unusualModel === "a"} onClick={() => setUnusualModel("a")}>
              Unusual
            </button>
            <button type="button" className={unusualModel === "b" ? "on" : ""} aria-pressed={unusualModel === "b"} onClick={() => setUnusualModel("b")}>
              Pre-move
            </button>
          </div>
        </SectionHead>
      </div>
      {unusual.error && <p className="state error">Could not load unusual trades: {unusual.error}</p>}
      {unusual.loading && <Loading what="unusual trades" rows={5} />}
      {unusual.data && unusual.data.orders.length === 0 && (
        <Calm title="No scored orders here">This market has no scored order of $100 or more. All its trades are listed below.</Calm>
      )}
      {unusual.data && unusual.data.orders.length > 0 && <UnusualTable items={unusual.data.orders} />}

      <WashSection wash={wash.data} />

      <details className="more-detail">
        <summary>All trades, newest first</summary>
        <RecentTrades marketId={m.id} />
      </details>
    </>
  );
}

// How it ended, in words. The winner's name is coloured only when it is a plain Yes or No.
function Outcome({ m }: { m: MarketDetail }) {
  return (
    <p className="outcome-line">
      {m.winner ? (
        <>
          Resolved <b className={m.winner === "Yes" ? "yes" : m.winner === "No" ? "no" : ""}>{m.winner}</b>
        </>
      ) : (
        fmtStatus(m)
      )}
    </p>
  );
}

function Fact({ label, value }: { label: string; value: string }) {
  return (
    <div>
      <dt>{label}</dt>
      <dd>{value}</dd>
    </div>
  );
}

// The largest moves by size, each a link; the full list is in the table under the chart.
function FlaggedMoves({ focus, moves, error }: { focus: boolean; moves: MarketMoves | null; error: string | null }) {
  const list = [...(moves?.moves ?? [])].sort((a, b) => Math.abs(b.delta_pp) - Math.abs(a.delta_pp));
  return (
    <li>
      <div className="flagged-head">
        <span>Price moves</span>
        <b>{focus && moves ? fmtCount(list.length) : ""}</b>
      </div>
      {!focus && <p>Price moves are only looked for in focus markets.</p>}
      {focus && error && <p>Could not load them.</p>}
      {focus && moves && list.length === 0 && <p>No jump was too large for how this market normally behaves.</p>}
      {focus &&
        list.slice(0, PANEL_MOVES).map((v) => (
          <p key={v.move_id}>
            <Link to={`/moves/${v.move_id}`}>
              {fmtDate(v.start_ts)}: {fmtCents(v.p_before)} to {fmtCents(v.p_end)}
            </Link>
            , {KIND_WORDS[v.kind].toLowerCase()}
          </p>
        ))}
      {focus && list.length > PANEL_MOVES && <p>{fmtCount(list.length - PANEL_MOVES)} more in the table of price moves.</p>}
    </li>
  );
}

function FlaggedWash({ wash }: { wash: MarketWash }) {
  const w = wash.wash_usd ?? 0;
  const share = wash.wash_share ?? 0;
  return (
    <li>
      <div className="flagged-head">
        <span>
          <Term k="wash">Wash-like</Term> volume
        </span>
        <b>{w === 0 ? "0%" : fmtShare(share)}</b>
      </div>
      {w === 0 ? (
        <p>No trades here fit a wash-like pattern.</p>
      ) : (
        <>
          <Meter share={share} wash width={140} />
          <p>
            {fmtUsd(w)} of {fmtUsd(wash.reported_usd ?? 0)} reported fits a wash-like pattern. <a href="#wash">Details</a>
          </p>
        </>
      )}
    </li>
  );
}

// Reported vs wash-adjusted volume, with the part each detector found (each fill counted once).
function WashSection({ wash }: { wash: MarketWash | null }) {
  if (!wash || !wash.available) return null;
  const w = wash.wash_usd ?? 0;
  if (w === 0) {
    return (
      <div id="wash">
        <SectionHead title="Wash-like volume" />
        <p className="state">
          None found: no trades here fit a <Link to="/wash">wash-like pattern</Link>.
        </p>
      </div>
    );
  }
  return (
    <div id="wash">
      <SectionHead title="Wash-like volume" note={<>Trades that change nobody's position. <Link to="/wash">How this is found</Link>.</>} />
      <div className="stats">
        <Stat label="Wash-like share" value={fmtShare(wash.wash_share ?? 0)} note={<Meter share={wash.wash_share ?? 0} wash width={140} />} />
        <Stat label="Reported" value={fmtUsd(wash.reported_usd ?? 0)} />
        <Stat label="Wash-like" value={fmtUsd(w)} />
        <Stat label="What is left" value={fmtUsd(wash.adjusted_usd ?? 0)} />
        <Stat label={<Term k="roundtrip">Round trips</Term>} value={fmtUsd(wash.round_trip_usd ?? 0)} note={`${fmtUsd(wash.round_trip_24h_usd ?? 0)} with a 24 h window`} />
        <Stat label={<Term k="ring">Rings</Term>} value={fmtUsd(wash.ring_usd ?? 0)} />
      </div>
      {wash.top_pairs.length > 0 && (
        <TableWrap label="Top wash-like pairs">
          <table>
            <thead>
              <tr>
                <th>Top pairs</th>
                <th className="num">Matched</th>
                <th className="num">Round trips</th>
                <th className="num">Median gap</th>
                <th className="num">
                  <Term k="cancellation" />
                </th>
                <th className="num">Share of own volume</th>
              </tr>
            </thead>
            <tbody>
              {wash.top_pairs.map((p) => (
                <tr key={p.wallet_a + p.wallet_b}>
                  <td className="mono nowrap">
                    <Address value={p.wallet_a} /> · <Address value={p.wallet_b} />
                  </td>
                  <td className="num">{fmtUsd(p.matched_usd)}</td>
                  <td className="num">{fmtCount(p.n_matches)}</td>
                  <td className="num">{p.median_lag_s.toFixed(0)} s</td>
                  <td className="num">{p.cancellation.toFixed(2)}</td>
                  <td className="num">{fmtShare(p.share)}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </TableWrap>
      )}
      {wash.cluster_ids.length > 0 && (
        <p className="muted note">
          Groups:{" "}
          {wash.cluster_ids.map((c) => (
            <span key={c}>
              <Link to={`/wash/clusters/${c}`} className="mono">
                {c}
              </Link>{" "}
            </span>
          ))}
        </p>
      )}
    </div>
  );
}

function RecentTrades({ marketId }: { marketId: string }) {
  const [trades, setTrades] = useState<Trade[]>([]);
  const [cursor, setCursor] = useState<string | null>(null); // cursor for the page being loaded
  const [next, setNext] = useState<string | null>(null); // cursor for the page after it
  const path = `/api/markets/${marketId}/trades?limit=${TRADES_PAGE}${cursor ? `&cursor=${encodeURIComponent(cursor)}` : ""}`;
  const { data, error, loading } = useApi<TradesResponse>(path);

  // New market: start again from the newest trades.
  useEffect(() => {
    setTrades([]);
    setCursor(null);
    setNext(null);
  }, [marketId]);

  // A page arrived: append it and remember where the next one starts.
  useEffect(() => {
    if (!data || data.market_id !== marketId) return;
    // Dedupe by (tx, log index): `data` still holds the previous page for a moment after the
    // cursor changes, and this keeps that from being appended twice.
    setTrades((prev) => {
      const seen = new Set(prev.map((t) => `${t.transaction_hash}-${t.log_index}`));
      return [...prev, ...data.trades.filter((t) => !seen.has(`${t.transaction_hash}-${t.log_index}`))];
    });
    setNext(data.next_cursor);
  }, [data, marketId]);

  return (
    <>
      {error && <p className="state error">Could not load trades: {error}</p>}
      {trades.length === 0 && loading && <Loading what="trades" rows={5} />}
      {trades.length === 0 && !loading && !error && <Calm title="No trades">The dataset has no trades for this market.</Calm>}
      {trades.length > 0 && (
        <TableWrap label="Trades">
          <table>
            <thead>
              <tr>
                <th>Time (UTC)</th>
                <th>Side</th>
                <th>Taker action</th>
                <th className="num">Price</th>
                <th className="num">YES price</th>
                <th className="num">USD</th>
                <th>Maker</th>
                <th>Taker</th>
                <th>Tx</th>
              </tr>
            </thead>
            <tbody>
              {trades.map((t) => (
                <tr key={`${t.transaction_hash}-${t.log_index}`}>
                  <td className="nowrap">{fmtUtc(t.timestamp, true)}</td>
                  <td>{t.side}</td>
                  <td>{t.taker_direction === "BUY" ? "Buys" : "Sells"}</td>
                  <td className="num">{fmtCents(t.price)}</td>
                  <td className="num">{fmtCents(t.yes_price)}</td>
                  <td className="num">{fmtUsdExact(t.usd_amount)}</td>
                  <td>
                    <Address value={t.maker} />
                  </td>
                  <td>
                    <Address value={t.taker} />
                  </td>
                  <td>
                    <Address value={t.transaction_hash} />
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </TableWrap>
      )}
      {next !== null && (
        <p className="more">
          <button type="button" disabled={loading} onClick={() => setCursor(next)}>
            {loading ? "Loading…" : "Load older trades"}
          </button>
        </p>
      )}
    </>
  );
}
