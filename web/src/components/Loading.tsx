// What a page shows while its data is on the way: ruled lines where the rows will be, so the
// layout does not jump. It fades in after a moment, so a fast answer never flashes it.
export default function Loading({ what, rows = 8 }: { what: string; rows?: number }) {
  return (
    <div className="loading" role="status">
      <span className="sr-only">Loading {what}…</span>
      {Array.from({ length: rows }, (_, i) => (
        <div key={i} className="loading-row" aria-hidden="true">
          <i style={{ width: `${34 - ((i * 7) % 16)}%` }} />
          <i style={{ width: "12%" }} />
          <i style={{ width: "8%" }} />
        </div>
      ))}
    </div>
  );
}
