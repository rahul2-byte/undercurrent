// A label with a number under it. Used for headline figures.
export default function Stat({ label, value, note }: { label: string; value: string; note?: string }) {
  return (
    <div className="stat">
      <div className="stat-label">{label}</div>
      <div className="stat-value mono">{value}</div>
      {note && <div className="stat-note">{note}</div>}
    </div>
  );
}
