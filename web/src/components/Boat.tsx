import type { ReactNode } from "react";

// The paper boat is the site's one character. It always means the same thing: something resting on
// the data. On a finding it shows how well the idea held up (it floats, sits low or has sunk), on a
// chart it rides the price under the pointer, and on an empty page it waits on calm water.

/** 4 floats, 3 rides a little lower, 2 is half under, 1 is going down, 0 lies on the bottom. */
export type Buoyancy = 0 | 1 | 2 | 3 | 4;

/** The folded boat, 48 wide, with its waterline at y = 0 and its middle at x = 0. */
export function BoatShape() {
  return (
    <>
      <path className="boat-sail" d="M0 -30 L13 -9 L-13 -9 Z" />
      <path className="boat-fold" d="M0 -30 L13 -9 L0 -9 Z" />
      <path className="boat-hull" d="M-24 -14 L0 -6 L24 -14 L15 6 H-15 Z" />
      <path className="boat-side" d="M24 -14 L0 -6 L0 6 H15 Z" />
    </>
  );
}

const SURFACE = "C40 38 64 46 104 42S176 36 214 42S282 47 320 40";
const POSE: Record<Buoyancy, { y: number; tilt: number; say: string }> = {
  4: { y: 42, tilt: -3, say: "The boat floats." },
  3: { y: 47, tilt: 3, say: "The boat floats a little low." },
  2: { y: 55, tilt: 7, say: "The boat is half under water." },
  1: { y: 68, tilt: 24, say: "The boat is going down." },
  0: { y: 87, tilt: 11, say: "The boat has sunk." },
};

/** The picture on a finding. Without a result there is only water. */
export function FloatScene({ level }: { level: Buoyancy | null }) {
  const p = level === null ? null : POSE[level];
  return (
    <svg className="scene" viewBox="0 0 320 104" preserveAspectRatio="xMidYMid slice" role={p ? "img" : undefined} aria-label={p?.say} aria-hidden={p ? undefined : true}>
      <path className="w1" d="M0 0h320v104H0z" />
      <path className="w2" d={`M0 42${SURFACE}V104H0Z`} />
      {p && (
        <g className="float">
          <g transform={`translate(240 ${p.y}) rotate(${p.tilt})`}>
            <BoatShape />
          </g>
        </g>
      )}
      <path className="w2 veil" d={`M0 42${SURFACE}V104H0Z`} />
      <path className="w3" d="M0 92L46 86l58 7 62-6 54 7 44-4 56 5v9H0z" />
    </svg>
  );
}

/** What a page or a list shows when there is nothing in it. */
export function Calm({ title, children }: { title: string; children?: ReactNode }) {
  return (
    <div className="calm">
      <svg viewBox="0 0 240 88" width="240" height="88" aria-hidden="true">
        <g transform="translate(120 52) rotate(-3)">
          <BoatShape />
        </g>
        <path className="w2" d="M0 54c30-5 50 4 82 0s52-4 80 0 50 4 78-1v35H0z" />
      </svg>
      <p className="calm-title">{title}</p>
      {children && <p>{children}</p>}
    </div>
  );
}

/** The bottom of every page: the surface, then the footer under it. */
export function Shoreline() {
  return (
    <svg className="shoreline" viewBox="0 0 1440 150" preserveAspectRatio="xMidYMax slice" aria-hidden="true">
      <path className="w1" d="M0 74c150-22 262 14 420 2s250-34 430-14 240 26 360 12 160-16 230-10v86H0z" />
      <g transform="translate(1104 80) rotate(4) scale(1.15)">
        <BoatShape />
      </g>
      <path className="w2" d="M0 96c170 14 300-20 470-12s260 28 440 14 330-30 530-4v56H0z" />
      <path className="w3" d="M0 124c210-22 350 8 560 4s300-20 480-8 260 10 400-6v36H0z" />
      <path className="deep" d="M0 142c260-14 420 4 700 0s480-8 740-2v10H0z" />
    </svg>
  );
}
