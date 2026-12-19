import { useEffect, useState } from "react";
import { Link, NavLink, Route, Routes, useLocation } from "react-router";
import ThemeToggle from "./components/ThemeToggle";
import EvaluationPage from "./pages/Evaluation";
import GuidePage from "./pages/Guide";
import LivePage from "./pages/Live";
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

// Two groups: pages that tell you what was found, and pages that let you look at the data.
const RESEARCH: [string, string][] = [
  ["/", "Overview"],
  ["/evaluation", "Results"],
  ["/guide", "Guide"],
];
const DATA: [string, string][] = [
  ["/moves", "Price moves"],
  ["/unusual", "Unusual orders"],
  ["/wallets", "Traders"],
  ["/wash", "Wash-like volume"],
  ["/markets", "Markets"],
  ["/live", "Live"],
];

function Group({ label, items }: { label: string; items: [string, string][] }) {
  return (
    <div className="nav-group" role="group" aria-label={label}>
      <span className="nav-label" aria-hidden="true">
        {label}
      </span>
      {items.map(([to, text]) => (
        <NavLink key={to} to={to} end={to === "/"}>
          {text}
        </NavLink>
      ))}
    </div>
  );
}

export default function App() {
  const [open, setOpen] = useState(false);
  const { pathname, hash } = useLocation();
  useEffect(() => {
    setOpen(false);
    if (!hash) window.scrollTo({ top: 0, behavior: "instant" });
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [pathname]);

  return (
    <>
      <a className="skip" href="#main">
        Skip to content
      </a>
      <header className="topbar">
        <div className="topbar-inner">
          <Link className="brand" to="/">
            Undercurrent
          </Link>
          <nav id="site-nav" className={`site-nav${open ? " open" : ""}`} aria-label="Pages">
            <Group label="The research" items={RESEARCH} />
            <Group label="Explore the data" items={DATA} />
          </nav>
          <button type="button" className="menu-button" aria-expanded={open} aria-controls="site-nav" onClick={() => setOpen(!open)}>
            {open ? "Close" : "Menu"}
          </button>
          <ThemeToggle />
        </div>
      </header>
      <main id="main" tabIndex={-1}>
        <Routes>
          <Route path="/" element={<OverviewPage />} />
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
          <Route path="*" element={<p className="state">Page not found.</p>} />
        </Routes>
      </main>
      <footer className="footer">
        <div className="footer-inner">
          <p>
            Scores describe statistical patterns in public trade data. "Unusual", "wash-like" and "linked" say nothing about anyone's intent; market makers,
            funds and hedgers can look the same. All times are UTC.
          </p>
        </div>
      </footer>
    </>
  );
}
