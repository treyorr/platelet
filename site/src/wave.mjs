// The wave of the hero: water that is cut like a woodblock, and a crest that breaks into red cells. Only the build uses this file.
import { random } from "./random.ts";

const clamp = (x, lo = 0, hi = 1) => Math.min(hi, Math.max(lo, x)), smooth = (x) => { const t = clamp(x); return t * t * (3 - 2 * t); }, mix = (a, b, t) => a + (b - a) * t;

/** A smooth line through points, as a function of 0 to 1 that moves along it evenly. */
function through(points) {
  const dense = [];
  for (let i = 0; i < points.length - 1; i++) for (let n = 0; n < 40; n++) {
    const [a, b, c, d] = [points[Math.max(0, i - 1)], points[i], points[i + 1], points[Math.min(points.length - 1, i + 2)]], t = n / 40;
    dense.push([0, 1].map((k) => b[k] + 0.5 * t * (c[k] - a[k] + t * (2 * a[k] - 5 * b[k] + 4 * c[k] - d[k] + t * (3 * (b[k] - c[k]) + d[k] - a[k])))));
  }
  dense.push(points.at(-1));
  const far = [0];
  for (let i = 1; i < dense.length; i++) far.push(far[i - 1] + Math.hypot(dense[i][0] - dense[i - 1][0], dense[i][1] - dense[i - 1][1]));
  return (u) => {
    const s = clamp(u) * far.at(-1);
    let lo = 0, hi = far.length - 1;
    while (hi - lo > 1) { const m = (lo + hi) >> 1; if (far[m] <= s) lo = m; else hi = m; }
    const t = (s - far[lo]) / (far[hi] - far[lo] || 1);
    return [mix(dense[lo][0], dense[hi][0], t), mix(dense[lo][1], dense[hi][1], t)];
  };
}

/** Water between some lines: `at(s, t)` is a place on it, `s` across the stream and `t` along it. */
function sheet(profiles) {
  const lines = profiles.map(through), last = lines.length - 1;
  return (s, t) => {
    const x = clamp(s) * last, i = Math.min(last - 1, Math.floor(x)), u = x - i, at = lines.map((line) => line(t));
    const [a, b, c, d] = [at[Math.max(0, i - 1)], at[i], at[i + 1], at[Math.min(last, i + 2)]];
    return [0, 1].map((k) => b[k] + 0.5 * u * (c[k] - a[k] + u * (2 * a[k] - 5 * b[k] + 4 * c[k] - d[k] + u * (3 * (b[k] - c[k]) + d[k] - a[k]))));
  };
}
/** Leaves out the points that a straight line comes close to. */
const plain = (points, off = 0.55) => {
  const keep = (from, to) => {
    const [ax, ay] = points[from], [bx, by] = points[to], l = Math.hypot(bx - ax, by - ay) || 1;
    let most = off, at = 0;
    for (let i = from + 1; i < to; i++) { const far = Math.abs((bx - ax) * (points[i][1] - ay) - (by - ay) * (points[i][0] - ax)) / l; if (far > most) { most = far; at = i; } }
    return at ? [...keep(from, at), ...keep(at, to)] : [points[from]];
  };
  return [...keep(0, points.length - 1), points.at(-1)];
};
const path = (all) => {
  const points = plain(all);
  let [px, py] = points[0].map(Math.round), d = `M${px} ${py}l`, steps = [];
  for (const point of points.slice(1)) { const [x, y] = point.map(Math.round); if (x === px && y === py) continue; steps.push(`${x - px} ${y - py}`); [px, py] = [x, y]; }
  return d + steps.join(" ").replaceAll(" -", "-") + "z";
};
export const SCALE = 2;  // whole numbers are precise enough at this size

/**
 * The cuts of a sheet. Where the stream widens a new cut begins between two others, so that they are always about `pitch` apart.
 * `dark(s, t, x, y)` is how much of the ink they take away: at 1 nothing is left.
 */
function cut(at, { levels = 9, pitch = 9, steps = 150, dark, seen }) {
  const N = 2 ** levels;
  let d = "";
  for (let n = 1; n < N; n++) {
    let level = levels, m = n;
    while (m % 2 === 0) { m /= 2; level--; }  // cuts of level 1 are always there, those of the last one only where it is widest
    const s = n / N;
    let run = [];
    const flush = () => {
      if (run.length > 3) {
        run[0][2] *= 0.2; run.at(-1)[2] *= 0.2;
        d += path([...run.map(([x, y, w, nx, ny]) => [(x + nx * w) * SCALE, (y + ny * w) * SCALE]), ...run.toReversed().map(([x, y, w, nx, ny]) => [(x - nx * w) * SCALE, (y - ny * w) * SCALE])]);
      }
      run = [];
    };
    for (let i = 0; i <= steps; i++) {
      const t = i / steps, [x, y] = at(s, t);
      if (!seen(x, y)) { flush(); continue; }
      const [ax, ay] = at(s, Math.max(0, t - 0.004)), [bx, by] = at(s, Math.min(1, t + 0.004)), l = Math.hypot(bx - ax, by - ay) || 1, nx = -(by - ay) / l, ny = (bx - ax) / l;
      const [ux, uy] = at(s - 0.5 / N, t), [vx, vy] = at(s + 0.5 / N, t), apart = Math.abs((vx - ux) * nx + (vy - uy) * ny) * N;  // the whole sheet's width, if it were as wide everywhere as here
      const deep = Math.max(0, Math.log2(apart / pitch)), whole = Math.floor(deep), more = smooth((deep - whole) * 1.6 - 0.3);
      const part = level <= whole ? 1 - more / 2 : level === whole + 1 ? more / 2 : 0;
      const w = 0.5 * (apart / 2 ** whole) * part * Math.min(1.12, Math.max(0, dark(s, t, x, y)));
      if (w > 0.35) run.push([x, y, w, nx, ny]); else flush();
    }
    flush();
  }
  return d;
}

// ---- The wave, on units of its own. It stands at the right and breaks to the left, over the platelet.

const INNER = [[-900, 700], [-300, 690], [250, 700], [700, 706], [1080, 690], [1330, 620], [1475, 500], [1510, 365], [1455, 245], [1340, 180], [1215, 182], [1125, 240], [1085, 318]];
const MIDDLE = [[900, 1250], [1150, 1080], [1400, 920], [1585, 740], [1680, 560], [1690, 390], [1610, 240], [1470, 140], [1310, 110], [1180, 145], [1105, 225], [1080, 322]];
const OUTER = [[3600, 700], [3100, 600], [2700, 470], [2350, 330], [2060, 210], [1820, 110], [1600, 48], [1410, 26], [1250, 62], [1140, 140], [1085, 235], [1074, 326]];
const wave = sheet([INNER, MIDDLE, OUTER]);
const FRONT = [[-900, 742], [-500, 716], [-100, 738], [300, 768], [700, 752], [1100, 716], [1500, 730], [1900, 768], [2300, 740], [2700, 712], [3300, 750]];
const front = sheet([FRONT, FRONT.map(([x, y], i) => [x + 40, y + 124 + 16 * Math.sin(i * 2)]), FRONT.map(([x]) => [x, 1000])]);

export const LEFT = -900, RIGHT = 3300, HIGH = 900;
const above = (low) => (x, y) => x > LEFT - 30 && x < RIGHT + 30 && y < low;
const edge = (at, s, n = 160) => Array.from({ length: n + 1 }, (_, i) => at(s, i / n));

/** Where they are across the stream, how wide, and how far along it they go. */
const STRIPES = [[0.17, 0.011, 0.88], [0.3, 0.016, 0.96], [0.43, 0.012, 0.84], [0.55, 0.017, 0.94], [0.68, 0.012, 0.82], [0.8, 0.015, 0.92], [0.91, 0.009, 0.8]];

export function drawWave() {
  const body = path([...edge(wave, 0), ...edge(wave, 1).reverse(), [RIGHT + 200, 820], [LEFT, 820]].map((p) => p.map((v) => v * SCALE)));
  const cuts = cut(wave, { seen: above(830), dark: (s, t, x, y) => {
    const under = smooth((0.4 - s) / 0.4) * smooth((t - 0.4) / 0.25);  // below the lip there is no light
    const back = smooth((x - 1700) / 1300), low = smooth((y - 470) / 330);
    // Broad dark stripes give the water its bulk. They begin at the foot, and run out before the crest.
    const stripe = STRIPES.reduce((most, [at, wide, end]) => Math.max(most, smooth(1.5 - Math.abs(s - at - 0.02 * Math.sin(t * 6)) / (wide * (1.15 - 0.75 * t))) * smooth((end - t) / 0.16)), 0);
    const fine = 0.5 + 0.5 * Math.sin(s * 34 + 1.4 * Math.sin(t * 5));
    return 0.05 + 0.3 * fine * (0.4 + 0.6 * t) + 0.95 * stripe + 0.4 * under + 0.3 * back + 0.75 * low;
  } });
  const swell = path([...edge(front, 0), ...edge(front, 0.5).reverse()].map((p) => p.map((v) => v * SCALE)));
  const swells = cut(front, { seen: above(HIGH + 100), pitch: 8, steps: 160, dark: (s, t, x) => 1.1 * smooth(s / 0.4) + (0.2 - 0.4 * s) * Math.sin(x / 150 + s * 9) });
  return { body, cuts, swell, swells, ...foam() };
}

/** The claws of the crest: where they begin (across and along the stream), their direction there, how long and how wide they are, and how far they bend. */
const CLAWS = [
  [1, 0.8, 3.12, 105, 21, 0.9], [1, 0.865, 3.22, 160, 33, 1.3], [1, 0.925, 3.1, 200, 42, 1.25], [1, 0.975, 2.7, 215, 46, 1.0],
  [0.5, 0.995, 2.2, 190, 44, 0.7], [0, 0.965, 1.9, 130, 33, 0.35],
];
/** The crest breaks into claws of froth, which bend down and get thin to their tips. Drops fly off them, and off the board. */
function foam() {
  const next = random(31), foam = [], drops = [];
  const add = (list, x, y, r, close) => { if (list.every((c) => Math.hypot(c.x - x, c.y - y) > (c.r + r) * close)) list.push({ x, y, r, turn: (next() - 0.5) * 80 }); };
  const claws = CLAWS.map(([s, t, angle, long, wide, bend]) => {
    const line = [[...wave(s, t), angle]];
    for (let i = 1; i <= 20; i++) { const [x, y, a] = line.at(-1); line.push([x + Math.cos(a) * long / 20, y + Math.sin(a) * long / 20, a - (bend / 20) * (0.4 + 1.2 * i / 20)]); }
    return { line, wide };
  });
  // The large cells first, and then smaller ones into the gaps.
  for (let round = 0; round < 6; round++) for (const { line, wide } of claws) for (let n = 0; n < 60; n++) {
    const u = next() ** 1.15, [x, y, a] = line[Math.round(u * 20)], w = wide * (1 - u) ** 0.8 + 3, v = (next() * 2 - 1) * w * 0.8;
    add(foam, x - Math.sin(a) * v, y + Math.cos(a) * v, Math.max(3.5, w * (0.8 - 0.12 * round) * (0.75 + 0.4 * next())), 0.8);
  }
  // The rim behind them, thinner the further back.
  for (let n = 0; n < 420; n++) {
    const u = next() ** 0.6, t = 0.66 + 0.34 * u, [x, y] = wave(1, t);
    add(foam, x + (next() - 0.5) * 34 * u, y + (next() - 0.45) * 32 * u, 3.5 + 19 * u * next() ** 1.4, 0.82);
  }
  for (const { line } of claws) {
    const [x, y, a] = line.at(-1);
    for (let i = 0; i < 7; i++) { const far = 14 + 85 * next() ** 1.3, turn = a + (next() - 0.5) * 0.9; add(drops, x + Math.cos(turn) * far, y + Math.sin(turn) * far + far * far / 260, (3 + 8 * next() ** 2) * (1.15 - far / 140), 1.15); }
  }
  // The board throws a fan before its nose.
  for (let n = 0; n < 34; n++) {
    const u = next(), a = -Math.PI + 0.1 + 0.85 * next();
    add(drops, 985 + Math.cos(a) * (14 + 120 * u), 712 + Math.sin(a) * (12 + 115 * u), (12 - 8.5 * u) * (0.6 + 0.5 * next()), 1.05);
  }
  const free = ({ x, y, r }) => x < 1120 && foam.every((c) => Math.hypot(c.x - x, c.y - y) > c.r + r);  // not on the foam or the water
  return { drops: drops.filter(free), foam: foam.sort((a, b) => a.r - b.r) };
}
