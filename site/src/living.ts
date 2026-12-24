// The living platelet: one closed drawing for a body and its arms, in any pose, with dots that stick to it.
//
// The launch video draws the same cell with the same code: the same seed gives the same arms. Body and arms are melted into
// one outline, and the shading isn't baked: every dot has a place in the skin (on an arm: how far along it and how far across; on the body:
// angle and distance), and keeps it when the cell moves. Only its size follows the light, so nothing flickers or swims. Everything is a pure
// function of its arguments. The unit is the radius of the resting body. y points down.
import {random} from './random.ts';

type P = readonly [number, number];
/** An arm that is led by hand: its middle line runs through these points (cell units), as far as `weight` says. */
type Lead = {arm: number; points: P[]; weight?: number; thick?: number};
type Pose = {
  /** 0 a smooth disc, about 0.6 at rest, 1 spiked, up to 1.25 when startled. */
  activation?: number;
  /** Seconds. Breathing and swaying read it. */
  time?: number;
  /** Arms on the side of `toward` (radians) stretch to it, 0 to 1. */
  toward?: number;
  reach?: number;
  /** Arms give in to gravity, and the body sags. 0 to 1. */
  droop?: number;
  /** The height of the floor under the middle of the cell. Arms that reach it lie down on it. */
  floor?: number;
  /** Turns the whole cell, in radians. */
  turn?: number;
  leads?: Lead[];
  /** The length of single arms, as a part of what they would have. */
  trim?: Record<number, number>;
};
type Skin = {seed: number; arms: number; /** size of a dot, and the closest and the widest distance between dots, in cell units */ dot: number; gap: [number, number]};

const TAU = 2 * Math.PI, STEPS = 26, ROOT = 0.48; // an arm starts this far from the middle, well inside the body
const clamp = (x: number, lo = 0, hi = 1) => Math.min(hi, Math.max(lo, x));
const smooth = (x: number) => { const t = clamp(x); return t * t * (3 - 2 * t); };
const mix = (a: number, b: number, t: number) => a + (b - a) * t;
const long = (x: number, y: number) => Math.sqrt(x * x + y * y); // Math.hypot is several times slower
const around = (a: number) => Math.atan2(Math.sin(a), Math.cos(a));

type Trait = {angle: number; long: number; bend: number; thick: number; late: number};
/** Computes it once for every skin. */
const once = <T>(make: (skin: Skin) => T) => {
  const known = new Map<Skin, T>();
  return (skin: Skin): T => {
    if (!known.has(skin)) known.set(skin, make(skin));
    return known.get(skin)!;
  };
};
const traits = once(({seed, arms}): {phase: number; arms: Trait[]} => {
  const next = random(seed);
  const phase = next() * 6.28;
  return {phase, arms: Array.from({length: arms}, (_, i) => ({
    angle: ((i + (next() - 0.5) * 0.75) / arms) * TAU,
    long: 0.35 + 1.05 * next() ** 1.7, bend: (next() - 0.5) * 1.5, thick: 0.1 + 0.07 * next(), late: next() * 0.35,
  }))};
});

type Arm = {x: number[]; y: number[]; w: number[]; tx: number[]; ty: number[]; length: number; /** how much deeper a point can lie at the next piece of the arm */ most: number; box: [number, number, number, number]};
type Form = {arms: (Arm | null)[]; edge: (angle: number) => number; sag: number; turn: number};

/** Points at equal distances on a line through `points`. */
const even = (points: readonly P[], n: number): P[] => {
  const at = [0];
  for (let i = 1; i < points.length; i++) at.push(at[i - 1] + Math.hypot(points[i][0] - points[i - 1][0], points[i][1] - points[i - 1][1]));
  let j = 1;
  return Array.from({length: n}, (_, i) => {
    const s = (at.at(-1)! * i) / (n - 1);
    while (j < points.length - 1 && at[j] < s) j++;
    const t = clamp((s - at[j - 1]) / Math.max(1e-9, at[j] - at[j - 1]));
    return [mix(points[j - 1][0], points[j][0], t), mix(points[j - 1][1], points[j][1], t)];
  });
};

const pose = (skin: Skin, {activation = 0.62, time = 0, toward = 0, reach = 0, droop = 0, floor = 99, turn = 0, leads = [], trim = {}}: Pose): Form => {
  const {phase, arms} = traits(skin);
  const a = Math.max(0, activation);
  const spread = Math.min(Math.max(a, reach * 0.35), 1);
  const breath = 1 + 0.014 * Math.sin(time * 1.5);
  const mean = breath * (1 - 0.16 * spread), wave = breath * 0.035 * spread, shift = phase + 0.25 * Math.sin(time * 0.9);
  const edge = (t: number) => mean + wave * (Math.sin(3 * (t - turn) + shift) + Math.sin(5 * (t - turn) - phase));
  return {edge, turn, sag: 0.1 * droop + 0.18 * droop ** 3, arms: arms.map((own, i) => {
    const angle = own.angle + turn;
    const off = around(toward - angle);
    const want = reach * Math.max(0, Math.cos(off)) ** 3;
    const grown = clamp((Math.max(a, want) - own.late) / (1 - own.late), 0, 1.25);
    const lead = leads.find((l) => l.arm === i);
    if (grown === 0 && !lead) return null;
    const length = (own.long + 0.55 * want) * grown * (trim[i] ?? 1), root = 0.85 - ROOT, total = root + length;
    // Down is where an arm ends up when nothing holds it. It falls to its own side.
    const side = Math.cos(angle) >= 0 ? 1 : -1;
    const fallen = side > 0 ? around(Math.PI / 2 - angle) : -around(angle - Math.PI / 2);
    const down = fallen * (1 - 0.35 * (Math.abs(fallen) / Math.PI) ** 2);
    const sway = 0.13 * Math.sin(time * 1.7 + i * 2.1) + 0.05 * Math.sin(time * 2.9 + i * 1.3);
    let x = ROOT * Math.cos(angle), y = ROOT * Math.sin(angle);
    let line: P[] = [[x, y]];
    for (let s = 1; s <= STEPS; s++) {
      const out = Math.max(0, ((s / STEPS) * total - root) / Math.max(length, 1e-6));
      const t = angle + (own.bend * (1 - want) * (1 - 0.6 * droop) + off * want + sway) * out * out + down * droop * 0.95 * Math.min(1, out * 1.5);
      const low = floor - 0.06 - 0.05 * (1 - out);
      const fall = (total / STEPS) * Math.sin(t), rest = Math.max(0, Math.min(fall, low - y));
      x += fall > 0 && rest < fall ? side * Math.sqrt((total / STEPS) ** 2 - rest ** 2) : (total / STEPS) * Math.cos(t);
      y += fall > 0 ? rest : fall;
      line.push([x, y]);
    }
    let thick = own.thick, size = Math.min(1, grown * 1.5);
    if (lead) {
      const k = lead.weight ?? 1, led = even(lead.points, STEPS + 1);
      line = line.map((p, s) => [mix(p[0], led[s][0], k), mix(p[1], led[s][1], k)]);
      thick = mix(thick, lead.thick ?? thick, k);
      size = mix(size, 1, k);
    }
    const arm: Arm = {x: line.map((p) => p[0]), y: line.map((p) => p[1]), w: [], tx: [], ty: [], length: 0, most: 0, box: [0, 0, 0, 0]};
    for (let s = 0; s <= STEPS; s++) {
      const u = s / STEPS, p = Math.max(0, s - 1), q = Math.min(STEPS, s + 1);
      const dx = arm.x[q] - arm.x[p], dy = arm.y[q] - arm.y[p], l = Math.hypot(dx, dy) || 1;
      arm.tx.push(dx / l), arm.ty.push(dy / l);
      // Wide where it leaves the body, thin, and with a little bulb at the tip, as the real ones have.
      arm.w.push(size * (thick * (0.94 - 0.64 * u) + 0.15 * Math.exp(-u * 5) + 0.006 * Math.exp(-(((u - 0.96) / 0.08) ** 2))));
      if (!s) continue;
      const piece = Math.hypot(arm.x[s] - arm.x[s - 1], arm.y[s] - arm.y[s - 1]);
      arm.length += piece;
      arm.most = Math.max(arm.most, piece + Math.abs(arm.w[s] - arm.w[s - 1]));
    }
    const m = 0.45;
    arm.box = [Math.min(...arm.x) - m, Math.min(...arm.y) - m, Math.max(...arm.x) + m, Math.max(...arm.y) + m];
    return arm;
  })};
};

/** How deep a point lies in an arm (negative outside it), and how thick the arm is there. */
const inArm = (arm: Arm, px: number, py: number): [number, number] => {
  let best = -9, thick = 0.1;
  const {x, y, w, most} = arm;
  for (let s = 1; s <= STEPS; s++) {
    const ax = x[s - 1], ay = y[s - 1], aw = w[s - 1], bx = x[s], by = y[s], bw = w[s], dx = bx - ax, dy = by - ay, qx = px - ax, qy = py - ay;
    let t = (qx * dx + qy * dy) / (dx * dx + dy * dy || 1);
    t = t < 0 ? 0 : t > 1 ? 1 : t;
    const here = aw + (bw - aw) * t, d = here - long(qx - dx * t, qy - dy * t);
    if (d > best) best = d, thick = here;
    else if (best - d > 2 * most) s += Math.floor((best - d) / most) - 1; // none of these can be nearer
  }
  return [best, thick];
};
const inBody = (form: Form, px: number, py: number) => {
  const y = py / (1 - form.sag) - form.sag * 0.6, x = px / (1 + form.sag * 0.6);
  return form.edge(Math.atan2(y, x)) - long(x, y);
};

const MELT = 0.075; // how softly an arm grows out of the body
/** The depth of a point in the whole cell, 0 on its outline, and the thickness there. */
const deep = (form: Form, px: number, py: number): [number, number] => {
  const body = inBody(form, px, py);
  let sum = Math.exp(Math.max(-30, body / MELT)), round = sum * 0.95;
  const under = smooth(1 - body / 0.3); // inside the body an arm has no shape of its own
  if (under === 0) return [body, 0.95];
  for (const arm of form.arms) {
    if (!arm || px < arm.box[0] || py < arm.box[1] || px > arm.box[2] || py > arm.box[3]) continue;
    const [d, w] = inArm(arm, px, py);
    const e = under * Math.exp(Math.max(-30, d / MELT));
    sum += e, round += e * w;
  }
  return [MELT * Math.log(sum), round / sum];
};
/** The cell is as high as it is wide: a ball with tubes. */
const height = (form: Form, x: number, y: number) => {
  const [d, r] = deep(form, x, y);
  return Math.sqrt(Math.max(0, d * (2 * Math.max(r, d) - d)));
};
const LIGHT = (() => { const l = [-0.5, -0.62, 0.6], n = Math.hypot(...l); return l.map((v) => v / n); })();
/** 0 in the light, 1 in the shadow. */
const shade = (form: Form, x: number, y: number) => {
  const e = 0.012;
  const gx = (height(form, x + e, y) - height(form, x - e, y)) / (2 * e), gy = (height(form, x, y + e) - height(form, x, y - e)) / (2 * e);
  const lit = Math.max(0, (-gx * LIGHT[0] - gy * LIGHT[1] + 0.75 * LIGHT[2]) / Math.hypot(gx, gy, 0.75));
  return clamp((0.86 - lit) / 0.86) ** 0.8;
};

const area = (loop: P[]) => loop.reduce((s, [x, y], i) => { const [u, v] = loop[(i + 1) % loop.length]; return s + (x * v - u * y) / 2; }, 0);

// The outline: where the depth is 0, on a fine grid.
const outline = (form: Form, step = 0.024): P[][] => {
  let [x0, y0, x1, y1] = [-1.3, -1.3, 1.3, 1.3];
  for (const arm of form.arms) if (arm) x0 = Math.min(x0, arm.box[0]), y0 = Math.min(y0, arm.box[1]), x1 = Math.max(x1, arm.box[2]), y1 = Math.max(y1, arm.box[3]);
  const nx = Math.ceil((x1 - x0) / step) + 1, ny = Math.ceil((y1 - y0) / step) + 1;
  const field = new Float64Array(nx * ny).fill(NaN);
  const at = (i: number, j: number) => { const k = j * nx + i; return Number.isNaN(field[k]) ? (field[k] = deep(form, x0 + i * step, y0 + j * step)[0] || 1e-9) : field[k]; };
  // Coarse first: the depth changes by at most 1 per unit, so that far from the outline whole blocks are skipped.
  const near = (i: number, j: number, size: number) => Math.abs(at(Math.min(nx - 1, i + size / 2), Math.min(ny - 1, j + size / 2))) < step * size * 0.8 + 0.02;
  const B = 4 * Math.max(1, Math.round(0.048 / step)), links = new Map<number, [number, P]>();
  const key = (i: number, j: number, vertical: number) => (j * nx + i) * 2 + vertical;
  const cross = (i: number, j: number, vertical: number): P => {
    const a = at(i, j), b = vertical ? at(i, j + 1) : at(i + 1, j), t = a / (a - b);
    return vertical ? [x0 + i * step, y0 + (j + t) * step] : [x0 + (i + t) * step, y0 + j * step];
  };
  for (let bj = 0; bj < ny - 1; bj += B) for (let bi = 0; bi < nx - 1; bi += B) if (near(bi, bj, B))
  for (let sj = bj; sj < Math.min(ny - 1, bj + B); sj += 2) for (let si = bi; si < Math.min(nx - 1, bi + B); si += 2) if (near(si, sj, 2)) {
    for (let j = sj; j < Math.min(ny - 1, sj + 2); j++) for (let i = si; i < Math.min(nx - 1, si + 2); i++) {
      const a = at(i, j) > 0, b = at(i + 1, j) > 0, d = at(i + 1, j + 1) > 0, e = at(i, j + 1) > 0;
      if (a === b && b === d && d === e) continue;
      // The four sides: top, right, bottom, left. The inside is on the left of every piece.
      const top = key(i, j, 0), right = key(i + 1, j, 1), bottom = key(i, j + 1, 0), left = key(i, j, 1);
      const spot = (k: number): P => k === top ? cross(i, j, 0) : k === right ? cross(i + 1, j, 1) : k === bottom ? cross(i, j + 1, 0) : cross(i, j, 1);
      const enter: number[] = [], leave: number[] = [];
      if (a && !b) enter.push(top); else if (!a && b) leave.push(top);
      if (b && !d) enter.push(right); else if (!b && d) leave.push(right);
      if (d && !e) enter.push(bottom); else if (!d && e) leave.push(bottom);
      if (e && !a) enter.push(left); else if (!e && a) leave.push(left);
      if (enter.length === 2) { // a saddle: keep apart what the middle keeps apart
        const order = [top, right, bottom, left];
        const middle = (at(i, j) + at(i + 1, j) + at(i + 1, j + 1) + at(i, j + 1)) / 4 > 0;
        for (const k of enter) { const n = order.indexOf(k); links.set(k, [order[(n + (middle ? 1 : 3)) % 4], spot(k)]); }
      } else links.set(enter[0], [leave[0], spot(enter[0])]);
    }
  }
  const loops: P[][] = [];
  while (links.size) {
    const loop: P[] = [];
    let k = links.keys().next().value!;
    for (let link = links.get(k); link; link = links.get(k)) loop.push(link[1]), links.delete(k), (k = link[0]);
    if (loop.length > 6 && !(area(loop) < 0 && area(loop) > -0.05)) loops.push(loop); // no peepholes: they would look like eyes
  }
  return loops;
};

// The skin: where the dots are. Each dot knows how far it is from those that were there before it, and shows when the shadow asks for dots that close.
type Dot = {arm: number; a: number; b: number; gap: number};
/** All arms out: the pose in which the dots were given their places. */
const whole = once((skin) => pose(skin, {activation: 1}));
const SIDE = 0.12; // the skin of an arm is this much wider than the arm, for the place where it leaves the body
const grow = once((skin): Dot[] => {
  const next = random(skin.seed * 7919 + 13);
  const scatter = (area: number, throwOne: () => [number, number, number, number]) => { // x, y on the flat skin, and its own coordinates
    const out: Dot[] = [], [close, wide] = skin.gap, cell = close;
    const grid = new Map<number, [number, number][]>();
    for (let gap = wide; gap >= close; gap *= 0.94) {
      const tries = Math.ceil((area / (gap * gap)) * 5), reach = Math.ceil(gap / cell);
      for (let n = 0; n < tries; n++) {
        const [x, y, a, b] = throwOne();
        const i = Math.floor(x / cell), j = Math.floor(y / cell);
        let free = true;
        for (let u = i - reach; free && u <= i + reach; u++) for (let v = j - reach; free && v <= j + reach; v++)
          for (const [p, q] of grid.get(u * 4096 + v) ?? []) if ((p - x) ** 2 + (q - y) ** 2 < gap * gap) { free = false; break; }
        if (!free) continue;
        const k = i * 4096 + j;
        if (!grid.has(k)) grid.set(k, []);
        grid.get(k)!.push([x, y]);
        out.push({arm: -1, a, b, gap});
      }
    }
    return out;
  };
  const dots = scatter(Math.PI, () => { const a = next() * TAU, r = Math.sqrt(next()); return [r * Math.cos(a), r * Math.sin(a), a, r]; });
  whole(skin).arms.forEach((arm, i) => {
    if (!arm) return;
    const wide = (u: number) => arm.w[Math.round(u * STEPS)] + SIDE * Math.exp(-u * 4);
    const most = wide(0);
    dots.push(...scatter(arm.length * 2 * most, () => {
      let u = next(), v = (next() * 2 - 1) * most;
      while (Math.abs(v) > wide(u)) u = next(), v = (next() * 2 - 1) * most;
      return [u * arm.length, v, u, v / wide(u)];
    }).map((d) => ({...d, arm: i})));
  });
  return dots;
});

/** What every dot was like in earlier frames: the shadow on it, and how much of it the outline and other arms leave. With it, each frame looks
 * again at a quarter of the dots only. They stick to the skin, so both change slowly. */
type Memory = {dark: number[]; left: number[]; frame: number};
type Drawn = {/** the outline as an SVG path */ d: string; /** x, y and radius of every dot */ dots: [number, number, number][]; area: number; box: [number, number, number, number]};
/** Draws the cell around 0,0. All lengths of the result are multiplied by `scale`. */
export const draw = (skin: Skin, how: Pose, {scale = 1, stipple = true, fine = 1, memory = {dark: [], left: [], frame: 0}}: {memory?: Memory; scale?: number; stipple?: boolean; fine?: number} = {}): Drawn => {
  const form = pose(skin, how);
  const loops = outline(form, 0.024 * fine);
  const f = (v: number) => Math.round(v * scale * 10) / 10;
  const mid = (p: P, q: P): P => [(p[0] + q[0]) / 2, (p[1] + q[1]) / 2];
  const d = loops.map((loop) => {
    const s = mid(loop.at(-1)!, loop[0]);
    return `M${f(s[0])} ${f(s[1])}` + loop.map((p, i) => { const e = mid(p, loop[(i + 1) % loop.length]); return `Q${f(p[0])} ${f(p[1])} ${f(e[0])} ${f(e[1])}`; }).join('') + 'Z';
  }).join('');
  const all = loops.flat(), box: Drawn['box'] = [Math.min(...all.map((p) => p[0])) * scale, Math.min(...all.map((p) => p[1])) * scale, Math.max(...all.map((p) => p[0])) * scale, Math.max(...all.map((p) => p[1])) * scale];
  const dots: Drawn['dots'] = [];
  if (stipple) {
    const full = whole(skin), [close, wide] = skin.gap, {dark, left} = memory, again = memory.frame++ % 4;
    for (const [id, {arm, a, b, gap}] of grow(skin).entries()) {
      const now = arm < 0 ? null : form.arms[arm], old = id in dark && id % 4 !== again;
      if (arm >= 0 && !now) continue;
      const room = now ? gap * Math.sqrt(now.length / full.arms[arm]!.length) : gap;
      const shows = () => dark[id] >= 0.05 && room * clamp(dark[id], close / wide, 1) > 0.94 * close;
      if (old && !shows()) continue;
      let x: number, y: number;
      if (now) {
        const s = a * STEPS, i = Math.min(STEPS - 1, Math.floor(s)), t = s - i;
        const w = mix(now.w[i], now.w[i + 1], t) + SIDE * Math.exp(-a * 4);
        const tx = mix(now.tx[i], now.tx[i + 1], t), ty = mix(now.ty[i], now.ty[i + 1], t);
        x = mix(now.x[i], now.x[i + 1], t) - ty * w * b, y = mix(now.y[i], now.y[i + 1], t) + tx * w * b;
      } else {
        const t = a + form.turn, r = b * form.edge(t);
        x = r * Math.cos(t) * (1 + form.sag * 0.6), y = (r * Math.sin(t) + form.sag * 0.6) * (1 - form.sag);
      }
      if (!old) {
        dark[id] = 0;
        let mine = now ? smooth((-0.1 * close - inBody(form, x, y)) / (0.5 * close)) : 1; // 0 where another part of the cell has its own dots
        if (now && mine) {
          const here = inArm(now, x, y)[0];
          for (const other of form.arms) if (other && other !== now) mine = Math.min(mine, smooth((here - inArm(other, x, y)[0]) / close));
        }
        left[id] = mine && mine * clamp((deep(form, x, y)[0] - skin.dot * 1.6) / skin.dot); // the outline stays clean
        if (!left[id]) continue;
        dark[id] = shade(form, x, y);
        if (!shows()) continue;
      }
      const need = close / clamp(dark[id], close / wide, 1);
      const size = smooth((room / need - 0.94) / 0.14) * left[id] * (0.72 + 0.4 * dark[id]) * smooth((dark[id] - 0.05) / 0.05);
      if (size > 0.08) dots.push([x * scale, y * scale, skin.dot * size * scale]);
    }
  }
  return {d, dots, area: loops.reduce((sum, loop) => sum + area(loop), 0) * scale * scale, box};
};

/** The line of an arm that starts at its own root and arrives at `to`, coming from the direction `from` (radians). */
export const toward = (skin: Skin, arm: number, to: P, {from, bow}: {from: number; bow: number}): P[] => {
  const angle = traits(skin).arms[arm].angle;
  const a: P = [ROOT * Math.cos(angle), ROOT * Math.sin(angle)], far = Math.hypot(to[0] - a[0], to[1] - a[1]) * bow;
  const b: P = [a[0] + far * Math.cos(angle), a[1] + far * Math.sin(angle)], c: P = [to[0] - far * Math.cos(from), to[1] - far * Math.sin(from)];
  return Array.from({length: 33}, (_, i) => {
    const t = i / 32, u = 1 - t;
    return [0, 1].map((k) => u ** 3 * a[k] + 3 * u * u * t * b[k] + 3 * u * t * t * c[k] + t ** 3 * to[k]) as unknown as P;
  });
};
/** The line of an arm that goes over some points: from its own root to the last of them, in a smooth bend. */
export const over = (skin: Skin, arm: number, points: readonly P[], turn = 0): P[] => {
  const angle = traits(skin).arms[arm].angle + turn, at = (d: number): P => [d * Math.cos(angle), d * Math.sin(angle)];
  const all = [at(0), at(ROOT), at(0.72), ...points], last = all.length - 1;
  return Array.from({length: (last - 1) * 10 + 1}, (_, n) => { // Catmull-Rom
    const i = Math.min(last - 1, 1 + Math.floor(n / 10)), t = (n - (i - 1) * 10) / 10, [a, b, c, d] = [all[i - 1], all[i], all[i + 1], all[Math.min(last, i + 2)]];
    return [0, 1].map((k) => b[k] + 0.5 * t * (c[k] - a[k] + t * (2 * a[k] - 5 * b[k] + 4 * c[k] - d[k] + t * (3 * (b[k] - c[k]) + d[k] - a[k])))) as unknown as P;
  });
};
