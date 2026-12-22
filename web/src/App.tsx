// The shell of the site: header, routes and footer, with the brand mark, theme button and 404 page.
import { useEffect, useRef, useState } from "react";
import { Link, Navigate, NavLink, Route, Routes, useLocation, useNavigate } from "react-router";
import { Calm, Shoreline } from "./components/Boat";
import { useTitle } from "./components/Page";
import { DEMO } from "./demo";
import BoardPage from "./pages/Board";
import EvaluationPage from "./pages/Evaluation";
import GuidePage from "./pages/Guide";
import MarketPage from "./pages/Market";
import MarketsPage from "./pages/Markets";
import MovePage from "./pages/Move";
import MovesPage from "./pages/Moves";
import OverviewPage from "./pages/Overview";
import UnusualPage from "./pages/Unusual";
import WalletPage from "./pages/Wallet";
import WalletsPage from "./pages/Wallets";
import WashPage from "./pages/Wash";
import WashClusterPage from "./pages/WashCluster";
import { setTheme, useTheme } from "./theme";

// The mark is one of the site's market pictures in small: sky, water, ground. The favicon in
// index.html is the same drawing.
function Brand() {
  return (
    <svg className="brand-mark" width="28" height="28" viewBox="0 0 28 28" aria-hidden="true">
      <path fill="#b9d1fa" d="M0 0h28v28H0z" />
      <path fill="#5a8df0" d="M0 13L9 10l8 5 11-7v20H0z" />
      <path fill="#1a56db" d="M0 22l10-3 9 3 9-4v10H0z" />
    </svg>
  );
}

// One button, two states. It names the theme it switches to.
function ThemeToggle() {
  const theme = useTheme();
  const next = theme === "dark" ? "light" : "dark";
  return (
    <button type="button" className="theme-toggle" onClick={() => setTheme(next)} aria-label={`Switch to ${next} theme`} title={`Switch to ${next} theme`}>
      <svg width="18" height="18" viewBox="0 0 18 18" aria-hidden="true">
        <circle cx="9" cy="9" r="7" fill="none" stroke="currentColor" strokeWidth="1.5" />
        <path d={theme === "dark" ? "M9 2a7 7 0 0 0 0 14z" : "M9 2a7 7 0 0 1 0 14z"} fill="currentColor" />
      </svg>
    </button>
  );
}

function NotFoundPage() {
  useTitle("No page here");
  return (
    <Calm title="Nothing but water out here">
      The address may be mistyped, or the market, wallet or move is not in this archive. Try the <Link to="/markets">list of markets</Link> or go back to the{" "}
      <Link to="/">front page</Link>.
    </Calm>
  );
}

// The site has two halves: what the system does right now (one page, the live board), and the research
// that says how far to trust it. The top row switches between them; the row below holds the research pages.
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
  const { pathname, search, hash } = useLocation();
  const tabs = useRef<HTMLElement>(null);
  const live = pathname === "/";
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
      <header className={`topbar${live ? " solo" : ""}`}>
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
        {!live && (
          <nav className="tabs-row" aria-label="Research" ref={tabs}>
            {RESEARCH.map(([to, text]) => (
              <NavLink key={to} to={to}>
                {text}
              </NavLink>
            ))}
          </nav>
        )}
      </header>
      {DEMO && (
        <p className="demo-note">
          <span>A saved copy of the site. The live board shows five past days played again, 8 to 12 December 2026. Wallet addresses are made up.</span>
        </p>
      )}
      <main id="main" tabIndex={-1}>
        <Routes>
          <Route path="/" element={<BoardPage />} />
          <Route path="/research" element={<OverviewPage />} />
          <Route path="/guide" element={<GuidePage />} />
          <Route path="/live" element={<Navigate to={{ pathname: "/", search }} replace />} />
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
