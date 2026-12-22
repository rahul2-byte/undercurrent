// The Research overview (/research): one real market, the findings and the biggest markets.
import { useEffect, useState } from "react";
import { Link } from "react-router";
import type { Bar, BarsResponse, MarketMoves, MarketSummary, MarketWash, Overview } from "../api";
import { FloatScene } from "../components/Boat";
import { type Finding, findings, Verdict, useEvalData } from "../components/eval/findings";
import Loading from "../components/Loading";
import MarketPicture from "../components/MarketPicture";
import MarketStory from "../components/MarketStory";
import { useTitle } from "../components/Page";
import { fmtCount, fmtStatus, fmtUsd, fmtDate } from "../format";
import { request } from "../demo";
import { useApi } from "../useApi";

// A market as a card: its picture, its question, how much was traded, how it ended and what the
// detectors flagged. The facts come from three small requests per market.
interface MarketFacts {
  bars?: Bar[];
  moves?: number;
  wash?: number;
}

function useMarketFacts(items: MarketSummary[]): Record<string, MarketFacts> {
  const [facts, setFacts] = useState<Record<string, MarketFacts>>({});
  const ids = items.map((m) => m.id).join(",");
  useEffect(() => {
    setFacts({});
    if (!ids) return;
    const ctrl = new AbortController();
    // A failed request leaves its fact unknown; the card then simply does not mention it.
    const get = async <T,>(path: string): Promise<T | null> => {
      const r = await request(path, { signal: ctrl.signal }).catch(() => null);
      return r?.ok ? ((await r.json().catch(() => null)) as T | null) : null;
    };
    ids.split(",").forEach(async (id) => {
      const [b, m, w] = await Promise.all([get<BarsResponse>(`/api/markets/${id}/bars?interval=1h`), get<MarketMoves>(`/api/markets/${id}/moves`), get<MarketWash>(`/api/markets/${id}/wash`)]);
      if (ctrl.signal.aborted) return;
      setFacts((f) => ({ ...f, [id]: { bars: b?.bars, moves: m?.moves.length, wash: w?.available ? (w.wash_share ?? 0) : undefined } }));
    });
    return () => ctrl.abort();
  }, [ids]);
  return facts;
}

const mostlyWash = (f: MarketFacts | undefined) => (f?.wash ?? 0) > 0.5;

function flagged(f: MarketFacts | undefined): { dot: string; text: string } {
  if (!f || (f.moves === undefined && f.wash === undefined)) return { dot: "", text: " " };
  if (mostlyWash(f)) return { dot: "wash", text: `${(f.wash! * 100).toFixed(0)}% wash-like volume` };
  if (f.moves) return { dot: "move", text: `${fmtCount(f.moves)} price ${f.moves === 1 ? "move" : "moves"}` };
  return { dot: "", text: "Nothing flagged" };
}

function MarketCard({ market: m, facts }: { market: MarketSummary; facts: MarketFacts | undefined }) {
  const flag = flagged(facts);
  return (
    <Link className="card market-card" to={`/markets/${m.id}`}>
      <span className="banner">
        <MarketPicture bars={facts?.bars} wash={mostlyWash(facts)} />
      </span>
      <span className="market-card-body">
        <span className="market-card-q">{m.question}</span>
        <span className="market-card-row">
          <strong>{fmtUsd(m.usd_volume)}</strong>
          <span>
            {m.winner ? (
              <>
                Resolved <b className={m.winner === "Yes" ? "yes" : m.winner === "No" ? "no" : ""}>{m.winner}</b>
              </>
            ) : (
              fmtStatus(m)
            )}
          </span>
        </span>
        <span className="market-card-flag">
          <i className={`dot ${flag.dot}`} />
          {flag.text}
        </span>
      </span>
    </Link>
  );
}

// The project in one page: what it is beside one real market, the six questions with their
// answers, the biggest markets, and how the answers were checked.
const CARDS = 8;
const WORDS = ["None", "One", "Two", "Three", "Four", "Five", "All six"];
type Filter = "all" | "moves" | "wash";
const FILTERS: [Filter, string][] = [
  ["all", "All"],
  ["moves", "Price moves"],
  ["wash", "Wash-like volume"],
];
const passes = (f: Filter, x: MarketFacts | undefined) => f === "all" || (f === "wash" ? mostlyWash(x) : (x?.moves ?? 0) > 0);

function FindingCard({ f }: { f: Finding }) {
  return (
    <Link className="card finding-card" to={`/evaluation#${f.id}`}>
      <span className="banner">
        <FloatScene level={f.floats} />
      </span>
      <span className="finding-card-body">
        <span className="finding-card-head">
          <span className="finding-card-q">{f.question}</span>
          <Verdict f={f} />
        </span>
        <span className="finding-card-measure">{f.card.measure}</span>
        {f.card.rows.map((r) => (
          <span key={r.label} className={`outcome ${r.tone}`}>
            <i style={{ width: `${Math.min(1, r.share ?? 0) * 100}%` }} />
            <span>{r.label}</span>
            <b>{r.value}</b>
          </span>
        ))}
        <span className="finding-card-line">{f.card.line}</span>
      </span>
    </Link>
  );
}

export default function OverviewPage() {
  useTitle("Research");
  const { data, error, loading } = useApi<Overview>("/api/overview");
  const list = findings(useEvalData());
  const top = data?.top_markets ?? [];
  const facts = useMarketFacts(top);
  const [filter, setFilter] = useState<Filter>("all");
  if (loading) return <Loading what="the overview" />;
  if (error || !data) return <p className="state error">Could not load the overview: {error}. Is the API running?</p>;
  const sunk = list.filter((f) => f.floats !== null && f.floats <= 1).length;
  const cards = top.filter((m) => passes(filter, facts[m.id])).slice(0, CARDS);

  return (
    <>
      <div className="hero">
        <div>
          <h1>Finding the unusual trades in {(data.n_trades / 1e6).toFixed(0)} million</h1>
          <p>
            Undercurrent searches Polymarket data for sudden price moves, odd orders, skilled traders and wash-like volume. Then it tests how far each finding can
            be trusted.
          </p>
          <div className="actions">
            <a className="button primary" href="#answers">
              See the answers
            </a>
            <Link className="button" to="/guide">
              New here? Read the guide
            </Link>
          </div>
        </div>
        {top[0] && <MarketStory market={top[0]} />}
      </div>

      <section className="band" id="answers">
        <div className="band-head">
          <div>
            <h2>Six ideas, and which ones floated</h2>
            <p>Each method faced a simple alternative on the same data. The boat shows how well the idea held up.{" "}
              {sunk > 0 && `${WORDS[sunk] ?? sunk} of them went under, and ${sunk === 1 ? "it is" : "they are"} here too.`}</p>
          </div>
          <Link className="go" to="/evaluation">
            All results
          </Link>
        </div>
        <div className="finding-cards">
          {[...list].sort((a, b) => (b.floats ?? -1) - (a.floats ?? -1)).map((f) => (
            <FindingCard key={f.id} f={f} />
          ))}
        </div>
      </section>

      <section className="band plain">
        <div className="band-head">
          <div>
            <h2>Largest markets</h2>
            <p>Each picture is the market's own history: the water is the price of Yes, the ground is the money traded. Amber marks mostly wash-like volume.</p>
          </div>
          <div className="toggle" role="group" aria-label="Show markets with">
            {FILTERS.map(([k, label]) => (
              <button key={k} type="button" className={k === filter ? "on" : ""} aria-pressed={k === filter} onClick={() => setFilter(k)}>
                {label}
              </button>
            ))}
          </div>
        </div>
        <div className="market-cards">
          {cards.map((m) => (
            <MarketCard key={m.id} market={m} facts={facts[m.id]} />
          ))}
        </div>
        <p className="more">
          <Link className="go" to="/markets">
            Browse all {fmtCount(data.n_markets)} markets
          </Link>
        </p>
      </section>

      <section className="band last checked">
        <div>
          <h2>How the answers were checked</h2>
          <p>Nobody has a list of the truly unusual trades, so the checks had to be built.</p>
        </div>
        <dl>
          <div>
            <dt>The data</dt>
            <dd>
              {fmtCount(data.n_trades)} trades worth {fmtUsd(data.usd_volume)} by {fmtCount(data.n_wallets)} wallets, in two windows:{" "}
              {data.windows.map((w) => `${fmtDate(w.first_ts)} to ${fmtDate(w.last_ts)}`).join(" and ")}.
            </dd>
          </div>
          <div>
            <dt>Untouched weeks</dt>
            <dd>The rebuilt models were fixed first, then tested once on six weeks of trades nobody had looked at.</dd>
          </div>
          <div>
            <dt>A simple alternative</dt>
            <dd>Every method is compared with something anyone could do in one line, such as "flag any 10-point jump".</dd>
          </div>
          <div>
            <dt>Planted events</dt>
            <dd>Fake jumps and trading rings of known size were added to real data, to count how many each detector finds.</dd>
          </div>
          <div>
            <dt>Known limits</dt>
            <dd>How often the wash rule is right on real data has not been measured, and the news rules explain few moves. The 2024 clock of the source was wrong and had to be repaired.</dd>
          </div>
        </dl>
      </section>
    </>
  );
}
