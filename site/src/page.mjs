import { FAR, settle } from "./crowd.mjs";
import { NAMES, claims, failed, large as joined, limit } from "./data.mjs";
import { engrave, grain, rod } from "./engrave.mjs";
import { escape, highlight } from "./highlight.mjs";
import { holding, holdingBack, picture, surfing, tiny } from "./poses.mjs";
import { HIGH, LEFT, RIGHT, SCALE, drawWave } from "./wave.mjs";

const GITHUB = "https://github.com/treyorr/platelet";
const PYPI = "https://pypi.org/project/platelet/";
const TITLE = "Platelet: DataFrames for Python";
// What the button for agents copies.
const PROMPT = `Use Platelet for DataFrames in this project. It is a small, fast Python library with the core of the Polars API.

1. Read https://platelet.dev/llms.txt first. It has the rules, and what to write instead of the Polars calls that Platelet lacks. All of the docs are in https://platelet.dev/llms-full.txt.
2. Install it with: uv add platelet
3. Import it with: import platelet as pl

Use only functions that the docs list.`;
const WHAT = "Filter, join and summarize large CSV, Parquet, NDJSON and JSON files. The code reads like Polars, and there is nothing else to install.";
const DESCRIPTION = `DataFrames for Python. ${WHAT}`;

// ---- Cells

/** The same outline in fewer characters: every curve starts from the end of the one before it. */
const short = (path) => path.replace(/M([^Q]+)Q([^Z]+)Z/g, (_, start, curves) => {
  const tenths = (text) => text.split(/[ Q]/).map((n) => Math.round(n * 10)), written = (n) => String(n / 10).replace("0.", ".");
  let [x, y] = tenths(start), d = "";
  const all = tenths(curves);
  for (let i = 0; i < all.length; i += 4) {
    d += all.slice(i, i + 4).map((n, k) => ` ${written(n - (k % 2 ? y : x))}`).join("");
    [x, y] = all.slice(i + 2);
  }
  return `M${start}q${d.trim().replaceAll(" -", "-")}z`;
});
/** A platelet at rest. The script makes it move. */
const platelet = ({ ink, dots }) => `<svg class="cell" viewBox="-100 -100 200 200" aria-hidden="true"><path class="ink" d="${short(ink)}"/><path class="dots" d="${dots}"/></svg>`;

const round = (x) => +x.toFixed(5);

const command = `<div class="command"><code>uv add platelet</code></div>
      <p class="agent">Or <button type="button" data-prompt="${escape(PROMPT)}">copy a prompt for coding agents</button></p>`;

// ---- The ending: a crowd of red cells, all of one drawing, and the platelet that stops them

const RED = (() => { const { disc, cuts } = engrave({ seed: 5, lines: 15, steps: 24, scale: 500, depth: 0.6 }); return `<g id="red"><circle r="535" class="edge"/><path d="${disc}"/><path class="cuts" d="${cuts}"/></g>`; })();
const crowd = `<svg class="crowd" viewBox="${-FAR} -150 ${FAR + 700} 1250">${settle().map(({ x, y, r, turn, speed }) => {
  const far = x < -60 ? ' class="far"' : "";  // a narrow screen shows where the crowd begins
  return `<use href="#red"${far} data-speed="${Math.round(speed)}" transform="translate(${Math.round(x)} ${Math.round(y)})rotate(${Math.round(turn)})scale(${(r / 500).toFixed(3)})"/>`;
}).join("")}</svg>`;
// ---- The hero: the platelet rides a wave of red cells. In layers, because the script moves the rider and the water before it.

const sea = (inside, name = "") => `<svg class="sea${name}" viewBox="${LEFT} 0 ${RIGHT - LEFT} ${HIGH}"><g transform="scale(${1 / SCALE})">${inside}</g></svg>`;
const BOARD = "M-300 6Q-230-16 0-16Q190-16 262-6Q276 0 262 8Q190 18 0 18Q-210 18-300 6Z";
const water = (() => {
  const { body, cuts, swell, swells, foam } = drawWave();
  const cells = foam.map(({ x, y, r, turn }) => `<use href="#red" transform="translate(${Math.round(x * SCALE)} ${Math.round(y * SCALE)})rotate(${Math.round(turn)})scale(${+(r * SCALE / 500).toFixed(3)})"/>`).join("");
  return { back: `<path d="${body}"/><path class="cuts" d="${cuts}"/>${cells}`, front: `<path class="swell" d="${swell}"/><path class="cuts" d="${swells}"/>` };
})();
const scene = `<div class="scene" aria-hidden="true">
      ${sea(water.back)}
      <div class="rider"><svg class="board" viewBox="-300 -300 600 600"><path transform="rotate(-17)" d="${BOARD}"/></svg>${platelet(picture(surfing))}</div>
      ${sea(water.front, " front")}
    </div>`;

const ending = `<footer>
  <div class="flow" aria-hidden="true">${crowd}${platelet(picture(holdingBack))}</div>
  <div class="last">
    <p class="line">Try it on <br>your data.</p>
    ${command}
    <nav aria-label="Links"><a href="/docs/">Docs</a> <a href="${GITHUB}">GitHub</a> <a href="${PYPI}">PyPI</a></nav>
    <p class="about">macOS, Linux and Windows. Written in <a href="https://blood-lang.org">Blood</a>.</p>
  </div>
</footer>`;

// ---- Benchmarks

// Gloock's x has a hairline that is lost at this size. This is the video's: the same letter with more ink, on 1000 units, its foot at 0.
const X = "M-5 0V-10Q8 -12 24 -28Q44 -52 73 -93L181 -242Q176 -250 161 -276Q146 -302 130 -327Q114 -353 97.5 -380Q81 -407 64 -436Q43 -469 29 -482.5Q15 -496 -5 -498V-508H255V-498Q223 -496 220.5 -470Q218 -444 237 -412Q252 -386 266 -362Q280 -338 294 -315L361 -409Q386 -444 382.5 -470Q379 -496 349 -498V-508H494V-498Q472 -495 457 -481Q434 -455 406 -415L312 -285Q336 -243 371 -185.5Q406 -128 447 -61Q464 -34 476.5 -23Q489 -12 508 -10V0H248V-10Q279 -12 284 -36Q289 -60 267 -97Q250 -128 233 -156.5Q216 -185 199 -213L111 -89Q88 -57 96.5 -34.5Q105 -12 140 -10V0Z";
const times = (n) => `<span class="times">${n}<svg viewBox="-5 -508 513 508" aria-hidden="true"><path d="${X}"/></svg><span class="hidden">x</span></span>`;

// What fits into a bar, in ninetieths of its longest one, on the smallest screen. A name that doesn't fit stands behind its bar, and so may the number alone. The cuts keep away from a text that comes close.
const PAD = 3, NAME = 10, DIGIT = 2.85, CUTS = 10, EMS = { pandas: 3.15, duckdb: 3.3, polars: 2.67, platelet: 3.2 };
const fit = ({ library, text, share: part }) => {
  if (part === undefined) return "theirs none";
  const long = 90 * part, name = PAD + EMS[library] * NAME, all = name + PAD + text.length * DIGIT;
  if (library === "platelet") return long < name + PAD ? "ours" : long < all + PAD ? "ours in half" : "ours in";
  if (long < name) return "theirs out";
  const half = long < all + PAD;  // only its name fits
  return ["theirs", half && "half", long - CUTS < (half ? name : all) && "plain"].filter(Boolean).join(" ");
};

const race = ({ id, task, words, unit, times: n, bars }, tag) => `
  <section class="race" aria-labelledby="${id}" data-unit="${unit}">
    <${tag} class="less" id="${id}">${times(n)} <span class="words">${words} <br>than Polars</span></${tag}>
    <div class="task"><p id="${id}-task">${task}</p></div>
    <div class="lanes">${bars.toReversed().map((bar) => `
      <p class="lane ${fit(bar)}"${bar.share === undefined ? "" : ` style="--v:${round(bar.share)}" data-x="${bar.x.toFixed(3)}"`}><i></i><span class="who">${NAMES[bar.library]}</span> <b>${bar.text}</b></p>`).join("")}
    </div>
  </section>`;

// ---- Page

/** A row of the table that the contract divides. Rejected ones move aside, and then there is room for the reason. Their values are the text of the file. */
const row = ([id, item, price, errors]) => `<li${errors ? ' class="bad"' : ""}><span class="row"><span>${id}</span> <span>${item}</span> <span>${escape(typeof price === "number" ? price.toFixed(2) : price)}</span></span>${errors ? ` <span class="why">${escape(errors)}</span>` : ""}</li>`;

const image = ({ d, width, height }, paint) => `url("data:image/svg+xml,${encodeURIComponent(`<svg xmlns="http://www.w3.org/2000/svg" width="${width}" height="${height}" viewBox="0 0 ${width} ${height}"><path ${paint} d="${d}"/></svg>`).replaceAll("%20", " ").replaceAll("%2F", "/").replaceAll("%3D", "=")}")`;
/** The style sheet with the drawings of the bars filled in. */
export const styled = (css) => css
  .replace("$RODS", image(rod({ width: 432, clean: 372, seed: 6 }), 'fill="#090807"'))
  .replace("$ROD", image(rod({ width: 666, clean: 270 }), 'fill="#090807"'))
  .replace("$GRAIN", image(grain(), 'fill="none" stroke="#090807" stroke-width="1.7" stroke-linecap="round"'));

export const page = ({ css, js, code, output, contract, rows, large }) => `<!doctype html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>${TITLE}</title>
<meta name="description" content="${DESCRIPTION}">
<link rel="canonical" href="https://platelet.dev">
<meta name="theme-color" content="#090807">
<link rel="icon" href="/favicon.svg" type="image/svg+xml">
<link rel="apple-touch-icon" href="/apple-touch-icon.png">
<link rel="preload" href="/fonts/gloock.woff2" as="font" type="font/woff2" crossorigin>
<link rel="preload" href="/fonts/commit-mono.woff2" as="font" type="font/woff2" crossorigin>
<meta property="og:type" content="website">
<meta property="og:url" content="https://platelet.dev">
<meta property="og:title" content="${TITLE}">
<meta property="og:description" content="${DESCRIPTION}">
<meta property="og:image" content="https://platelet.dev/og.png">
<meta property="og:image:width" content="1200">
<meta property="og:image:height" content="630">
<meta property="og:image:alt" content="Platelet: DataFrames for Python. A living platelet surfs a huge wave of red cells.">
<meta name="twitter:card" content="summary_large_image">
<style>${css}</style>
<script>document.documentElement.className="js"</script>
</head>
<body>
<svg class="hidden" aria-hidden="true"><defs>${RED}</defs></svg>
<header>
  <nav aria-label="Project"><a href="/docs/">Docs</a> <a href="${GITHUB}">GitHub</a> <a href="${PYPI}">PyPI</a></nav>
  <button type="button" id="sound" aria-pressed="false">Sound</button>
</header>
<main>
  <section class="hero">
    ${scene}
    <h1>Platelet</h1>
    <p class="lede">DataFrames for Python.</p>
    <div class="start">
      ${command}
    </div>
  </section>

  <section class="proof" aria-label="Benchmarks">
    <div class="races">${claims.map((claim) => race(claim, "h2")).join("\n")}
    </div>
    <p class="say"><strong>22 analytics queries on 60 million sales rows, on an Apple M4.</strong> Each library had ${limit} of memory, and pandas ran out in ${failed} of them. <a href="/docs/benchmarks/">All benchmarks</a></p>
  </section>

  <section class="pair" aria-labelledby="code">
    <div>
      <h2 id="code">Reads like Polars.</h2>
      <p class="say">Total distance per city, for trips over 3 km.</p>
      <pre class="source"><code>${highlight(code.trimEnd())}</code></pre>
    </div>
    <div class="slip">
      <pre class="paper"><span class="hidden">Output:
</span><samp>${escape(output.trimEnd())}</samp></pre>
      <span class="holder">${platelet(picture(holding))}</span>
    </div>
  </section>

  <section class="pair contract" aria-labelledby="contract">
    <div>
      <h2 id="contract">Stops bad rows.</h2>
      <p class="say">Say what a table should look like. Rows that don’t fit are set aside, with the reason.</p>
      <pre class="source"><code>${highlight(contract.replace(/^import .*\n+/, "").trimEnd())}</code></pre>
    </div>
    <div>
    <ol class="rows">
      ${rows.map(row).join("\n      ")}
    </ol>
    <p class="more"><a href="/docs/contracts/">How data contracts work</a></p>
    </div>
  </section>

  <section class="pair large" aria-labelledby="large">
    <div>
      <h2 id="large">Larger than memory.</h2>
      <p class="say">What doesn’t fit in memory goes to disk. There is nothing to set up.</p>
      <pre class="source"><code>${highlight(large.replace(/^import .*\n+/, "").trimEnd())}</code></pre>
    </div>
    <div>
      <div class="races">${race(joined, "h3")}
      </div>
      <p class="more"><a href="/docs/#larger-than-memory">How it works</a></p>
    </div>
  </section>
</main>
${ending}
<script>${js}</script>
</body>
</html>
`;

/** The Open Graph image, 1200 by 630: the hero, cut to the wave and the name. On the units of the wave. The name's ink is 3421 units wide at a size of 1000. */
export const card = (gloock = "") => {
  const { ink, dots } = picture(surfing, {}, { fine: 0.7 }), size = 740 / 3.421, bone = 'fill="#ece7dc" stroke="#090807" stroke-width="9" stroke-linejoin="round" paint-order="stroke"';
  return `<!doctype html>
<html lang="en"><meta charset="utf-8"><style>@font-face { font-family: Gloock; src: url(${gloock}); } body { margin: 0; background: #090807; } svg { display: block; } text { font-family: Gloock; fill: #ece7dc; letter-spacing: -0.025em; } .cuts, .edge { fill: #090807; }</style>
<body><svg width="1200" height="630" viewBox="30 -26 1700 892.5" fill="#c8102e"><defs>${RED}</defs>
<g transform="scale(${1 / SCALE})">${water.back}</g>
<path transform="translate(1262 632)rotate(-17)" d="${BOARD}" ${bone}/>
<g transform="translate(1262 470)scale(1.08)"><path d="${ink}" ${bone}/><path fill="#090807" d="${dots}"/></g>
<g transform="scale(${1 / SCALE})" stroke-width="20" paint-order="stroke">${water.front.replace('class="swell"', 'stroke="#090807"')}</g>
<text x="117" y="372" font-size="${size.toFixed(1)}">Platelet</text>
<text x="122" y="466" font-size="67">DataFrames for Python.</text>
</svg></body></html>`;
};

/** The tab's icon, and what it does when something is copied. The larger one shows its dots. */
export const icon = ({ held = false, dotted = false } = {}) => {
  const { ink, dots } = picture({ ...tiny, stipple: dotted }, { activation: held ? 1.25 : 0.8, trim: { 3: 0.6, 5: 0.8, 6: 0.65, 10: 0.5 } });
  return `<svg xmlns="http://www.w3.org/2000/svg" viewBox="-32 -32 64 64"><path fill="#c8102e" d="M-32-32h64v64h-64z"/><g transform="translate(2 0) scale(.17)"><path fill="#ece7dc" d="${short(ink)}"/>${dots && `<path fill="#090807" d="${dots}"/>`}</g></svg>`;
};
