// What moves. One loop runs while something changes, and stops when nothing does.
import { cell } from "./cell.mjs";

export const calm = matchMedia("(prefers-reduced-motion: reduce)");

const moving = new Set();
let frame = 0, before = 0;
function loop(now) {
  const dt = Math.min(0.05, Math.max(0.001, (now - before) / 1000));  // the first frame can carry an earlier time than the call
  before = now;
  for (const step of moving) if (!step(dt, now)) moving.delete(step);
  frame = moving.size ? requestAnimationFrame(loop) : 0;
}
/** Calls step(dt, now) on every frame until it returns something false. */
export function animate(step) {
  moving.add(step);
  if (!frame) { before = performance.now(); frame = requestAnimationFrame(loop); }
}

/** A drawn platelet that can be touched. It springs out fast and lets go slowly. */
export class Living {
  constructor(svg, { arms = 11 } = {}) {
    this.svg = svg;
    this.path = svg.querySelector("path");
    this.cuts = svg.querySelector(".cuts");
    this.seed = +svg.dataset.seed;
    this.arms = arms;
    this.now = { activation: 0, reach: 0, x: 0, y: 0 };
    this.goal = { ...this.now };
    this.toward = 0;
    this.step = this.step.bind(this);
  }
  to(goal) {
    Object.assign(this.goal, goal);
    if (calm.matches) { Object.assign(this.now, this.goal); this.draw(); } else animate(this.step);
  }
  /** Out in a moment, then back to `rest`. */
  startle(rest = 0, hold = 420) {
    clearTimeout(this.timer);
    this.to({ activation: 1.15 });
    this.timer = setTimeout(() => this.to({ activation: rest }), hold);
  }
  step(dt) {
    let busy = false;
    for (const key in this.goal) {
      const gap = this.goal[key] - this.now[key];
      const speed = key === "activation" || key === "reach" ? (gap > 0 ? 0.045 : 0.11) : 0.04;
      this.now[key] = Math.abs(gap) < 0.004 ? this.goal[key] : this.now[key] + gap * (1 - Math.exp(-dt / speed));
      busy ||= this.now[key] !== this.goal[key];
    }
    this.draw();
    return busy;
  }
  draw() {
    const { activation, reach, x, y } = this.now;
    const { body, arms } = cell({ seed: this.seed, radius: 100, arms: this.arms, activation, reach, toward: this.toward });
    this.path.setAttribute("d", body + arms.join(""));
    this.svg.style.translate = x || y ? `${x.toFixed(1)}px ${y.toFixed(1)}px` : "";
    this.cuts?.setAttribute("transform", `scale(${(0.05 * (1 - 0.14 * Math.min(1, activation))).toFixed(4)})`);
  }
}
