// A platelet. At rest (activation 0) it is a smooth disc; touched (1), it throws out arms, as the real ones do.
// Pure and seeded: the same arguments always give the same shapes, so the website and the video draw the same cell.
// `toward` and `reach` are the site's addition: arms that point at an angle grow and bend to it. Without them nothing changes.
export const random = (seed) => () => {
  seed = (seed + 0x6d2b79f5) | 0;
  let t = Math.imul(seed ^ (seed >>> 15), 1 | seed);
  t = (t + Math.imul(t ^ (t >>> 7), 61 | t)) ^ t;
  return ((t ^ (t >>> 14)) >>> 0) / 2 ** 32;
};

const smooth = (points) => {  // a closed curve through the midpoints
  const mid = (a, b) => [(a[0] + b[0]) / 2, (a[1] + b[1]) / 2];
  const f = ([x, y]) => `${x.toFixed(2)} ${y.toFixed(2)}`;
  let d = `M${f(mid(points.at(-1), points[0]))}`;
  points.forEach((p, i) => { d += `Q${f(p)} ${f(mid(p, points[(i + 1) % points.length]))}`; });
  return d + "Z";
};

/**
 * { body, arms }: SVG paths around 0,0. Fill them all with one colour. `time` in seconds makes the arms sway.
 * `toward` (radians) and `reach` (0 to 1) stretch the arms on that side, whatever the activation.
 */
export function cell({ seed = 7, radius = 100, activation = 1, arms = 11, time = 0, toward = 0, reach = 0 } = {}) {
  const next = random(seed), a = Math.max(0, activation);
  const phase = next() * 6.28;
  const spread = Math.min(Math.max(a, reach * 0.35), 1);
  const body = smooth(Array.from({ length: 40 }, (_, i) => {
    const t = (i / 40) * 2 * Math.PI;
    const r = radius * (1 - 0.16 * spread + 0.035 * spread * (Math.sin(3 * t + phase) + Math.sin(5 * t - phase)));
    return [r * Math.cos(t), r * Math.sin(t)];
  }));
  const paths = Array.from({ length: arms }, (_, i) => {
    const angle = ((i + (next() - 0.5) * 0.75) / arms) * 2 * Math.PI;
    const long = 0.35 + 1.05 * next() ** 1.7, bend = (next() - 0.5) * 1.5, thick = 0.1 + 0.07 * next(), late = next() * 0.35;
    const off = Math.atan2(Math.sin(toward - angle), Math.cos(toward - angle));  // how far this arm is from the thing it wants
    const want = reach * Math.max(0, Math.cos(off)) ** 3;
    const grown = Math.max(0, Math.min(1.25, (Math.max(a, want) - late) / (1 - late)));
    if (grown === 0) return "";
    const length = radius * (long + 0.55 * want) * grown, left = [], right = [], steps = 14;
    let x = radius * 0.6 * Math.cos(angle), y = radius * 0.6 * Math.sin(angle);
    const root = radius * 0.25, total = root + length;
    for (let s = 0; s <= steps; s++) {
      const u = s / steps, out = Math.max(0, (u * total - root) / Math.max(length, 1e-6));
      const turn = angle + (bend * (1 - want) + off * want + 0.14 * Math.sin(time * 1.7 + i * 2.1)) * out * out;
      if (s) { x += (total / steps) * Math.cos(turn); y += (total / steps) * Math.sin(turn); }
      const flare = 0.2 * Math.exp(-u * 4.5);  // a wide root, so that an arm grows out of the body
      const w = radius * (thick * (1 - 0.62 * u) + flare) * Math.min(1, grown * 1.5) * (s === steps ? 0.55 : 1);
      left.push([x + w * Math.sin(turn), y - w * Math.cos(turn)]);
      right.unshift([x - w * Math.sin(turn), y + w * Math.cos(turn)]);
    }
    return smooth([...left, ...right]);
  }).filter(Boolean);
  return { body, arms: paths };
}
