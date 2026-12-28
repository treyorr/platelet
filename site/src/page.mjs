import { FAR, settle } from "./crowd.mjs";
import { LIBRARIES, NAMES, claims, download, failed, large as joined, limit, mb } from "./data.mjs";
import { UNIT, engrave, grain, rod } from "./engrave.mjs";
import { escape, highlight } from "./highlight.mjs";
import { holding, holdingBack, picture, seated, sitting, tiny } from "./poses.mjs";

const GITHUB = "https://github.com/treyorr/platelet";
const PYPI = "https://pypi.org/project/platelet/";
const TITLE = "Platelet: DataFrames for Python";
// What the button for agents copies.
const PROMPT = `Use Platelet for DataFrames in this project. It is a small, fast Python library with the core of the Polars API.

1. Read https://platelet.dev/llms.txt first. It has the rules, and what to write instead of the Polars calls that Platelet lacks. All of the docs are in https://platelet.dev/llms-full.txt.
2. Install it with: uv add platelet
3. Import it with: import platelet as pl

Use only functions that the docs list.`;
const WHAT = `Filter, join and summarize CSV and Parquet files. The code reads like Polars, the download is ${mb(download.platelet)}, and there is nothing else to install.`;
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

// The hero's three cells are to scale by area. A red cell is a disc. platelet is measured as it sits there, with its arms.
const hero = picture(sitting), [left, top, right, bottom] = hero.box;
const share = (library) => Math.sqrt(download[library] / download.polars);  // the diameter of a disc of this size, for a Polars of 1
const scale = (share("platelet") / 2) / Math.sqrt(hero.area / Math.PI);  // one unit of the drawing, for a Polars of 1
const round = (x) => +x.toFixed(5);
const redCell = (library, options) => {
  const { disc, cuts } = engrave(options);
  return `<svg class="red" style="--w:${round(share(library))}" viewBox="${-UNIT} ${-UNIT} ${2 * UNIT} ${2 * UNIT}" aria-hidden="true"><path d="${disc}"/><path class="cuts" d="${cuts}"/></svg>`;
};
const DRAWN = {
  pandas: redCell("pandas", { seed: 11, lines: 36, steps: 44, tilt: 0.5 }),
  duckdb: redCell("duckdb", { seed: 7, lines: 34, steps: 44, tilt: -0.2 }),
  polars: redCell("polars", { seed: 3, lines: 58, steps: 56 }),
  // Its box is the box of this pose, so that it sits on the floor.
  platelet: `<span class="stand" id="poke" style="--w:${round((right - left) * scale)};--h:${round((bottom - top) * scale)};--x:${round(-(left + 100) * scale)};--y:${round(-(top + 100) * scale)};--k:${round(200 * scale)}">${platelet(hero)}</span>`,
};
const cells = `<div class="cells" data-bytes="${LIBRARIES.map((library) => download[library])}">
      ${LIBRARIES.map((library) => `<div class="${library}">${DRAWN[library]}<p><span class="who">${NAMES[library]}</span> <b>${mb(download[library])}</b></p></div>`).join("\n      ")}
    </div>`;

const command = `<div class="command"><code>uv add platelet</code></div>
      <button type="button" class="agent" data-prompt="${escape(PROMPT)}">${platelet(picture(tiny))}<span>Copy for your agent</span></button>`;

// ---- The ending: a crowd of red cells, all of one drawing, and the platelet that stops them

const RED = (() => { const { disc, cuts } = engrave({ seed: 5, lines: 15, steps: 24, scale: 500, depth: 0.6 }); return `<g id="red"><circle r="535" class="edge"/><path d="${disc}"/><path class="cuts" d="${cuts}"/></g>`; })();
const crowd = `<svg class="crowd" viewBox="${-FAR} -150 ${FAR + 700} 1250"><defs>${RED}</defs>${settle().map(({ x, y, r, turn, speed }) => {
  const far = x < -60 ? ' class="far"' : "";  // a narrow screen shows where the crowd begins
  return `<use href="#red"${far} data-speed="${Math.round(speed)}" transform="translate(${Math.round(x)} ${Math.round(y)})rotate(${Math.round(turn)})scale(${(r / 500).toFixed(3)})"/>`;
}).join("")}</svg>`;
const ending = `<footer>
  <div class="flow" aria-hidden="true">${crowd}${platelet(picture(holdingBack))}</div>
  <div class="last">
    <p class="line">Try it on <br>your data.</p>
    ${command}
    <nav aria-label="Links"><a href="/docs/">Docs</a> <a href="${GITHUB}">GitHub</a> <a href="${PYPI}">PyPI</a></nav>
    <p class="about">macOS and Linux. Written in <a href="https://blood-lang.org">Blood</a>.</p>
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

const race = ({ id, title, task, words, unit, times: n, bars }) => `
  <section class="race" aria-labelledby="${id}" data-unit="${unit}">
    <div class="task"><h3 id="${id}">${title}</h3> <p>${task && `<span>${task}</span>`}</p></div>
    <div class="lanes">${bars.map((bar) => `
      <p class="lane ${fit(bar)}"${bar.share === undefined ? "" : ` style="--v:${round(bar.share)}" data-x="${bar.x.toFixed(3)}"`}><i></i><span class="who">${NAMES[bar.library]}</span> <b>${bar.text}</b></p>`).join("")}
    </div>
    <p class="less">${times(n)} <span class="words">${words} <br>than Polars</span></p>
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
<meta property="og:image:alt" content="A living platelet sits on the name Platelet. DataFrames for Python.">
<meta name="twitter:card" content="summary_large_image">
<style>${css}</style>
<script>document.documentElement.className="js"</script>
</head>
<body>
<header>
  <button type="button" id="sound" aria-pressed="false">Sound</button>
  <nav aria-label="Project"><a href="/docs/">Docs</a> <a href="${GITHUB}">GitHub</a> <a href="${PYPI}">PyPI</a></nav>
</header>
<main>
  <section class="hero">
    <h1>Platelet</h1>
    <div class="intro">
      <p class="lede">DataFrames for Python.</p>
      <p>${WHAT}</p>
    </div>
    <div class="start">
      ${command}
    </div>
    <p class="small">Download size, to scale</p>
    ${cells}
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

  <section class="proof" aria-labelledby="proof">
    <h2 id="proof">Faster, in less memory.</h2>
    <p class="say">22 analytics queries on 60 million sales rows, with ${limit} of memory for each library. pandas ran out in ${failed} of them.</p>
  <div class="races">${claims.map(race).join("\n")}
  </div>
    <p class="more"><a href="/docs/benchmarks/">All benchmarks</a></p>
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

  <section class="pair" aria-labelledby="large">
    <div>
      <h2 id="large">Larger than memory.</h2>
      <p class="say">What doesn’t fit in memory goes to disk. There is nothing to set up.</p>
      <pre class="source"><code>${highlight(large.replace(/^import .*\n+/, "").trimEnd())}</code></pre>
    </div>
    <div>
      <div class="races">${race(joined)}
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

/** The Open Graph image, 1200 by 630: the first scene of the video, with its places and more room around it. The name's ink begins at 0 and is 3421 units wide at a size of 1000. */
export const card = (gloock = "") => {
  const { ink, dots } = picture(seated, {}, { fine: 0.7 }), size = 1792 / 3.423;
  return `<!doctype html>
<html lang="en"><meta charset="utf-8"><style>@font-face { font-family: Gloock; src: url(${gloock}); } body { margin: 0; background: #090807; } svg { display: block; } text { font-family: Gloock; fill: #ece7dc; }</style>
<body><svg width="1200" height="630" viewBox="-98 -28 2116 1111">
<text x="1856" y="${918 + 0.21 * size}" font-size="104" text-anchor="end">DataFrames for Python</text>
<g transform="translate(${seated.x} ${seated.y}) scale(${seated.r / 100})"><path fill="#ece7dc" d="${ink}"/><path fill="#090807" d="${dots}"/></g>
<text x="${64 + 0.002 * size}" y="918" font-size="${size}" stroke="#090807" stroke-width="22" stroke-linejoin="round" paint-order="stroke">Platelet</text>
</svg></body></html>`;
};

/** The tab's icon, and what it does when something is copied. The larger one shows its dots. */
export const icon = ({ held = false, dotted = false } = {}) => {
  const { ink, dots } = picture({ ...tiny, stipple: dotted }, { activation: held ? 1.25 : 0.8, trim: { 3: 0.6, 5: 0.8, 6: 0.65, 10: 0.5 } });
  return `<svg xmlns="http://www.w3.org/2000/svg" viewBox="-32 -32 64 64"><path fill="#c8102e" d="M-32-32h64v64h-64z"/><g transform="translate(2 0) scale(.17)"><path fill="#ece7dc" d="${short(ink)}"/>${dots && `<path fill="#090807" d="${dots}"/>`}</g></svg>`;
};
