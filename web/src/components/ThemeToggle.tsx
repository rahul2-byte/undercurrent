import { setTheme, useTheme } from "../theme";

// One button, two states. It names the theme it switches to.
export default function ThemeToggle() {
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
