import { useEffect, useRef, useState } from "react";
import { Link, NavLink, Route, Routes, useLocation, useNavigate } from "react-router";
import { Shoreline } from "./components/Boat";
import Brand from "./components/Brand";
import ThemeToggle from "./components/ThemeToggle";
import BoardPage from "./pages/Board";
import EvaluationPage from "./pages/Evaluation";
import GuidePage from "./pages/Guide";
import LivePage from "./pages/Live";
import MarketPage from "./pages/Market";
import MarketsPage from "./pages/Markets";
import MovePage from "./pages/Move";
import MovesPage from "./pages/Moves";
import NotFoundPage from "./pages/NotFound";
import OverviewPage from "./pages/Overview";
import UnusualPage from "./pages/Unusual";
import WalletPage from "./pages/Wallet";
import WalletsPage from "./pages/Wallets";
import WashPage from "./pages/Wash";
import WashClusterPage from "./pages/WashCluster";

// The site has two halves: what the system does right now, and the research that says how far to trust
// it. The top row switches between them; the row below holds the pages of the half you are in.
const LIVE: [string, string][] = [
  ["/", "Predictions"],
  ["/live", "All alerts"],
];
const RESEARCH: [string, string][] = [
  ["/research", "Overview"],
  ["/evaluation", "Results"],
  ["/markets", "Markets"],
  ["/moves", "Price moves"],
  ["/unusual", "Orders"],
  ["/wallets", "Traders"],
  ["/wash", "Wash-like volume"],
  ["/guide", "Guide"],
];

const links = (items: [string, string][]) =>
  items.map(([to, text]) => (
    <NavLink key={to} to={to} end={to === "/"}>
      {text}
    </NavLink>
  ));

function Search() {
  const [q, setQ] = useState("");
  const navigate = useNavigate();
  return (
    <form
      className="site-search"
      role="search"
      onSubmit={(e) => {
        e.preventDefault();
        navigate(`/markets${q.trim() ? `?q=${encodeURIComponent(q.trim())}` : ""}`);
        setQ("");
      }}
    >
      <svg width="18" height="18" viewBox="0 0 18 18" fill="none" stroke="currentColor" strokeWidth="1.5" strokeLinecap="round" aria-hidden="true">
        <circle cx="8" cy="8" r="5" />
        <path d="M12 12l3.5 3.5" />
      </svg>
      <input value={q} onChange={(e) => setQ(e.target.value)} placeholder="Search markets" aria-label="Search markets" enterKeyHint="search" />
    </form>
  );
}

export default function App() {
  const { pathname, hash } = useLocation();
  const tabs = useRef<HTMLElement>(null);
  const live = LIVE.some(([to]) => to === pathname);
  useEffect(() => {
    if (!hash) window.scrollTo({ top: 0, behavior: "instant" });
    // On a phone the row of tabs scrolls sideways: keep the current one in view.
    const row = tabs.current;
    const on = row?.querySelector<HTMLElement>(".active");
    if (row && on) row.scrollLeft = on.offsetLeft - (row.clientWidth - on.offsetWidth) / 2;
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [pathname]);

  return (
    <>
      <a className="skip" href="#main">
        Skip to content
      </a>
      <header className="topbar">
        <div className="topbar-main">
          <Link className="brand" to="/">
            <Brand />
            Undercurrent
          </Link>
          <nav className="halves" aria-label="Main">
            <Link to="/" className={live ? "on" : ""} aria-current={live ? "true" : undefined}>
              Live
            </Link>
            <Link to="/research" className={live ? "" : "on"} aria-current={live ? undefined : "true"}>
              Research
            </Link>
          </nav>
          <Search />
          <ThemeToggle />
        </div>
        <nav className="tabs-row" aria-label={live ? "Live" : "Research"} ref={tabs}>
          {links(live ? LIVE : RESEARCH)}
        </nav>
      </header>
      <main id="main" tabIndex={-1}>
        <Routes>
          <Route path="/" element={<BoardPage />} />
          <Route path="/research" element={<OverviewPage />} />
          <Route path="/guide" element={<GuidePage />} />
          <Route path="/live" element={<LivePage />} />
          <Route path="/markets" element={<MarketsPage />} />
          <Route path="/markets/:id" element={<MarketPage />} />
          <Route path="/moves" element={<MovesPage />} />
          <Route path="/moves/:id" element={<MovePage />} />
          <Route path="/unusual" element={<UnusualPage />} />
          <Route path="/wash" element={<WashPage />} />
          <Route path="/wash/clusters/:id" element={<WashClusterPage />} />
          <Route path="/wallets" element={<WalletsPage />} />
          <Route path="/wallets/:address" element={<WalletPage />} />
          <Route path="/evaluation" element={<EvaluationPage />} />
          <Route path="*" element={<NotFoundPage />} />
        </Routes>
      </main>
      <footer className="footer">
        <Shoreline />
        <div className="footer-deep">
          <div className="footer-inner">
            <p>
              Scores describe statistical patterns in public trade data. "Unusual", "wash-like" and "linked" say nothing about anyone's intent; market makers,
              funds and hedgers can look the same.
            </p>
            <p>
              Data: <a href="https://huggingface.co/datasets/SII-WANGZJ/Polymarket_data">SII-WANGZJ/Polymarket_data</a>, a public archive of on-chain trades. All times are UTC. A
              research project, not affiliated with Polymarket.
            </p>
          </div>
        </div>
      </footer>
    </>
  );
}
