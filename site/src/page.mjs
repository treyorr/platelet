import { cell } from "./cell.mjs";
import {
  LIBRARIES, NAMES, cases, download, environment, importMs, losses, mb, mib, ms, pyarrow, table, total, wins, withPandas,
} from "./data.mjs";
import { UNIT, engrave, strokes } from "./engrave.mjs";

export const GITHUB = "https://github.com/treyorr/platelet";
export const PYPI = "https://pypi.org/project/platelet/";
const DOCS = `${GITHUB}/blob/main/docs`;
export const TITLE = "platelet: a small, fast DataFrame library for Python";
export const DESCRIPTION = `A DataFrame library for Python with an engine written in Blood. Faster than Polars in ${wins} of ${total} queries. ${mb(download.platelet)}, no dependencies. Alpha, for macOS on Apple silicon.`;

const escape = (text) => text.replaceAll("&", "&amp;").replaceAll("<", "&lt;").replaceAll(">", "&gt;").replaceAll('"', "&quot;");

// ---- Drawings

const DISC = cell({ activation: 0 }).body;
/** A platelet at rest. The script gives it arms. */
const platelet = (seed, detail = "", more = "") => `<svg class="cell" viewBox="-100 -100 200 200" aria-hidden="true" data-seed="${seed}"${more}><path d="${DISC}"/>${detail}</svg>`;
const stop = (seed) => `<span class="hidden">.</span><span class="stop">${platelet(seed)}</span>`;

// Radii in proportion to the square root of the size, so that the areas are to scale. The platelet's is 1.
const radius = (library) => Math.sqrt(download[library] / download.platelet);
const redCell = (library, options) => {
  const { disc, cuts } = engrave(options);
  return `<svg class="${library}" style="--r:${radius(library).toFixed(4)}" viewBox="${-UNIT} ${-UNIT} ${2 * UNIT} ${2 * UNIT}" aria-hidden="true"><path d="${disc}"/><path class="cuts" d="${cuts}"/></svg>`;
};
export const cells = `<div class="cells">
        ${redCell("pandas", { seed: 11, lines: 36, steps: 44, tilt: 0.5 })}
        ${redCell("polars", { seed: 3, lines: 58, steps: 56 })}
      </div>`;
export const name = `<div class="name"><h1>platelet</h1><span class="stop" id="stop">${platelet(7, `<path class="cuts" transform="scale(.05)" d="${engrave({ dome: true, lines: 24, steps: 30, rim: 0.86, depth: 0.72, bow: 0.12 }).cuts}"/>`)}</span></div>`;

// ---- Benchmarks

const FIVE = [
  ["spike", "Parquet, 10M rows: filter, group by", "median"],
  ["csv", "CSV, 10M rows: group by", "median"],
  ["j5", "Join, 10M x 10M rows", "median"],
  ["sort", "Sort 10M rows", "median"],
  ["scan_mem", "Parquet, 50M rows: peak memory", "peak_rss"],
];
const value = (query, library, field) => cases[query][library]?.[field];
const raw = (field, x) => (field === "median" ? x * 1000 : x / 2 ** 20).toFixed(3);
const five = FIVE.map(([query, title, field], i) => `
        <tr role="row" data-unit="${field === "median" ? "ms" : "MiB"}">
          <th role="rowheader" scope="row"><span class="run">${title}</span></th>
          ${LIBRARIES.map((library) => {
    const x = value(query, library, field);
    const long = x / value(query, "platelet", field) > 12 ? ' data-long' : "";  // on a phone its label goes inside the bar
    const bar = library === "platelet" ? platelet(60 + i, "", ` data-x="${raw(field, x)}"`)  // a disc, one unit wide
      : `<i style="--v:${(x / value(query, "platelet", field)).toFixed(3)}" data-x="${raw(field, x)}"></i>`;
    return `<td role="cell" class="${library}"${long}>${bar}<span class="mark"><span aria-hidden="true">${NAMES[library]}</span> <b>${(field === "median" ? ms : mib)(x)}</b></span></td>`;
  }).join("\n          ")}
        </tr>`).join("");

const all = table.map(({ name: query, title }) => {
  const times = LIBRARIES.map((library) => [library, value(query, library, "median")]).filter(([, x]) => x != null);
  const rule = times.toSorted((a, b) => b[1] - a[1])  // the shortest is drawn last, on top
    .map(([library, x]) => `<i class="${library}" style="--v:${(x / value(query, "platelet", "median")).toFixed(3)}" data-x="${raw("median", x)}"></i>`).join("");
  return `
          <tr role="row" data-unit="ms"${losses.includes(query) ? ' class="lost"' : ""}><th role="rowheader" scope="row"><span class="run">${escape(title)}</span><span class="rule" aria-hidden="true">${rule}</span></th>${LIBRARIES.map((library) => {
    const x = value(query, library, "median");
    return `<td role="cell" class="${library}">${x == null ? '<span class="hidden">no pandas version</span>' : ms(x)}</td>`;
  }).join("")}</tr>`;
}).join("");
const head = (label) => `<thead role="rowgroup"><tr role="row"><th role="columnheader" scope="col">${label}</th>${LIBRARIES.map((library) => `<th role="columnheader" scope="col">${NAMES[library]}</th>`).join("")}</tr></thead>`;

if (losses.length !== 2 || total !== 25) throw new Error("the copy says that Polars wins two of 25");
if (withPandas.length !== 18) throw new Error("the copy says that 18 queries have a pandas version");

// ---- Page

const COMMANDS = [["uv add", "uv add platelet"], ["uv pip", "uv pip install platelet"], ["pip", "pip install platelet"]];

const FEATURES = [
  "Reads only the columns and rows a query needs",
  "Errors at the line that made them",
  "The same answer on any number of threads",
  "Arrow in, Arrow out",
  `No dependencies. Imports in ${importMs("platelet").replace(" ", "&nbsp;")}`,
];

const tile = strokes();
/** The style sheet with the drawing of the bars filled in. */
export const styled = (css) => css.replace("$STROKES", `url("data:image/svg+xml,${encodeURIComponent(`<svg xmlns="http://www.w3.org/2000/svg" width="${tile.width}" height="${tile.height}" preserveAspectRatio="none" viewBox="0 0 ${tile.width} ${tile.height}"><path fill="#090807" d="${tile.d}"/></svg>`).replaceAll("%20", " ").replaceAll("%2F", "/").replaceAll("%3D", "=")}")`);

export const page = ({ css, js, code, output }) => `<!doctype html>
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
<meta property="og:image:alt" content="platelet. Download sizes to scale by area: ${LIBRARIES.map((library) => `${NAMES[library]} ${mb(download[library])}`).join(", ")}.">
<meta name="twitter:card" content="summary_large_image">
<style>${css}</style>
<script>document.documentElement.className="js"</script>
</head>
<body>
<header>
  <nav aria-label="Project"><a href="${GITHUB}">GitHub</a> <a href="${PYPI}">PyPI</a></nav>
  <button type="button" id="sound" aria-pressed="false">sound</button>
</header>
<main>
  <section class="hero">
    <div class="plate">
      ${cells}
      ${name}
      <p class="sizes"><span class="pandas">pandas <b>${mb(download.pandas)}</b></span> <span class="polars">Polars <b>${mb(download.polars)}</b></span> <span class="platelet">platelet <b>${mb(download.platelet)}</b></span></p>
    </div>
    <div class="start">
      <p class="lede">A small, fast DataFrame library for Python. The engine is written in <a href="https://blood-lang.org">Blood</a>, a programming language.</p>
      <p class="lede">Faster than Polars in <a href="#speed">${wins} of ${total} queries</a>.</p>
      <fieldset class="install" data-with="0">
        <legend class="hidden">Install with</legend>
        <div class="switch">
          ${COMMANDS.map(([label], i) => `<label><input type="radio" name="with" value="${i}"${i ? "" : " checked"}>${platelet(20 + i)}${label}</label>`).join("\n          ")}
        </div>
        <div class="command">
          ${COMMANDS.map(([, command]) => `<code>${command}</code>`).join("\n          ")}
        </div>
        <span class="hidden" role="status"></span>
      </fieldset>
      <p class="alpha">Alpha. macOS 15+ on Apple silicon, Python&nbsp;3.10+.</p>
    </div>
    <p class="note" id="note" role="status" data-bytes="${LIBRARIES.map((library) => download[library])}">Downloads, to scale by area. pandas is without pyarrow, ${mb(pyarrow).replace(" ", "&nbsp;")} more.<span class="live"> Poke the platelet.</span></p>
  </section>

  <section class="speed" aria-labelledby="speed">
    <h2 id="speed">Faster in ${wins} of ${total}${stop(31)}</h2>
    <p class="intro">Polars wins the other two. pandas wins none of its ${withPandas.length}.<br>The dot is platelet. Bars are to scale against it.<span class="live"> Press a row to run it.</span></p>
    <table class="five" role="table" aria-label="Five of the ${total} queries">
      ${head("Query")}
      <tbody role="rowgroup">${five}
      </tbody>
    </table>
    <p class="caveat">${environment.machine}. pandas ${environment.pandas}, Polars ${environment.polars} (streaming). Median of 25 warm runs. The memory savings are for queries on files: on data already in memory, platelet often takes more than the others. <a href="${DOCS}/benchmarks.md">Method and caveats</a></p>
    <details>
      <summary>All ${total} queries</summary>
      <table class="all" role="table" aria-label="All ${total} queries">
        ${head("10 million rows")}
        <tbody role="rowgroup">${all}
        </tbody>
      </table>
    </details>
  </section>

  <section class="code" aria-labelledby="code">
    <h2 id="code">The core of the Polars API${stop(32)}</h2>
    <div class="example">
      <pre><code>${escape(code.trimEnd())}</code></pre>
      <pre class="output"><span class="hidden">Output:
</span><samp>${escape(output.trimEnd())}</samp></pre>
      <ul>
        ${FEATURES.map((text) => `<li>${text}.</li>`).join("\n        ")}
      </ul>
    </div>
  </section>

  <section class="not" aria-labelledby="not">
    <h2 id="not">Not yet${stop(33)}</h2>
    <p>Linux, Windows, nested types, cloud storage and spilling to disk. Joins, sorts and large group-bys must fit in memory. Use Polars when they don’t. <a href="${DOCS}/api.md#not-there-yet">All limits</a></p>
  </section>
</main>
<footer>
  <p class="line">It stops the bleeding${stop(34)}</p>
  <nav aria-label="Links"><a href="${GITHUB}">GitHub</a> <a href="${PYPI}">PyPI</a> <a href="${GITHUB}/blob/main/LICENSE">MIT license</a> <a href="https://blood-lang.org">Blood</a></nav>
</footer>
<script>${js}</script>
</body>
</html>
`;

// The Open Graph image: the hero at 1200x630.
export const card = ({ css }) => `<!doctype html>
<html lang="en"><meta charset="utf-8"><style>${css}
body { width: 1200px; height: 630px; overflow: hidden; } .plate { --s: 252px; position: absolute; left: 60px; top: 34px; width: 1080px; }
.card { position: absolute; left: 66px; bottom: 54px; font-size: 27px; line-height: 1.5; }
</style>
<body><div class="plate">${cells}${name}</div><p class="card">A small, fast DataFrame library for Python.<br>Faster than Polars in ${wins} of ${total} queries.</p></body></html>`;

export const icon = (activation) => {
  const { body, arms } = cell({ seed: 12, radius: 15, activation, arms: 8 });  // low and to the right, where a full stop is
  return `<svg xmlns="http://www.w3.org/2000/svg" viewBox="-32 -32 64 64"><path fill="#c8102e" d="M-32-32h64v64h-64z"/><path fill="#ece7dc" transform="translate(8 8)" d="${body}${arms.join("")}"/></svg>`;
};
