// The platelet of the site: always the same one, the one of the video too. The build draws its first frame and the script the others.
import { draw, over, toward } from "./living.ts";

const skin = (dot, close, wide) => ({ seed: 38, arms: 11, dot, gap: [close, wide] });
const SMALL = skin(0.026, 0.066, 0.4), LARGE = skin(0.0165, 0.041, 0.26), HUGE = skin(0.0088, 0.0215, 0.14);  // its dots, for the size that it is shown at

/** Three arms hold the edge at its right, and `pull` moves the edge to the left. */
export const holding = {
  skin: LARGE,
  pose: ({ pull = 0 }) => ({
    activation: 0.95, trim: { 2: 0.8, 3: 0.72 },
    leads: [[10, 1.45, -0.86, 0.8], [0, 1.56, -0.075, 0.1], [1, 1.46, 0.73, -0.7]].map(([arm, x, y, from]) => ({ arm, points: toward(LARGE, arm, [x - pull, y], { from, bow: 0.42 }) })),
  }),
};
const bow = (from, over, to) => Array.from({ length: 33 }, (_, i) => { const t = i / 32, u = 1 - t; return [0, 1].map((k) => u * u * from[k] + 2 * u * t * over[k] + t * t * to[k]); });
/** Where it stands in the ending, on 1920 by 1080 units, and the two arms that make the wall: up and down, bent back a little by the weight. */
export const WALL = { x: 452, y: 536, r: 166, arms: [
  { arm: 8, points: bow([452, 456], [512, 206], [392, 30]) },
  { arm: 3, points: bow([452, 616], [512, 866], [392, 1050]) },
] };
/** It holds back a crowd. `grip` is how far its arms are out, and `pull` moves them against the crowd. */
export const holdingBack = {
  skin: LARGE,
  pose: ({ grip = 1, pull = 0 }) => ({
    activation: 0.75 + 0.3 * grip, trim: { 0: 0.7, 1: 0.8, 2: 0.7, 10: 0.4 },
    leads: WALL.arms.map(({ arm, points }) => ({ arm, weight: grip, points: points.map(([x, y]) => [(x - WALL.x) / WALL.r - pull, (y - WALL.y) / WALL.r]) })),
  }),
};
/** On its name, in the dip between the second l and the last t, with an arm over each of the two. The places are those of the video's first scene. */
const SEAT = { x: 1573, y: 352, r: 304, turn: -0.32 };
export const seated = {
  ...SEAT, skin: HUGE,
  pose: () => ({
    activation: 0.92, turn: SEAT.turn, trim: { 0: 0.5, 1: 0.5, 6: 1.22, 7: 1.15, 8: 0.48, 9: 0.5, 10: 0.46 },
    leads: [
      [5, 0.1, [1372, 450], [1288, 458], [1218, 500], [1198, 598]], [2, 0.09, [1784, 530], [1834, 562], [1845, 610]],
      [4, 0.1, [1480, 602], [1464, 634]], [3, 0.1, [1612, 612], [1636, 644]],
    ].map(([arm, thick, ...places]) => ({ arm, thick, points: over(HUGE, arm, places.map(([x, y]) => [(x - SEAT.x) / SEAT.r, (y - SEAT.y) / SEAT.r]), SEAT.turn) })),
  }),
};
/** It rides the wave of the hero: two arms stand on the board, and the others keep the balance. */
export const surfing = {
  skin: LARGE,
  /** Its body leans by `leanX` and `leanY` radii, and its feet stay where they are. `stretch` is how far its arms go `toward` something, `tilt` turns the board, and it sways with `life`. */
  rest: { leanX: 0, leanY: 0, tilt: 0, stretch: 0, life: 0 }, free: { toward: 0 },
  pose: ({ leanX = 0, leanY = 0 }) => ({
    activation: 0.98, turn: -0.1, trim: { 0: 0.9, 1: 0.5, 4: 0.45, 5: 0.75, 6: 1.12, 7: 0.9, 10: 1.05 },
    leads: [[3, 0.15, [-0.5, 1.02], [-0.78, 1.36], [-0.72, 1.78]], [2, 0.15, [0.86, 0.72], [1.06, 1.02], [0.9, 1.28]]].map(([arm, thick, hip, knee, foot]) => {
      const out = arm === 3 ? -1 : 1, bent = Math.max(0, leanY);
      const places = [[hip[0] - 0.2 * leanX, hip[1] - 0.25 * leanY], [knee[0] - 0.55 * leanX + 0.75 * out * bent, knee[1] - 0.7 * leanY], [foot[0] - leanX, foot[1] - leanY]];
      return { arm, thick, points: over(LARGE, arm, places, -0.1) };
    }),
  }),
};
/** A few pixels wide: only its outline. */
export const tiny = { skin: SMALL, stipple: false, pose: () => ({ activation: 0.8, trim: { 3: 0.6, 10: 0.5 } }) };

const circles = Array.from({ length: 60 }, (_, i) => { const r = i / 20; return `a${r} ${r} 0 1 0 ${2 * r} 0a${r} ${r} 0 1 0 ${-2 * r} 0`; });
const tenth = (x) => Math.round(x * 10) / 10;
const dot = ([x, y, r]) => `M${tenth(x - r)} ${tenth(y)}${circles[Math.round(r * 20)]}`;
/** How coarse the outline may be at a width in pixels. It is most of the work, and a large one shows its corners. */
export const coarse = (width) => Math.min(3, Math.max(1.4, 212 / width));
/** { ink, dots, area, box }: two SVG paths around 0,0. The resting body has a radius of 100. The area is the ink's, arms included. */
export function picture({ skin, stipple = true, pose }, now = {}, { fine = 1.4, memory } = {}) {
  const { d, dots, area, box } = draw(skin, { ...pose(now), ...now }, { scale: 100, fine, stipple, memory });
  return { ink: d, dots: dots.map(dot).join(""), area, box };
}
