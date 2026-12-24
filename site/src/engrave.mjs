// The engraving: a flat disc of ink, and the lines that a graver would cut out of it. Only the build uses this file.
import { random } from "./random.ts";

export const UNIT = 2000;  // the radius of the drawing, so that whole numbers are precise enough

const height = (r) => (r >= 1 ? 0 : Math.sqrt(1 - r * r) * (0.207 + 2.003 * r * r - 1.123 * r ** 4));  // a red cell: Evans and Fung, 1972

/** { disc, cuts }: two SVG paths around 0,0. `lines` cuts run across the whole cell, tilted by `tilt`, as far as `rim`. */
export function engrave({ seed = 3, lines = 54, tilt = -0.42, steps = 64, depth = 0.62, bow = 0.16, rim = 0.975, scale = UNIT } = {}) {
  const next = random(seed), p = [next() * 6, next() * 6, next() * 6];
  const edge = (t) => 1 + 0.0016 * (Math.sin(3 * t + p[0]) + Math.sin(5 * t + p[1]) + 0.4 * Math.sin(29 * t + p[2]));
  const disc = `M${Array.from({ length: 180 }, (_, i) => {
    const t = (i / 180) * 2 * Math.PI, r = scale * edge(t);
    return `${Math.round(r * Math.cos(t))} ${Math.round(r * Math.sin(t))}`;
  }).join("L")}Z`;

  const light = [-0.55, -0.62, 0.56], c = Math.cos(tilt), s = Math.sin(tilt);
  const dark = (x, y) => {
    const e = 0.004, k = depth, at = (a, b) => height(Math.hypot(a, b));
    const nx = -k * (at(x + e, y) - at(x - e, y)) / (2 * e), ny = -k * (at(x, y + e) - at(x, y - e)) / (2 * e);
    const lit = (nx * light[0] + ny * light[1] + light[2]) / Math.hypot(nx, ny, 1);
    return Math.max(0, Math.min(1, (0.66 - lit) / 0.95));
  };
  let cuts = "";
  const pitch = 2 / lines;
  for (let j = 0; j < lines; j++) {
    const v = -1 + (j + 0.5) * pitch, half = Math.sqrt(Math.max(0, rim ** 2 - v * v));
    if (half < 0.3) continue;  // too short a cut to follow the rim
    let run = [];
    const flush = () => {
      if (run.length > 2) {
        const outline = [...run.map(([x, y, w]) => [x, y - w]), ...run.toReversed().map(([x, y, w]) => [x, y + w])]
          .map(([x, y]) => [Math.round(scale * (x * c - y * s)), Math.round(scale * (x * s + y * c))]);
        let [px, py] = outline[0];
        cuts += `M${px} ${py}l`;
        cuts += outline.slice(1).map(([x, y]) => { const step = `${x - px} ${y - py}`; [px, py] = [x, y]; return step; }).join(" ").replaceAll(" -", "-") + "z";
      }
      run = [];
    };
    for (let i = 0; i <= steps; i++) {
      const u = -half + (i / steps) * 2 * half, wobble = 0.0016 * Math.sin(u * 23 + j * 1.7);
      const taper = Math.min(1, 0.12 + (half - Math.abs(u)) / 0.05);  // a cut runs out before the edge
      const w = pitch * 0.46 * taper * dark(u * c - v * s, u * s + v * c) ** 0.85;
      const point = [u, v - bow * (height(Math.hypot(u, v)) - 0.2) * Math.min(1, half * 1.4) + wobble, w];
      if (w > pitch * 0.035) run.push(point); else flush();
    }
    flush();
  }
  return { disc, cuts };
}

/**
 * The cuts of a bar, by the same hand and under the same light. The bar is a rod: the lines wind around it, and the shadow is on its underside.
 * It starts clean, for the name, and gets darker the further it goes. The drawing hangs at the bar's right end.
 */
export function rod({ seed = 5, width = 1500, height = 96, clean = 420, lines = 10.4, tilt = 0.42 } = {}) {
  const next = random(seed), half = height / 2, wind = half / Math.tan(tilt), across = height / lines / Math.sin(tilt);
  let d = "";
  for (let from = clean - 3 * wind; from < width + 2 * wind; from += across) {
    const wild = (next() - 0.5) * 0.1, run = [];
    for (let t = -1.5; t < 1.4; t += 0.085) {  // the angle around the rod: -1.57 is its lower edge, 0 its middle
      const x = from + wind * t, y = half - half * Math.sin(t) + 0.5 * Math.sin(x / 31 + from);
      const gone = Math.max(0, Math.min(1, (x - clean) / (width - clean)));
      const lit = 0.62 * Math.sin(t) + 0.56 * Math.cos(t);
      const dark = ((0.66 - lit) / 0.95 + 0.1 * Math.sin(x / 170 + 1) + wild) * (0.45 + 0.6 * gone) + 0.55 * Math.max(0, gone - 0.7) ** 0.8 - 0.32 * (1 - gone) ** 3;
      const slope = Math.atan2(half * Math.cos(t), wind), pitch = across * Math.sin(slope);
      const w = pitch * 0.46 * Math.max(0, Math.min(0.94, dark)) ** 0.85;
      if (x < clean || dark < 0.03) { if (run.length) break; continue; }
      run.push([x, y, Math.max(0.12, w), slope]);
    }
    if (run.length < 4) continue;
    run[0][2] *= 0.3;
    run.at(-1)[2] = 0.1;
    const f = ([x, y, w, a], way) => `${(x + way * w * Math.sin(a)).toFixed(1)} ${(y + way * w * Math.cos(a)).toFixed(1)}`;
    d += `M${[...run.map((point) => f(point, -1)), ...run.toReversed().map((point) => f(point, 1))].join("L")}Z`;
  }
  return { d, width, height };
}

/** Places for dots, never too close: `need(x, y)` is the distance to the next one there, or nothing where it is light. */
function scatter(next, tries, place, need) {
  const kept = [];
  for (let i = 0; i < tries; i++) {
    const [x, y] = place(next), far = need(x, y);
    if (far && kept.every(([a, b]) => (x - a) ** 2 + (y - b) ** 2 >= far * far)) kept.push([x, y]);
  }
  return kept;
}
/** The same for platelet's bar, in its own ink: dots, thicker towards the lower right. */
export function grain({ seed = 9, width = 420, height = 96, gap = 3.6 } = {}) {
  const next = random(seed);
  const dots = scatter(next, 9000, () => [next() * (width - 5) + 1, next() * (height - 6) + 3], (x, y) => {
    const dark = Math.max(0, 0.95 * (y / height) ** 1.7 + 0.75 * Math.max(0, 1 - (width - x) / 60) ** 2 - 0.12);
    return dark > 0.1 && gap / Math.min(1, dark) ** 0.8;
  });
  return { d: dots.map(([x, y]) => `M${x.toFixed(1)} ${y.toFixed(1)}h0`).join(""), width, height };
}
