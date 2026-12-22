import { useSyncExternalStore } from "react";

// Light / dark theme. The truth is the data-theme attribute on <html> (set before first paint in
// index.html); every colour is a CSS variable that depends on it. Canvas charts cannot read CSS
// variables, so they take `chartColors()` and are rebuilt when `useTheme()` changes.
export type Theme = "light" | "dark";

const listeners = new Set<() => void>();
const current = (): Theme => (document.documentElement.dataset.theme === "dark" ? "dark" : "light");

function subscribe(fn: () => void) {
  listeners.add(fn);
  return () => void listeners.delete(fn);
}

export const useTheme = (): Theme => useSyncExternalStore(subscribe, current);

export function setTheme(t: Theme) {
  document.documentElement.dataset.theme = t;
  try {
    localStorage.setItem("theme", t);
  } catch {
    // private window: the choice lasts until the page is closed
  }
  listeners.forEach((fn) => fn());
}

export function chartColors() {
  const css = getComputedStyle(document.documentElement);
  const v = (name: string) => css.getPropertyValue(name).trim();
  return { bg: v("--bg"), ink: v("--text"), muted: v("--muted"), faint: v("--faint"), grid: v("--border"), axis: v("--border-strong"), blue: v("--blue"), w1: v("--w1"), w2: v("--w2"), w3: v("--w3") };
}
