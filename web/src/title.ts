import { useEffect } from "react";

// The browser tab names the page, so several open markets can be told apart.
export function useTitle(title: string | null | undefined) {
  useEffect(() => {
    document.title = title ? `${title} · Undercurrent` : "Undercurrent";
  }, [title]);
}
