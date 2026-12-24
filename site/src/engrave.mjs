// The engraving: a flat disc of ink, and the lines that a graver would cut out of it. Only the build uses this file.
import { random } from "./cell.mjs";

export const UNIT = 2000;  // the radius of the drawing, so that whole numbers are precise enough

const dimpled = (r) => (r >= 1 ? 0 : Math.sqrt(1 - r * r) * (0.207 + 2.003 * r * r - 1.123 * r ** 4));  // a red cell: Evans and Fung, 1972
const domed = (r) => (r >= 1 ? 0 : 0.8 * Math.sqrt(1 - r * r));  // a platelet

/** { disc, cuts }: two SVG paths around 0,0. `lines` cuts run across the whole cell, tilted by `tilt`, as far as `rim`. */
export function engrave({ seed = 3, lines = 54, tilt = -0.42, steps = 64, depth = 0.62, bow = 0.16, dome = false, rim = 0.975, scale = UNIT } = {}) {
  const height = dome ? domed : dimpled;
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

/** The cuts of a bar, as one tile that repeats sideways: long strokes that swell and run out, closer together at the foot. */
export function strokes({ seed = 5, width = 420, height = 28, rows = 3 } = {}) {
  const next = random(seed);
  let d = "";
  for (let j = 0; j < rows; j++) {
    const y = height * (0.52 + 0.17 * j), weight = 0.75 + 0.55 * j;
    let x = -next() * width * 0.4;
    const first = x;
    while (x < first + width - 30) {  // the last stroke meets the first one of the next tile
      const long = Math.min(first + width - x, width * (0.22 + 0.4 * next())), end = x + long - 5;
      const cut = (from) => `M${from.toFixed(1)} ${y.toFixed(1)}q${(long * 0.45).toFixed(1)} ${(-weight * 1.5).toFixed(2)} ${(end - x).toFixed(1)} 0q${(-long * 0.45).toFixed(1)} ${(weight * 1.5).toFixed(2)} ${(x - end).toFixed(1)} 0z`;
      d += cut(x);
      if (x < 0) d += cut(x + width);
      x += long;
    }
  }
  return { d, width, height };
}
