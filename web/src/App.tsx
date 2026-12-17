import { NavLink, Route, Routes } from "react-router";
import MarketPage from "./pages/Market";
import MarketsPage from "./pages/Markets";
import OverviewPage from "./pages/Overview";

// Shell: a top bar with the two pages that exist today, and the routed page below it.
export default function App() {
  return (
    <>
      <header className="topbar">
        <div className="topbar-inner">
          <span className="brand">Undercurrent</span>
          <nav>
            <NavLink to="/" end>
              Overview
            </NavLink>
            <NavLink to="/markets">Markets</NavLink>
          </nav>
        </div>
      </header>
      <main>
        <Routes>
          <Route path="/" element={<OverviewPage />} />
          <Route path="/markets" element={<MarketsPage />} />
          <Route path="/markets/:id" element={<MarketPage />} />
          <Route path="*" element={<p className="state">Page not found.</p>} />
        </Routes>
      </main>
    </>
  );
}
