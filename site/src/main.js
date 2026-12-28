import { Living, animate, calm } from "./motion.js";
import { holding, holdingBack, picture, sitting, stuck, tiny } from "./poses.mjs";
import { isOn, play, toggle } from "./sound.js";

const $ = (selector, from = document) => from.querySelector(selector);
const $$ = (selector, from = document) => [...from.querySelectorAll(selector)];
const NS = "http://www.w3.org/2000/svg";
const draw = (tag, attributes, parent) => {
  const node = document.createElementNS(NS, tag);
  for (const key in attributes) node.setAttribute(key, attributes[key]);
  return parent.appendChild(node);
};
/** Turns a piece of text into a button that looks the same. Without the script it stays text. */
const press = (node, label) => {
  const button = document.createElement("button");
  button.type = "button";
  button.append(...node.childNodes);
  for (const { name, value } of node.attributes) button.setAttribute(name, value);
  if (label) button.setAttribute("aria-label", label);
  node.replaceWith(button);
  return button;
};

// ---- Sound

const sound = $("#sound");
sound.setAttribute("aria-pressed", isOn());
sound.addEventListener("click", () => {
  toggle();
  sound.setAttribute("aria-pressed", isOn());
  play("relay");
});

// ---- The hero's platelet. It reaches for the pointer. Each poke throws one more download of platelet at Polars' cell, until that is full.

const stand = press($("#poke"), "Poke the platelet"), hero = new Living($("svg", stand), sitting, { alive: true, stirs: wave });
const [, , polars, platelet] = $(".cells").dataset.bytes.split(",").map(Number);
const FULL = Math.floor(polars / platelet), AREA = picture(sitting).area, SIDE = 100 / stand.style.getPropertyValue("--k");  // the radius of Polars' cell, in the units of the platelet
const clot = draw("svg", { class: "clot", viewBox: `${-SIDE} ${-SIDE} ${2 * SIDE} ${2 * SIDE}`, "aria-hidden": "true" }, $(".cells .polars"));
const tally = document.createElement("span");
tally.className = "poked";
tally.setAttribute("role", "status");
tally.textContent = "Poke it";
stand.after(tally);
let thrown = 0;

// Where they land: a sunflower's seeds fill a disc evenly. The side of the platelet goes first.
function layout() {
  const disc = $(".cells .polars .red").getBoundingClientRect(), from = hero.svg.getBoundingClientRect();
  const x = ((from.x + from.width / 2 - disc.x) / disc.width * 2 - 1) * SIDE, y = ((from.y + from.height / 2 - disc.y) / disc.height * 2 - 1) * SIDE;
  const seeds = Array.from({ length: FULL }, (_, i) => {
    const r = Math.sqrt((i + 0.5) / FULL) * (SIDE - 80), t = i * 2.39996 + 0.5;
    return [r * Math.cos(t), r * Math.sin(t)];
  });
  return { x, y, seeds: seeds.sort((a, b) => Math.hypot(a[0] - x, a[1] - y) - Math.hypot(b[0] - x, b[1] - y)) };
}

function throwOne(i) {
  const { x, y, seeds } = layout(), [cx, cy] = seeds[i];
  const { ink, dots, area } = picture(stuck(i * 2.4 + 1));  // the area is the same as that of the one that sits
  const group = draw("g", {}, draw("g", { transform: `translate(${cx.toFixed(1)} ${cy.toFixed(1)}) scale(${Math.sqrt(AREA / area).toFixed(4)})` }, clot));
  draw("path", { d: ink, class: "ink" }, group);
  draw("path", { d: dots, class: "dots" }, group);
  if (!calm.matches) group.animate([
    { transform: `translate(${x - cx}px, ${y - cy}px) rotate(-80deg) scale(.8)` }, { transform: "scale(1.08)", offset: 0.85 }, { transform: "none" },
  ], { duration: 240, easing: "cubic-bezier(.3, 0, .6, 1)" });
}
function takeBack() {
  const { x, y } = layout();
  [...clot.children].reverse().forEach((old, i) => {
    if (calm.matches) return old.remove();
    const { e, f } = old.transform.baseVal[0].matrix;
    old.firstChild.animate([{ transform: "none" }, { transform: `translate(${x - e}px, ${y - f}px) scale(.5)` }],
      { duration: 200, delay: i * 14, easing: "cubic-bezier(.5, 0, .9, .6)", fill: "forwards" }).onfinish = () => old.remove();
  });
}

let pointer, over = false;
const reach = () => {
  const box = stand.getBoundingClientRect(), x = pointer.x - box.x - box.width / 2, y = pointer.y - box.y - box.height / 2;
  const away = Math.hypot(x, y) - box.width / 2, inside = away < 0;
  if (!inside) hero.toward = Math.atan2(y, x);
  const pull = inside ? 0 : Math.max(0, 1 - away / (box.width * 2));
  if (inside && !over) play("thread", { length: 0.5, hover: true });
  if (pull || inside || over || hero.goal.reach) hero.to({ reach: pull && 0.3 + 0.7 * pull, activation: inside ? 1.12 : hero.rest.activation });
  over = inside;
};
if (matchMedia("(hover: hover)").matches) {
  let queued = false;
  addEventListener("pointermove", (event) => {
    if (!hero.awake || event.pointerType === "touch") return;
    pointer = event;
    if (!queued) { queued = true; requestAnimationFrame(() => { queued = false; reach(); }); }
  }, { passive: true });
  document.documentElement.addEventListener("pointerleave", () => { over = false; hero.relax(); });
}
/** Until somebody touches it, it waves when it stirs. */
function wave() {
  if (thrown || hero.goal.reach || over) return;
  hero.toward = -1.05;
  [0.95, 0.35, 0.95, 0.35, 0.95, 0].forEach((far, i) => setTimeout(() => { if (!over) hero.to({ reach: far }); }, i * 170));
}

stand.addEventListener("click", (event) => {
  const box = stand.getBoundingClientRect();
  if (event.detail && !calm.matches) {  // it jumps, away from the finger
    const x = event.clientX - box.x - box.width / 2, y = event.clientY - box.y - box.height / 2, far = Math.hypot(x, y) || 1;
    hero.to({ x: (-x / far) * box.width * 0.07, y: -box.height * 0.16 });
    setTimeout(() => hero.to({ x: 0, y: 0 }), 330);
  }
  hero.startle(300);
  if (thrown === FULL) {
    thrown = 0;
    takeBack();
    tally.textContent = "Poke it";
    tally.classList.remove("stuck");
    play("thread", { length: 1.4, pitch: 0.7 });
    return;
  }
  throwOne(thrown++);
  play("knock", { pitch: 1.25 - thrown * 0.022 }, calm.matches ? 0 : 0.19);
  play("thread", { length: 0.8 });
  tally.textContent = thrown === FULL ? `${thrown} fit in Polars` : `${thrown} x ${(platelet / 1e6).toFixed(1)}\u00a0MB`;
  tally.classList.add("stuck");
  if (thrown === FULL) play("thump", { pitch: 0.8, length: 1.4 }, 0.3);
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

// The prompt for agents. Its cell holds on to it as well.
for (const button of $$(".agent")) {
  const word = $("span", button), hand = new Living($("svg", button), tiny), rest = word.textContent;
  const spoken = document.createElement("span");
  spoken.className = "hidden";
  spoken.setAttribute("role", "status");
  button.after(spoken);
  let forget;
  button.addEventListener("click", async () => {
    clearTimeout(forget);
    try {
      await navigator.clipboard.writeText(button.dataset.prompt);
      word.textContent = "Copied for your agent";
      hand.to({ activation: 1.25 });
      play("thread", { pitch: 1.1 });
      play("snap", {}, calm.matches ? 0 : 0.165);
      reactOnce();
    } catch {
      word.textContent = "Couldn\u2019t copy. See /llms.txt";
      play("tick", { pitch: 0.6 });
    }
    spoken.textContent = word.textContent;
    forget = setTimeout(() => { word.textContent = rest; spoken.textContent = ""; hand.relax(); }, 2600);
  });
  button.addEventListener("pointerenter", () => hand.to({ activation: 1.1 }));
  button.addEventListener("pointerleave", () => hand.relax());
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
    const { lane, x } = one, ours = lane.classList.contains("ours"), bar = $("i", lane), duration = x * slow;
    one.end = duration;
    if (!calm.matches) {
      one.moves = [bar.animate([{ clipPath: "inset(0 100% 0 0)" }, { clipPath: "inset(0)" }], { duration })];
      if (lane.matches(".ours:not(.in), .out")) for (const word of [$(".who", lane), one.text]) one.moves.push(word.animate([{ transform: `translateX(${-bar.offsetWidth}px)` }, { transform: "none" }], { duration }));
    }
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
  const button = document.createElement("button");
  button.type = "button";
  button.className = "run";
  button.textContent = "Run it";
  button.setAttribute("aria-describedby", $("h3", section).id);
  $(".task", section).append(button);
  button.addEventListener("click", () => run(section, button));
  $(".lanes", section).addEventListener("click", () => { if (!String(getSelection())) run(section, button); });  // not when somebody selects a number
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
