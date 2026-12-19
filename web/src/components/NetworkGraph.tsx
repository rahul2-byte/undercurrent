import {
  forceCenter,
  forceCollide,
  forceLink,
  forceManyBody,
  forceSimulation,
  forceX,
  forceY,
  type SimulationLinkDatum,
  type SimulationNodeDatum,
} from "d3-force";
import { useMemo, useState } from "react";
import { Link } from "react-router";
import { fmtCount, fmtUsd, shorten } from "../format";

export interface GraphNode {
  id: string;
  size: number; // node area follows this (volume, or number of markets for linked groups)
  lines: string[]; // numbers shown when the node is hovered
  hot?: boolean;
}

export interface GraphEdge {
  a: string;
  b: string;
  weight: number; // edge width follows this
  label: string;
}

interface SimNode extends SimulationNodeDatum {
  id: string;
}

const W = 900;
const H = 520;
export const MAX_NODES = 200;

// A force-directed picture of a cluster: nodes are wallets (area = volume), edges are the
// volume between two wallets (width = mutual volume). The layout is computed once per data set
// (300 ticks of d3-force run synchronously from a deterministic start), then drawn as static SVG,
// so it never jitters. Hover shows the numbers; clicking a node opens the wallet page.
export default function NetworkGraph({ nodes, edges }: { nodes: GraphNode[]; edges: GraphEdge[] }) {
  const [hover, setHover] = useState<string | null>(null);
  const shown = useMemo(() => [...nodes].sort((x, y) => y.size - x.size).slice(0, MAX_NODES), [nodes]);

  const layout = useMemo(() => {
    const ids = new Set(shown.map((n) => n.id));
    const sim: SimNode[] = shown.map((n, i) => {
      const ang = (2 * Math.PI * i) / Math.max(1, shown.length);
      return { id: n.id, x: W / 2 + 180 * Math.cos(ang), y: H / 2 + 180 * Math.sin(ang) };
    });
    const links: SimulationLinkDatum<SimNode>[] = edges
      .filter((e) => ids.has(e.a) && ids.has(e.b))
      .map((e) => ({ source: e.a, target: e.b }));
    const maxSize = Math.max(1, ...shown.map((n) => n.size));
    const radius = (s: number) => 5 + 17 * Math.sqrt(s / maxSize);
    const sizeById = new Map(shown.map((n) => [n.id, n.size]));
    const sim_ = forceSimulation(sim)
      .force("link", forceLink<SimNode, SimulationLinkDatum<SimNode>>(links).id((d) => d.id).distance(shown.length <= 12 ? 130 : 70).strength(0.4))
      .force("charge", forceManyBody().strength(shown.length > 60 ? -40 : shown.length <= 12 ? -420 : -140))
      .force("center", forceCenter(W / 2, H / 2))
      .force("x", forceX<SimNode>(W / 2).strength(0.06))
      .force("y", forceY<SimNode>(H / 2).strength(0.1))
      .force("collide", forceCollide<SimNode>().radius((d) => radius(sizeById.get(d.id) ?? 0) + 3))
      .stop();
    // Clamp inside every tick (not only at the end), so nodes pushed against the border keep
    // interacting with the others instead of piling up on the edge.
    for (let i = 0; i < 300; i++) {
      sim_.tick();
      for (const n of sim) {
        const r = radius(sizeById.get(n.id) ?? 0) + 2;
        n.x = Math.min(W - r, Math.max(r, n.x ?? W / 2));
        n.y = Math.min(H - r, Math.max(r, n.y ?? H / 2));
      }
    }
    const pos = new Map(sim.map((n) => [n.id, { x: n.x ?? W / 2, y: n.y ?? H / 2 }]));
    // Frame the nodes that exist: three wallets should not float in a box made for two hundred.
    const pad = 52;
    const xs = sim.map((n) => n.x ?? W / 2);
    const ys = sim.map((n) => n.y ?? H / 2);
    const x0 = Math.max(0, Math.min(...xs) - pad);
    const y0 = Math.max(0, Math.min(...ys) - pad);
    const w = Math.max(...xs) + pad > W ? W - x0 : Math.max(...xs) + pad - x0;
    const h = Math.max(...ys) + pad > H ? H - y0 : Math.max(...ys) + pad - y0;
    return { pos, radius, box: { x0, y0, w, h } };
  }, [shown, edges]);

  const maxW = Math.max(1, ...edges.map((e) => e.weight));
  const drawn = edges.filter((e) => layout.pos.has(e.a) && layout.pos.has(e.b));
  const info = hover ? shown.find((n) => n.id === hover) : null;

  if (shown.length === 0) return <p className="state">No wallets to draw.</p>;
  return (
    <div className="graph-wrap">
      <svg viewBox={`${layout.box.x0} ${layout.box.y0} ${layout.box.w} ${layout.box.h}`} style={{ maxWidth: layout.box.w * 1.5 }} role="group" aria-label="Wallet network of this cluster">
        <defs>
          <pattern id="graph-hatch" width="5" height="5" patternUnits="userSpaceOnUse" patternTransform="rotate(45)">
            <rect width="5" height="5" fill="var(--bg)" />
            <line x1="1" x2="1" y1="0" y2="5" stroke="var(--text)" strokeWidth="1.6" />
          </pattern>
        </defs>
        {drawn.map((e) => {
          const p = layout.pos.get(e.a)!;
          const q = layout.pos.get(e.b)!;
          const on = hover === e.a || hover === e.b;
          return (
            <line key={`${e.a}-${e.b}`} className={`graph-edge${on ? " on" : ""}`} x1={p.x} y1={p.y} x2={q.x} y2={q.y}
              strokeWidth={1 + 6 * Math.sqrt(e.weight / maxW)}>
              <title>{e.label}</title>
            </line>
          );
        })}
        {shown.map((n) => {
          const p = layout.pos.get(n.id)!;
          return (
            <Link key={n.id} to={`/wallets/${n.id}`} aria-label={`Wallet ${n.id}`} onFocus={() => setHover(n.id)} onBlur={() => setHover(null)}>
              <circle className="graph-node" style={n.hot ? { fill: "url(#graph-hatch)" } : undefined} cx={p.x} cy={p.y} r={layout.radius(n.size)}
                onMouseEnter={() => setHover(n.id)} onMouseLeave={() => setHover(null)}>
                <title>{n.id}</title>
              </circle>
              {shown.length <= 12 && (
                <text className="graph-label" x={p.x} y={p.y + layout.radius(n.size) + 13} textAnchor="middle">
                  {shorten(n.id)}
                </text>
              )}
            </Link>
          );
        })}
      </svg>
      <div className="graph-info">
        {info ? (
          <>
            <span className="mono">{info.id}</span>
            <br />
            <span className="muted">{info.lines.join(" · ")}</span>
          </>
        ) : (
          <span className="muted">
            {fmtCount(shown.length)} wallets{nodes.length > shown.length ? ` (largest ${MAX_NODES} of ${fmtCount(nodes.length)})` : ""},
            {" "}{fmtCount(drawn.length)} links. Hover a wallet for its numbers; click it to open its page.
            Node size = volume, line width = volume between two wallets (largest: {fmtUsd(maxW)}).
          </span>
        )}
      </div>
    </div>
  );
}
