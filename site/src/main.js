import { Living, animate, calm } from "./motion.js";
import { holding, holdingBack, surfing, tiny } from "./poses.mjs";
import { isOn, play, toggle } from "./sound.js";

const $ = (selector, from = document) => from.querySelector(selector);
const $$ = (selector, from = document) => [...from.querySelectorAll(selector)];
const NS = "http://www.w3.org/2000/svg";
const draw = (tag, attributes, parent) => {
  const node = document.createElementNS(NS, tag);
  for (const key in attributes) node.setAttribute(key, attributes[key]);
  return parent.appendChild(node);
};

// ---- Sound

const sound = $("#sound");
sound.setAttribute("aria-pressed", isOn());
sound.addEventListener("click", () => {
  toggle();
  sound.setAttribute("aria-pressed", isOn());
  play("relay");
});

// ---- The hero. The platelet keeps its balance. It leans to the pointer and reaches for it, ducks when it is right above, and turns over in the air when it is pressed.

const rider = $(".rider"), front = $(".front"), surfer = new Living($(".cell", rider), surfing, { alive: true, stirs: rock, moved: ({ leanX, leanY, tilt }) => {
  surfer.svg.style.translate = `${(50 * leanX).toFixed(2)}% ${(50 * leanY).toFixed(2)}%`;
  rider.style.rotate = `${tilt.toFixed(2)}deg`;
} });
const drops = $$(".drops use");
/** The drops fall out of the picture, and the water throws new ones into their places, from `below`. */
function splash(below) {
  drops.forEach((drop, i) => {
    const side = ((i * 7) % 11) - 7, down = 44 + ((i * 5) % 9) * 6;
    drop.animate([
      { translate: "0 0", opacity: 1, easing: "ease-in" }, { translate: `${side * 3}px ${down}px`, opacity: 0, offset: 0.45 },
      { translate: `${-side * 2}px ${below}px`, opacity: 0, offset: 0.46, easing: "cubic-bezier(.2, .7, .4, 1)" }, { translate: "0 0", opacity: 1 },
    ], { duration: 1100 + ((i * 13) % 7) * 70, delay: ((i * 3) % 8) * 45 });
  });
}
let flying;
/** The water moves under it for as long as it stirs. */
function rock() {
  if (flying || calm.matches) return;
  const how = { duration: 1600, easing: "ease-in-out" };
  rider.animate([{ transform: "none" }, { transform: "translate(-2.2%, 1.6%) rotate(-3deg)", offset: 0.35 }, { transform: "translate(1.2%, -1%) rotate(1.5deg)", offset: 0.72 }, { transform: "none" }], how);
  front.animate([{ transform: "none" }, { transform: "translate(.35%, .5%)", offset: 0.4 }, { transform: "none" }], how);
  splash(-40);
}

const between = (x) => Math.max(0, Math.min(1, x)), soft = (x) => between(x) ** 2 * (3 - 2 * between(x));
let pointer, bored;
/** What it does about the pointer. All lengths are radii of its body. */
function notice() {
  const box = surfer.svg.getBoundingClientRect(), { leanX, leanY } = surfer.now, r = surfer.svg.clientWidth / 2;
  const x = (pointer.x - box.x - box.width / 2) / r - leanX, y = (pointer.y - box.y - box.height / 2) / r - leanY, far = Math.hypot(x, y) || 1;
  const care = soft((8 - far) / 6), above = soft((1.15 - far) / 0.8);  // from across the hero it only leans a little
  if (!care) return leave();
  const angle = Math.atan2(y, x), { now } = surfer;
  if (now.stretch < 0.02) now.toward = angle;  // its arms are at rest, so nobody sees the turn
  const side = (x / far) * care * (1 - above);
  surfer.to({
    leanX: 0.3 * side, leanY: (y > 0 ? 0.2 : 0.26) * (y / far) * care * (1 - above) + 0.3 * above,
    tilt: 4.5 * side, stretch: soft((6 - far) / 4) * (1 - above), toward: now.toward + Math.atan2(Math.sin(angle - now.toward), Math.cos(angle - now.toward)),
    activation: surfer.rest.activation + 0.14 * above, life: 1,
  });
  clearTimeout(bored);
  bored = setTimeout(() => surfer.to({ life: 0 }), 4000);
}
function leave() {
  clearTimeout(bored);
  if (surfer.goal.life || surfer.goal.leanX || surfer.goal.leanY) surfer.relax();
}
if (matchMedia("(hover: hover)").matches) {
  let queued = false;
  addEventListener("pointermove", (event) => {
    pointer = event;
    if (queued || flying || calm.matches || event.pointerType === "touch") return;
    queued = true;
    requestAnimationFrame(() => { queued = false; if (surfer.awake && !flying) notice(); });
  }, { passive: true });
  document.documentElement.addEventListener("pointerleave", leave);
}

surfer.svg.addEventListener("pointerdown", (event) => {
  if (flying) return;
  play("thread", { length: 0.8 });
  if (calm.matches) return surfer.startle(420);
  const transformOrigin = "50% 23%";  // the middle of its body
  flying = rider.animate([
    { transformOrigin, transform: "none", easing: "cubic-bezier(.2, .7, .5, 1)" }, { transformOrigin, transform: "translate(1%, -6%) rotate(-190deg)", offset: 0.48, easing: "cubic-bezier(.5, 0, .8, .5)" },
    { transformOrigin, transform: "translate(0, 2.2%) rotate(-360deg)", offset: 0.86, easing: "ease-out" }, { transformOrigin, transform: "rotate(-360deg)" },
  ], { duration: 780 });
  surfer.to({ leanX: 0, leanY: -0.16, tilt: 0, stretch: 0, activation: 1.25 });  // it jumps out of its knees, and lands in them
  setTimeout(() => { surfer.to({ leanY: 0.34, activation: 1.1 }); splash(90); }, 610);
  play("thump", { pitch: 1.1 }, 0.66);
  flying.onfinish = () => {
    flying = undefined;
    if (event.pointerType === "mouse" && surfer.awake) { pointer ??= event; notice(); } else surfer.relax();
  };
});

// ---- The command, wherever it stands. The cell beside it copies it, and holds on to it for a moment.

function install(command) {
  const code = $("code", command), copy = document.createElement("button");
  copy.type = "button";
  copy.className = "copy";
  copy.innerHTML = `<svg class="cell" viewBox="-100 -100 200 200" aria-hidden="true"><path class="ink"/></svg><span>Copy</span>`;
  const spoken = document.createElement("span");
  spoken.className = "hidden";
  spoken.setAttribute("role", "status");
  command.append(copy, spoken);
  const hand = new Living($("svg", copy), tiny), word = $("span", copy);
  hand.draw();
  const arm = draw("path", {}, draw("svg", { class: "arm", "aria-hidden": "true" }, command));
  let grip = 0, holding = 0, forget;

  // The arm: from the cell at the right, under the text, up and around its first letter. `t` is how far it has come.
  function drawArm() {
    if (!grip) return arm.setAttribute("d", "");
    const row = command.getBoundingClientRect(), text = code.getBoundingClientRect(), root = hand.svg.getBoundingClientRect();
    const sx = root.x + root.width / 2 - row.x, sy = root.y + root.height / 2 - row.y;
    const left = text.x - row.x - 7, right = text.right - row.x + 14, low = text.bottom - row.y + 1, high = text.y - row.y + 3;
    const spine = [];
    for (let i = 0; i <= 12; i++) { const u = i / 12, e = u * u * (3 - 2 * u); spine.push([sx + (right - sx) * u, sy + (low - sy) * e]); }
    for (let i = 1; i <= 14; i++) { const u = i / 14; spine.push([right + (left + 8 - right) * u, low + 1.4 * Math.sin(u * 9)]); }
    for (let i = 1; i <= 8; i++) { const t = (i / 8) * Math.PI / 2; spine.push([left + 8 - 8 * Math.sin(t), low - 8 + 8 * Math.cos(t)]); }
    for (let i = 1; i <= 4; i++) spine.push([left + (i / 4) ** 2 * 5, low - 8 + (high - low + 8) * (i / 4)]);
    const far = [0];
    for (let i = 1; i < spine.length; i++) far.push(far[i - 1] + Math.hypot(spine[i][0] - spine[i - 1][0], spine[i][1] - spine[i - 1][1]));
    const end = far.at(-1) * grip, a = [], b = [];
    for (let i = 0; i < spine.length; i++) {
      let [x, y] = spine[i];
      const last = far[i] >= end;
      if (last && i) { const u = (end - far[i - 1]) / (far[i] - far[i - 1] || 1), [px, py] = spine[i - 1]; x = px + (x - px) * u; y = py + (y - py) * u; }
      const [nx, ny] = spine[Math.min(i + 1, spine.length - 1)], [ox, oy] = spine[Math.max(i - 1, 0)], n = Math.hypot(nx - ox, ny - oy) || 1;
      const w = 0.8 + 2.4 * Math.max(0, 1 - far[i] / end) ** 0.6;
      a.push([x + ((ny - oy) / n) * w, y - ((nx - ox) / n) * w]);
      b.unshift([x - ((ny - oy) / n) * w, y + ((nx - ox) / n) * w]);
      if (last && i) break;
    }
    arm.setAttribute("d", `M${[...a, ...b].map((p) => p.map((v) => v.toFixed(1)).join(" ")).join("L")}Z`);
  }
  const pullArm = (dt) => {
    grip = holding ? Math.min(1, grip + dt / 0.17) : Math.max(0, grip - dt / 0.12);
    drawArm();
    if (holding && grip === 1) {  // taut
      code.animate([{ translate: "0" }, { translate: "7px" }, { translate: "5px" }], { duration: 110, easing: "ease-out" });
      code.style.translate = "5px";
    }
    return holding ? grip < 1 : grip > 0;
  };
  function letGo() {
    holding = 0;
    word.textContent = "Copy";
    spoken.textContent = "";
    code.style.translate = "";
    hand.relax();
    if (calm.matches) { grip = 0; drawArm(); } else if (grip) animate(pullArm);
  }
  copy.addEventListener("click", async () => {
    clearTimeout(forget);
    try {
      await navigator.clipboard.writeText(code.textContent);
    } catch {
      getSelection().selectAllChildren(code);
      word.textContent = "Selected";
      spoken.textContent = "Couldn\u2019t copy. The command is selected.";
      play("tick", { pitch: 0.6 });
      forget = setTimeout(letGo, 2600);
      return;
    }
    word.textContent = "Copied";
    spoken.textContent = `Copied ${code.textContent}`;
    holding = 1;
    hand.to({ activation: 1.2 });
    if (calm.matches) { grip = 1; drawArm(); } else { grip = 0; animate(pullArm); }
    play("thread", { pitch: 1.1 });
    play("snap", {}, calm.matches ? 0 : 0.165);
    reactOnce();
    forget = setTimeout(letGo, 2400);
  });
  copy.addEventListener("pointerenter", () => { if (!holding) hand.to({ activation: 1.1 }); });
  copy.addEventListener("pointerleave", () => { if (!holding) hand.relax(); });
}
$$(".command").forEach(install);

// The prompt for coding agents.
for (const button of $$(".agent button")) {
  const rest = button.textContent, spoken = document.createElement("span");
  spoken.className = "hidden";
  spoken.setAttribute("role", "status");
  button.after(spoken);
  let forget;
  button.addEventListener("click", async () => {
    clearTimeout(forget);
    try {
      await navigator.clipboard.writeText(button.dataset.prompt);
      button.textContent = "Copied. Paste it there";
      play("snap");
      reactOnce();
    } catch {
      button.textContent = "Couldn\u2019t copy. See /llms.txt";
      play("tick", { pitch: 0.6 });
    }
    spoken.textContent = button.textContent;
    forget = setTimeout(() => { button.textContent = rest; spoken.textContent = ""; }, 2600);
  });
}

// The tab holds it too. Once.
let reacted = false;
function reactOnce() {
  if (reacted) return;
  reacted = true;
  const icon = $("link[rel=icon]"), rest = icon.href, title = document.title;
  icon.href = "/favicon-held.svg";
  document.title = "Copied. Platelet";
  setTimeout(() => { icon.href = rest; document.title = title; }, 2400);
}

// ---- Benchmarks. Press one and it runs again: all bars at one speed, so the race is true to the numbers.

const SLOW = [100, 10, 1];  // how many times slower than real; the slowest that ends within a race's length
const RACE = 2700, FILL = 2048;  // ms; MiB per second
const pitchOf = (x) => 1.55 - 0.3 * Math.log10(Math.max(1, x));  // 1.5 ms is high, 1,067.5 ms is low
let running;
/** Draws a bar from zero. What stands behind it comes along. */
function grow(lane, duration) {
  const bar = $("i", lane), behind = lane.matches(".ours:not(.in), .out") ? [$(".who", lane), $("b", lane)] : [];
  return [
    bar.animate([{ clipPath: "inset(0 100% 0 0)" }, { clipPath: "inset(0)" }], { duration }),
    ...behind.map((word) => word.animate([{ transform: `translateX(${-bar.offsetWidth}px)` }, { transform: "none" }], { duration })),
  ];
}

function run(section, button) {
  running?.();
  const { unit } = section.dataset, memory = unit === "MiB", digits = memory ? 0 : 1, per = unit === "s" ? 1000 : 1;
  const lanes = $$(".lane[data-x]", section).map((lane) => ({ lane, x: +lane.dataset.x, text: $("b", lane), final: $("b", lane).textContent }));
  const most = Math.max(...lanes.map(({ x }) => x));
  const slow = memory ? 1000 / FILL : SLOW.find((n) => most * n <= RACE) ?? 1;
  const count = (x) => `${(x / per).toLocaleString("en-US", { minimumFractionDigits: digits, maximumFractionDigits: digits })} ${unit}`;
  button.textContent = memory ? "2 GiB a second" : slow === 1 ? "In real time" : `Slowed ${slow}x`;
  button.setAttribute("aria-busy", "true");
  for (const one of lanes) {
    const { lane, x } = one, ours = lane.classList.contains("ours"), duration = x * slow;
    one.end = duration;
    if (!calm.matches) one.moves = grow(lane, duration);
    if (ours) play("tick", { pitch: pitchOf(x) }, duration / 1000);
    else play("thump", { pitch: pitchOf(x), length: 0.7 + 0.25 * Math.log10(x) }, duration / 1000);
  }
  let over = false;
  const start = performance.now();
  const finish = () => {
    over = true;
    running = undefined;
    button.textContent = "Run it";
    button.removeAttribute("aria-busy");
    for (const { text, final, moves = [] } of lanes) { text.textContent = final; for (const move of moves) move.cancel(); }
  };
  running = finish;
  animate((_, now) => {
    if (over) return false;
    const passed = now - start;
    if (!calm.matches) for (const { text, final, end } of lanes) text.textContent = passed >= end ? final : count(Math.max(0, passed) / slow);
    if (passed < most * slow) return true;
    finish();
    return false;
  });
}

for (const section of $$(".race")) {
  // The first time that they come into view, the bars grow, all at one speed. The numbers stand there from the start.
  const lanes = $(".lanes", section);
  if (!calm.matches && lanes.getBoundingClientRect().top > innerHeight) {
    lanes.classList.add("still");
    new IntersectionObserver(([{ isIntersecting }], observer) => {
      if (!isIntersecting) return;
      observer.disconnect();
      lanes.classList.remove("still");
      for (const lane of $$(".lane[data-x]", lanes)) grow(lane, 900 * lane.style.getPropertyValue("--v"));
    }, { threshold: 0.35 }).observe(lanes);
  }
  const button = document.createElement("button");
  button.type = "button";
  button.className = "again";
  button.textContent = "Run it";
  button.setAttribute("aria-describedby", section.getAttribute("aria-labelledby"));
  $(".task", section).append(button);
  button.addEventListener("click", () => run(section, button));
  lanes.addEventListener("click", () => { if (!String(getSelection())) run(section, button); });  // not when somebody selects a number
  for (const lane of $$(".lane[data-x]", section)) lane.addEventListener("pointerenter", (event) => {
    if (event.pointerType !== "touch") play("tick", { pitch: pitchOf(+lane.dataset.x), hover: true });
  });
}

// ---- The one that holds the result. It gives it a tug when it stirs, and when it is touched.

const slip = $(".slip"), holder = new Living($(".holder svg"), holding, { alive: true, stirs: () => tug(0.16, 300), moved: ({ pull }) => slip.style.setProperty("--pull", pull.toFixed(3)) });
let later;
function tug(far, hold = 190) {
  clearTimeout(later);
  holder.to({ pull: far, activation: 1.1 });
  later = setTimeout(() => holder.relax(), hold);
}
holder.svg.addEventListener("pointerenter", (event) => {
  if (event.pointerType === "touch") return;
  tug(0.14);
  play("thread", { length: 0.5, hover: true });
});
holder.svg.addEventListener("pointerdown", () => {
  tug(0.3);
  play("thread", { length: 0.5 });
  play("snap", {}, 0.07);
});

// ---- The contract. When its table comes into view it is still whole, and then the bad rows move aside.

const table = $(".rows");
if (!calm.matches && table.getBoundingClientRect().top > innerHeight) {
  table.classList.add("whole");
  new IntersectionObserver(([{ intersectionRatio }], observer) => {
    if (intersectionRatio < 0.7) return;
    observer.disconnect();
    setTimeout(() => {
      table.classList.remove("whole");
      play("thread", { length: 0.8 });
      play("snap", {}, 0.3);
    }, 350);
  }, { threshold: 0.7 }).observe(table);
}

// ---- The ending. The first time that it comes into view, the crowd rushes in and the platelet stops it. After that it holds.

const flow = $(".flow"), crowd = $(".crowd"), RUSH = 700;  // ms
const guard = new Living($(".cell", flow), holdingBack, { alive: true, stirs: () => { if (guard.goal.grip) push(-0.05, 260); }, moved: ({ pull }) => crowd.style.setProperty("--pull", pull.toFixed(3)) });
let rush, calmer;
/** It pushes the crowd back. Less than nothing is the crowd that pushes. */
function push(far, hold = 160) {
  clearTimeout(calmer);
  guard.to({ pull: far, activation: far > 0 ? 1.25 : guard.rest.activation });
  calmer = setTimeout(() => guard.relax(), hold);
}
function knock() {
  if (!calm.matches) flow.animate([{ translate: "1.4% 0" }, { translate: ".5% 0" }, { translate: "0 0" }], { duration: 90, easing: "steps(3, jump-none)" });
}
new IntersectionObserver(([{ isIntersecting, intersectionRatio }], observer) => {
  if (calm.matches || (!rush && isIntersecting)) {  // the page was opened here, so the picture stands
    for (const move of rush ?? []) move.cancel();
    guard.to({ grip: 1 });
    observer.disconnect();
  } else if (!rush) {
    rush = $$("use", crowd).map((cell) => cell.animate([{ translate: `${-cell.dataset.speed * RUSH * 0.06}px 0` }, { translate: "0 0" }], { duration: RUSH, fill: "backwards" }));
    for (const move of rush) move.pause();
    guard.now.grip = guard.goal.grip = 0;
    guard.draw();
  } else if (intersectionRatio >= 0.55) {
    observer.disconnect();
    for (const move of rush) move.play();
    setTimeout(() => {
      push(0.12);
      guard.to({ grip: 1 });
      knock();
      play("thump", { pitch: 0.8, length: 1.4 });
      play("snap");
    }, RUSH);
  }
}, { threshold: [0, 0.55] }).observe(flow);
guard.svg.addEventListener("pointerdown", () => {
  push(0.2);
  knock();
  play("thread", { length: 0.6 });
  play("thump", { pitch: 0.9 }, 0.05);
});
