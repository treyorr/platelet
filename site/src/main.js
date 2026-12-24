import { cell, random } from "./cell.mjs";
import { Living, animate, calm } from "./living.js";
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

// ---- The stop after the name. It reaches for the pointer. Each poke puts one more download of platelet on Polars' cell.

const stop = press($("#stop"), "Add a platelet");
const hero = new Living($("svg", stop));
const note = $("#note"), legend = note.innerHTML;
const [pandas, polars, platelet] = note.dataset.bytes.split(",").map(Number);
const megabytes = (bytes) => (bytes / 1e6).toFixed(1);
const FULL = Math.floor(polars / platelet), SIDE = Math.sqrt(polars / platelet);
const plate = $(".plate"), field = $(".cells .polars");
const clot = draw("svg", { class: "clot", viewBox: `${-SIDE} ${-SIDE} ${2 * SIDE} ${2 * SIDE}`, style: `--r:${SIDE}` }, $(".cells"));
let stuck = 0, places;

// Where they land: a sunflower's seeds fill a disc evenly. Those around the stop go first.
function layout() {
  const disc = field.getBoundingClientRect(), from = stop.getBoundingClientRect();
  const x = ((from.x + from.width / 2 - disc.x) / disc.width * 2 - 1) * SIDE, y = ((from.y + from.height / 2 - disc.y) / disc.height * 2 - 1) * SIDE;
  const seeds = Array.from({ length: FULL }, (_, i) => {
    const r = Math.sqrt((i + 0.5) / FULL) * (SIDE - 0.42), t = i * 2.39996 + 0.5;
    return [r * Math.cos(t), r * Math.sin(t)];
  });
  const order = ([a, b]) => { const far = Math.hypot(a - x, b - y); return far < 1.1 ? far + 2.2 : far; };  // not first the one that it would hide
  return { x, y, seeds: seeds.sort((a, b) => order(a) - order(b)) };
}

function stick(i) {
  const { x, y, seeds } = places, [cx, cy] = seeds[i];
  const { body, arms } = cell({ seed: 100 + i, radius: 1000, activation: 0.95, arms: 10 }), d = body + arms.join("");
  const group = draw("g", {}, draw("g", { transform: `translate(${cx.toFixed(3)} ${cy.toFixed(3)})` }, clot));
  draw("path", { d, class: "line", transform: "scale(.001)" }, group);
  draw("path", { d, class: "fill", transform: "scale(.001)" }, group);
  if (!calm.matches) group.animate([
    { transform: `translate(${x - cx}px, ${y - cy}px) scale(.8)` }, { transform: "translate(0, 0) scale(1.06)", offset: 0.8 }, { transform: "none" },
  ], { duration: 190, easing: "cubic-bezier(.3, 0, .5, 1)" });
}

const near = matchMedia("(hover: hover)");
let pointer, over = false;
const reach = () => {
  const box = stop.getBoundingClientRect(), x = pointer.x - box.x - box.width / 2, y = pointer.y - box.y - box.height / 2;
  const away = Math.hypot(x, y) - box.width / 2, inside = away < 0;
  if (!inside) hero.toward = Math.atan2(y, x);
  const pull = inside ? 0 : Math.max(0, 1 - away / (box.width * 2.2));
  if (inside && !over) play("thread", { length: 0.5, hover: true });
  if (pull || inside || over || hero.goal.reach) hero.to({ reach: pull && 0.3 + 0.7 * pull, activation: inside ? 0.62 : 0 });
  over = inside;
};
if (near.matches) {
  let seen = true, queued = false;
  new IntersectionObserver(([entry]) => { seen = entry.isIntersecting; }).observe(stop);
  addEventListener("pointermove", (event) => {
    if (!seen || event.pointerType === "touch") return;
    pointer = event;
    if (!queued) { queued = true; requestAnimationFrame(() => { queued = false; reach(); }); }
  }, { passive: true });
  document.documentElement.addEventListener("pointerleave", () => { over = false; hero.to({ reach: 0, activation: 0 }); });
}

stop.addEventListener("click", (event) => {
  const box = stop.getBoundingClientRect();
  if (event.detail && !calm.matches) {  // it flinches away from the finger
    const x = event.clientX - box.x - box.width / 2, y = event.clientY - box.y - box.height / 2, far = Math.hypot(x, y) || 1;
    hero.to({ x: (-x / far) * box.width * 0.07, y: (-y / far) * box.width * 0.07 });
    setTimeout(() => hero.to({ x: 0, y: 0 }), 70);
  }
  hero.startle(over ? 0.62 : 0, 300);
  if (stuck === FULL) {
    stuck = 0;
    for (const old of [...clot.children]) {
      if (calm.matches) old.remove();
      else old.firstChild.animate([{ transform: "none", opacity: 1 }, { transform: "scale(.2)", opacity: 0 }], { duration: 160 + Math.random() * 240, fill: "forwards" }).onfinish = () => old.remove();
    }
    note.innerHTML = legend;
    plate.classList.toggle("clotted", false);
    play("thread", { length: 1.4, pitch: 0.7 });
    return;
  }
  places ??= layout();
  plate.classList.toggle("clotted", true);
  stick(stuck++);
  play("knock", { pitch: 1.25 - stuck * 0.022 }, calm.matches ? 0 : 0.14);
  play("thread", { length: 0.8 });
  const enough = stuck === FULL ? " About one Polars. It holds." : stuck === Math.floor(pandas / platelet) ? " About one pandas." : ` Polars is ${megabytes(polars)}.`;
  note.textContent = `${stuck} ${stuck === 1 ? "platelet" : "platelets"}, ${megabytes(stuck * platelet)} MB.${enough}`;
  if (stuck === FULL) play("thump", { pitch: 0.8, length: 1.4 }, 0.3);
});

// ---- Install

const install = $(".install"), command = $(".command"), spoken = $("[role=status]", install);
const options = $$(".switch label").map((label) => ({ label, input: $("input", label), dot: new Living($("svg", label), { arms: 7 }) }));
const copy = document.createElement("button");
copy.type = "button";
copy.className = "copy";
copy.innerHTML = `<svg class="cell" viewBox="-100 -100 200 200" aria-hidden="true" data-seed="5"><path/></svg><span>copy</span>`;
command.append(copy);
const hand = new Living($("svg", copy), { arms: 9 }), word = $("span", copy);
hand.draw();
const arm = draw("path", {}, draw("svg", { class: "arm", "aria-hidden": "true" }, command));
const code = () => $$("code", command)[install.dataset.with];

function choose(silent) {
  const i = options.findIndex(({ input }) => input.checked);
  letGo(true);
  install.dataset.with = i;
  options.forEach(({ label }, j) => label.classList.toggle("chosen", i === j));
  if (silent) return;
  options[i].dot.startle(0, 180);
  play("relay", { pitch: 1.1 - i * 0.12 });
}

// The arm: from the cell at the right, under the text, up and around its first letter. `t` is how far it has come.
let grip = 0, holding = 0, forget;
function drawArm() {
  if (!grip) return arm.setAttribute("d", "");
  const row = command.getBoundingClientRect(), text = code().getBoundingClientRect(), root = hand.svg.getBoundingClientRect();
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
    code().animate([{ translate: "0" }, { translate: "7px" }, { translate: "5px" }], { duration: 110, easing: "ease-out" });
    code().style.translate = "5px";
  }
  return holding ? grip < 1 : grip > 0;
};
function letGo(now) {
  clearTimeout(forget);
  holding = 0;
  word.textContent = "copy";
  spoken.textContent = "";
  for (const line of $$("code", command)) line.style.translate = "";
  hand.to({ activation: 0 });
  if (now || calm.matches) { grip = 0; drawArm(); } else if (grip) animate(pullArm);
}
copy.addEventListener("click", async () => {
  const text = code().textContent;
  clearTimeout(forget);
  try {
    await navigator.clipboard.writeText(text);
  } catch {
    getSelection().selectAllChildren(code());
    word.textContent = "selected";
    spoken.textContent = "Couldn’t copy. The command is selected.";
    play("tick", { pitch: 0.6 });
    forget = setTimeout(letGo, 2600);
    return;
  }
  word.textContent = "held";
  spoken.textContent = `Copied ${text}`;
  holding = 1;
  hand.to({ activation: 1 });
  if (calm.matches) { grip = 1; drawArm(); } else { grip = 0; animate(pullArm); }
  play("thread", { pitch: 1.1 });
  play("snap", {}, calm.matches ? 0 : 0.165);
  reactOnce();
  forget = setTimeout(letGo, 2400);
});
copy.addEventListener("pointerenter", () => { if (!holding) hand.to({ activation: 0.5 }); });
copy.addEventListener("pointerleave", () => { if (!holding) hand.to({ activation: 0 }); });
install.addEventListener("change", () => choose());
choose(true);

// The tab holds it too. Once.
let reacted = false;
function reactOnce() {
  if (reacted) return;
  reacted = true;
  const icon = $("link[rel=icon]"), rest = icon.href, title = document.title;
  icon.href = "/favicon-held.svg";
  document.title = "held. platelet";
  setTimeout(() => { icon.href = rest; document.title = title; }, 2400);
}

// ---- Benchmarks. A row runs again when it is pressed: all bars at one speed, so the race is true to the numbers.

const SLOW = [100, 10, 1];  // how many times slower than real; the slowest that ends within a race's length
const RACE = 2700, FILL = 2048;  // ms; MiB per second
const pitchOf = (x) => 1.55 - 0.3 * Math.log10(Math.max(1, x));  // 1.5 ms is high, 1,375 ms is low
const marks = new Map($$(".five tbody tr").map((row) => [row, new Living($("svg", row))]));  // platelet's mark is a platelet
let running;

function run(row) {
  running?.();
  const memory = row.dataset.unit === "MiB";
  const lanes = $$("[data-x]", row).map((bar) => ({ bar, x: +bar.dataset.x, name: bar.closest(".pandas, .polars, .platelet").classList[0] }));
  const most = Math.max(...lanes.map(({ x }) => x));
  const slow = memory ? 1000 / FILL : SLOW.find((n) => most * n <= RACE) ?? 1;
  const how = $(".how", row);
  if (how) how.textContent = memory ? "filling at 2 GiB a second" : slow === 1 ? "in real time" : `${slow}x slower than real`;
  row.classList.add("running");
  const start = performance.now(), digits = memory ? 0 : 1;
  const count = (x) => `${x.toLocaleString("en-US", { minimumFractionDigits: digits, maximumFractionDigits: digits })} ${row.dataset.unit}`;
  for (const lane of lanes) {
    lane.end = lane.x * slow;
    lane.text = $("b", lane.bar.parentNode);
    lane.final = lane.text?.textContent;
    const box = lane.bar.getBoundingClientRect();
    if (!calm.matches) {
      lane.moves = [lane.bar.animate([{ transform: "scaleX(0)" }, { transform: "none" }], { duration: lane.end })];
      const mark = lane.text?.parentNode;
      if (mark) lane.text.textContent = count(0);
      if (mark) lane.moves.push(mark.animate([{ transform: `translateX(${-Math.min(box.width, mark.getBoundingClientRect().x - box.x)}px)` }, { transform: "none" }], { duration: lane.end }));
    }
    if (lane.name === "platelet") play("tick", { pitch: pitchOf(lane.x) }, lane.end / 1000);
    else if (lane.name === "polars") play("knock", { pitch: pitchOf(lane.x) * 0.8 }, lane.end / 1000);
    else play("thump", { pitch: pitchOf(lane.x), length: 0.7 + 0.25 * Math.log10(lane.x) }, lane.end / 1000);
  }
  let over = false;
  const finish = () => {
    over = true;
    running = undefined;
    row.classList.remove("running");
    for (const { text, final, moves } of lanes) { if (text) text.textContent = final; for (const move of moves ?? []) move.cancel(); }
  };
  running = finish;
  animate((_, now) => {
    if (over) return false;
    const passed = now - start;
    for (const lane of lanes) {
      const done = passed >= lane.end;
      if (lane.text && !calm.matches) lane.text.textContent = done ? lane.final : count(passed / slow);
      if (done && !lane.done) { lane.done = true; if (lane.name === "platelet") marks.get(row)?.startle(0, 600); }
    }
    if (passed < most * slow) return true;
    finish();
    return false;
  });
}

for (const table of $$("table")) {
  const rows = $$("tbody tr", table), buttons = rows.map((row) => press($(".run", row)));
  const go = (i) => {
    const next = buttons[Math.max(0, Math.min(buttons.length - 1, i))];
    buttons.forEach((button) => { button.tabIndex = button === next ? 0 : -1; });
    next.focus();
  };
  rows.forEach((row, i) => {
    const x = +$(".platelet[data-x], .platelet [data-x]", row).dataset.x;
    if (table.className === "five") buttons[i].insertAdjacentHTML("afterend", `<span class="how" aria-hidden="true"></span>`);
    buttons[i].tabIndex = i ? -1 : 0;
    row.addEventListener("click", () => { if (!String(getSelection())) run(row); });
    const tick = () => play("tick", { pitch: pitchOf(x), hover: true });
    row.addEventListener("pointerenter", (event) => { if (event.pointerType !== "touch") tick(); });
    buttons[i].addEventListener("focus", () => { if (buttons[i].matches(":focus-visible")) tick(); });
  });
  table.addEventListener("keydown", (event) => {
    const i = buttons.indexOf(document.activeElement);
    const to = { ArrowDown: i + 1, ArrowUp: i - 1, Home: 0, End: buttons.length - 1 }[event.key];
    if (i < 0 || to === undefined || event.metaKey || event.ctrlKey || event.altKey) return;
    event.preventDefault();
    go(to);
  });
}
$("details").addEventListener("toggle", (event) => play("relay", { pitch: event.target.open ? 0.8 : 0.7 }));

// ---- Every headline ends in one. It flinches when it is touched.

const stops = $$("h2 .stop svg, .line .stop svg").map((svg) => new Living(svg, { arms: 9 }));
for (const end of stops) end.svg.parentNode.addEventListener("pointerenter", () => { end.startle(0, 260); play("tick", { pitch: 1.2, hover: true }); });

// ---- For people who read consoles: `platelet.collect()`. Every full stop in the text becomes a platelet.

function collect() {
  const next = random(23), walk = document.createTreeWalker($("main"), NodeFilter.SHOW_TEXT), layer = draw("svg", { class: "collected", "aria-hidden": "true" }, document.body);
  let found = 0;
  while (walk.nextNode()) {
    const text = walk.currentNode, parent = text.parentElement;
    if (!parent.closest("p, li") || parent.closest(".hidden, .sizes")) continue;
    for (const { index } of text.data.matchAll(/\.(?=\s|$)/g)) {
      const range = document.createRange();
      range.setStart(text, index);
      range.setEnd(text, index + 1);
      const box = range.getBoundingClientRect();
      if (!box.width) continue;
      const r = box.height * 0.13, { body, arms } = cell({ seed: 200 + found, radius: r * 1.6, activation: 1, arms: 9 });
      const g = draw("g", { transform: `translate(${box.x + scrollX + box.width / 2} ${box.y + scrollY + box.height * 0.72})` }, layer);
      const path = draw("path", { d: body + arms.join("") }, g);
      if (!calm.matches) path.animate([{ transform: "scale(0)" }, { transform: "scale(1.15)", offset: 0.7 }, { transform: "none" }], { duration: 170, delay: next() * 400, fill: "backwards" });
      found++;
    }
  }
  for (const end of [hero, ...stops]) end.to({ activation: 1 });
  play("thread", { length: 1.6 });
  play("thump", {}, 0.25);
  setTimeout(() => {
    for (const end of [hero, ...stops]) end.to({ activation: 0 });
    layer.remove();
  }, 6000);
  return `${found + stops.length + 1} platelets. It holds.`;
}
window.platelet = { collect };
console.log("platelet.collect()");
