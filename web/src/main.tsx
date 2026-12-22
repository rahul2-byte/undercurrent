import "@fontsource-variable/geist/wght.css";
import "@fontsource-variable/geist-mono/wght.css";
import { StrictMode } from "react";
import { createRoot } from "react-dom/client";
import { BrowserRouter } from "react-router";
// The shared styles come first, so that a page's own CSS can override them.
import "./styles.css";
import "./pages.css";
import "./data.css";
import App from "./App";
import { DEMO } from "./demo";

if (DEMO) document.documentElement.dataset.demo = "";

createRoot(document.getElementById("root")!).render(
  <StrictMode>
    <BrowserRouter>
      <App />
    </BrowserRouter>
  </StrictMode>,
);
