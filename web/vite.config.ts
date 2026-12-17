import react from "@vitejs/plugin-react";
import { defineConfig } from "vite";

// The API runs on :8000 (`uv run undercurrent serve`). Proxying /api keeps the browser on a
// single origin in development, so the app code can call plain "/api/..." paths.
export default defineConfig({
  plugins: [react()],
  server: { port: 5173, proxy: { "/api": "http://localhost:8000" } },
});
