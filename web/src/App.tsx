import { NavLink, Route, Routes } from "react-router";
import MarketPage from "./pages/Market";
import MarketsPage from "./pages/Markets";
import MovePage from "./pages/Move";
import EvaluationPage from "./pages/Evaluation";
import LivePage from "./pages/Live";
import MovesPage from "./pages/Moves";
import OverviewPage from "./pages/Overview";
import UnusualPage from "./pages/Unusual";
import WashPage from "./pages/Wash";
import WashClusterPage from "./pages/WashCluster";
import WalletPage from "./pages/Wallet";
import WalletsPage from "./pages/Wallets";

// Shell: a top bar with the pages, and the routed page below it.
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
            <NavLink to="/live">Live</NavLink>
            <NavLink to="/markets">Markets</NavLink>
            <NavLink to="/moves">Moves</NavLink>
            <NavLink to="/unusual">Unusual trades</NavLink>
            <NavLink to="/wash">Wash</NavLink>
            <NavLink to="/wallets">Traders</NavLink>
            <NavLink to="/evaluation">Evaluation</NavLink>
          </nav>
        </div>
      </header>
      <main>
        <Routes>
          <Route path="/" element={<OverviewPage />} />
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
    </>
  );
}
