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

export function drawWave() {
  const body = path([...edge(wave, 0), ...edge(wave, 1).reverse(), [RIGHT + 200, 820], [LEFT, 820]].map((p) => p.map((v) => v * SCALE)));
  const cuts = cut(wave, { seen: above(830), dark: (s, t, x, y) => {
    const under = smooth((0.42 - s) / 0.42) * smooth((t - 0.42) / 0.25);       // below the lip there is no light
    const bands = 0.5 + 0.5 * Math.sin(s * 19 + 1.2 * Math.sin(t * 5));           // the water is striped
    const back = smooth((x - 1650) / 1300), low = smooth((y - 470) / 330);
    return 0.06 + 0.5 * bands * (0.45 + 0.55 * t) + 0.42 * under + 0.35 * back + 0.8 * low - 0.35 * smooth((s - 0.72) / 0.2) * smooth((t - 0.5) / 0.3);
  } });
  const swell = path([...edge(front, 0), ...edge(front, 0.5).reverse()].map((p) => p.map((v) => v * SCALE)));
  const swells = cut(front, { seen: above(HIGH + 100), pitch: 8, steps: 160, dark: (s, t, x) => 1.1 * smooth(s / 0.4) + (0.2 - 0.4 * s) * Math.sin(x / 150 + s * 9) });
  return { body, cuts, swell, swells, foam: foam() };
}

/** The crest breaks into cells, thickest at the lip. All of them hang on to the water or to each other: a loose one looks like a mistake. */
function foam() {
  const next = random(23), cells = [];
  const add = (x, y, r) => { if (cells.every((c) => Math.hypot(c.x - x, c.y - y) > (c.r + r) * 0.82)) cells.push({ x, y, r, turn: (next() - 0.5) * 80 }); };
  for (let i = 0; i < 900; i++) {
    const t = 0.7 + 0.3 * Math.sqrt(next()), side = next(), [x, y] = wave(side < 0.6 ? 1 : 0, t), k = (t - 0.7) / 0.3;
    add(x + (next() - 0.65) * 60 * k, y + (next() - 0.4) * 60 * k, (9 + 26 * next() ** 1.6) * (0.45 + 0.75 * k));
  }
  const shore = [...edge(wave, 0, 600), ...edge(wave, 1, 600)];
  const held = new Set(cells.filter((c) => shore.some(([x, y]) => Math.hypot(c.x - x, c.y - y) < c.r * 0.9)));
  for (const c of held) for (const o of cells) if (Math.hypot(c.x - o.x, c.y - o.y) < c.r + o.r) held.add(o);  // a set also visits what is added on the way
  return [...held].sort((a, b) => a.r - b.r);
}
