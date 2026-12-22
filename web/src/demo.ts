// The public demo (`vite build --mode demo`): the same site on saved answers instead of the API.
// scripts/build_demo.py writes one file per request, named as below; both must name files alike.
// Controls that need the database (search, filters, further pages) are hidden in styles.css.
export const DEMO = import.meta.env.MODE === "demo";
export const NOT_FOUND = DEMO ? "it is not part of this saved copy of the site" : "Not found";

function fileOf(path: string): string {
  const url = new URL(path, "http://site");
  const query = [...url.searchParams].map(([k, v]) => `${k}=${v}`).sort().join("&");
  const name = decodeURIComponent(url.pathname.replace("/api/", "")) + (query && `?${query}`);
  return `/data/${name.replace(/[^A-Za-z0-9.-]/g, "_")}.json`;
}

/** Ask the API, or in the demo open the saved answer. */
export async function request(path: string, init?: RequestInit): Promise<Response> {
  if (!DEMO) return fetch(path, init);
  const r = await fetch(fileOf(path), init);
  // a static host may answer a missing file with the site's own page
  return r.headers.get("content-type")?.includes("json") ? r : new Response(null, { status: 404 });
}
