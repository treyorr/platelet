// What moves. One loop runs while something changes, and stops when nothing does.
import { coarse, picture } from "./poses.mjs";

export const calm = matchMedia("(prefers-reduced-motion: reduce)");

const moving = new Set();
let frame = 0, timer = 0, before = 0;
function loop(now) {
  const dt = Math.min(0.2, Math.max(0.001, (now - before) / 1000));  // the first frame can carry an earlier time than the call
  let wait = Infinity;
  before = now;
  for (const step of moving) {
    const next = step(dt, now);
    if (next === false) moving.delete(step); else wait = Math.min(wait, next === true ? 0 : next);
  }
  frame = 0;  // only now: a step may call animate
  if (!moving.size) return;
  if (wait < 1 / 30) frame = requestAnimationFrame(loop); else timer = setTimeout(() => { frame = requestAnimationFrame(loop); }, wait * 1000 - 8);
}
/** Calls step(dt, now) until it returns false: on the next frame after true, or after a number of seconds. */
export function animate(step) {
  moving.add(step);
  if (frame) return;
  clearTimeout(timer);
  before = performance.now();
  frame = requestAnimationFrame(loop);
}

// At rest a platelet stirs for a moment: its arms sway to another place. Then it stands still. In seconds; the first time is soon after it comes into view.
const STIR = 1.6, EVERY = 9, FIRST = 2.5, FRAME = 1 / 30;

/** A drawn platelet in one of the poses. It springs out fast and lets go slowly. One that is `alive` also stirs now and then while it is on the screen, and calls `stirs`. */
export class Living {
  constructor(svg, kind, { alive = false, stirs, moved } = {}) {
    Object.assign(this, { svg, kind, stirs, moved, toward: 0, time: 0, idle: 0, due: false, stirring: false, start: 0, awake: false, how: { fine: 2, memory: { dark: [], left: [], frame: 0 } } });
    this.ink = svg.querySelector(".ink");
    this.dots = svg.querySelector(".dots");
    const { activation, droop = 0 } = kind.pose({});
    this.rest = { activation, droop, reach: 0, pull: 0, grip: 1 };
    this.now = { ...this.rest, x: 0, y: 0 };
    this.goal = { ...this.now };
    this.step = this.step.bind(this);
    if (alive) new IntersectionObserver(([{ intersectionRatio, boundingClientRect }]) => {
      this.awake = intersectionRatio >= 0.5;
      this.how.fine = coarse(boundingClientRect.width);
      this.start = performance.now() + (FIRST - EVERY) * 1000;
      if (this.awake) this.to({});
    }, { threshold: 0.5 }).observe(svg);
  }
  to(goal) {
    Object.assign(this.goal, goal);
    if (calm.matches) { Object.assign(this.now, this.goal); this.draw(); } else animate(this.step);
  }
  relax() { this.to(this.rest); }
  /** Out in a moment, then back. */
  startle(hold = 420) {
    clearTimeout(this.timer);
    this.to({ activation: 1.25, droop: 0 });
    this.timer = setTimeout(() => this.to({ activation: this.rest.activation, droop: this.rest.droop }), hold);
  }
  step(dt, now) {
    const alive = this.awake && !calm.matches, t = ((now - this.start) / 1000) % EVERY, before = this.stirring;
    this.stirring = alive && t < STIR;
    if (this.stirring) this.time += dt * 2 * Math.sin((Math.PI * t) / STIR) ** 2;  // it starts and ends softly
    if (this.stirring && !before) this.stirs?.();
    let changing = false;
    for (const key in this.goal) {
      const gap = this.goal[key] - this.now[key];
      if (!gap) continue;
      changing = true;
      const speed = key === "x" || key === "y" ? 0.04 : gap > 0 ? 0.045 : 0.11;
      this.now[key] = Math.abs(gap) < 0.008 ? this.goal[key] : this.now[key] + gap * (1 - Math.exp(-dt / speed));
    }
    this.idle += dt;
    this.due ||= changing || this.stirring;
    if (this.due && this.idle > (changing ? 0.012 : FRAME - 0.012)) this.draw();  // not more than about 60 a second
    return changing || this.due || (this.stirring ? FRAME : alive && EVERY - t);
  }
  draw() {
    this.idle = 0;
    this.due = false;
    const { x, y, ...pose } = this.now;
    const { ink, dots } = picture(this.kind, { ...pose, toward: this.toward, time: this.time }, this.how);
    this.ink.setAttribute("d", ink);
    this.dots?.setAttribute("d", dots);
    this.svg.style.translate = x || y ? `${x.toFixed(1)}px ${y.toFixed(1)}px` : "";
    this.moved?.(this.now);
  }
}
