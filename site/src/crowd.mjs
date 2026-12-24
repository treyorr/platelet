// The red cells of the ending, and the arms that hold them. Settled once, by pushing them apart; the same every time. Only the build uses this file.
import { WALL } from "./poses.mjs";
import { random } from "./random.ts";

const { x: X, y: Y, r: R, arms } = WALL, HIGH = 1080;
/** How far to the left the crowd goes: a window can be wider than the page. */
export const FAR = 1000;

const ends = arms.map(({ points }) => points.at(-1));
/** Nobody gets round the ends of the arms. */
const wall = [...arms.flatMap(({ points }) => points), ...ends.flatMap(([x, y]) => Array.from({ length: 12 }, (_, i) => [x, y + Math.sign(y - Y) * i * 20]))];

/** The crowd is as high as the upper arm where it meets it, and higher behind that. */
const HIGHEST = -130;
const top = (x) => Math.max(HIGHEST, 20 - 0.45 * Math.max(0, 330 - x));

/** { x, y, r, turn, speed }: 1920 by 1080 units, as the video has them. `speed` is how far a cell comes in a sixtieth of a second. */
export function settle() {
  const next = random(11);
  const cells = Array.from({ length: 132 }, () => ({ x: -FAR + next() * (FAR + 380), y: HIGHEST + next() * (HIGH + 190), r: 62 + 20 * next(), turn: (next() - 0.5) * 70, speed: 26 + 16 * next() }));
  for (let step = 0; step < 600; step++) {
    for (const c of cells) c.x += 0.9;  // they all push to the right
    for (let i = 0; i < cells.length; i++) for (let j = i + 1; j < cells.length; j++) {
      const a = cells[i], b = cells[j], dx = b.x - a.x, dy = b.y - a.y, d = Math.hypot(dx, dy) || 1, over = (a.r + b.r) * 0.95 - d;
      if (over > 0) { const k = (over / d) * 0.4; a.x -= dx * k; a.y -= dy * k; b.x += dx * k; b.y += dy * k; }
    }
    for (const c of cells) {
      const dx = c.x - X, dy = c.y - Y, d = Math.hypot(dx, dy) || 1, over = c.r + R * 0.86 - d;
      if (over > 0) { c.x += (dx / d) * over; c.y += (dy / d) * over; }
      for (const [x, y] of wall) if (Math.abs(c.y - y) < c.r) c.x = Math.min(c.x, x - Math.sqrt(c.r ** 2 - (c.y - y) ** 2) - 14);
      c.y = Math.min(HIGH + 60, Math.max(top(c.x) + c.r, c.y));
    }
  }
  return cells;
}
