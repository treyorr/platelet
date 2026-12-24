import {
  LIBRARIES, NAMES, cases, columns, download, environment, extraMemory, importMs, losses, mb, mib, ms, pyarrow, table, total, vsPolars, wins, withPandas,
} from "./data.mjs";

export const GITHUB = "https://github.com/treyorr/platelet";
export const PYPI = "https://pypi.org/project/platelet/";
export const TITLE = "platelet: a small, fast DataFrame library for Python";
export const DESCRIPTION = `A DataFrame library for Python with an engine written in Blood. Faster than Polars in ${wins} of ${total} queries. ${mb(download.platelet)}, no dependencies. Alpha, for macOS on Apple silicon.`;

const escape = (text) => text.replaceAll("&", "&amp;").replaceAll("<", "&lt;").replaceAll(">", "&gt;").replaceAll('"', "&quot;");

const biggest = Math.max(...Object.values(download));
export const discs = LIBRARIES.map((library) =>
  `<div><i class="${library}" style="--d:${Math.sqrt(download[library] / biggest).toFixed(4)}"></i><span>${NAMES[library]} <b>${mb(download[library])}</b></span></div>`,
).join("\n      ");

function bars(name, id, measures, headed) {
  const most = measures.map(([, field]) => Math.max(...LIBRARIES.map((library) => cases[name][library][field])));
  const rows = LIBRARIES.map((library) => {
    const tds = measures.map(([, field, format], i) => {
      const value = cases[name][library][field];
      return `<td><span class="bar"><i class="${library}" style="--v:${(value / most[i]).toFixed(4)}"></i>${format(value)}</span></td>`;
    });
    return `<tr><th scope="row">${NAMES[library]}</th>${tds.join("")}</tr>`;
  });
  const head = `<tr><th><span class="hidden">Library</span></th>${measures.map(([label]) => `<th scope="col">${label}</th>`).join("")}</tr>`;
  return `<table class="bars" aria-labelledby="${id}"><colgroup><col>${"<col>".repeat(measures.length)}</colgroup><thead${headed ? "" : ' class="hidden"'}>${head}</thead><tbody>${rows.join("")}</tbody></table>`;
}

const query = (name, title, detail, measures, headed = false) => `
      <div class="query">
        <div><h3 id="${name}">${title}</h3><p>${detail}</p></div>
        ${bars(name, name, measures, headed)}
      </div>`;

const TIME = ["Time", "median", ms];
const MEMORY = ["Peak memory", "peak_rss", mib];

const full = `<table class="all">
        <thead><tr>${columns.map((column) => `<th scope="col">${column}</th>`).join("")}</tr></thead>
        <tbody>
          ${table.map(({ row }) => `<tr><th scope="row">${escape(row[0])}</th>${row.slice(1).map((cell) => `<td>${cell || '<span class="hidden">no pandas version</span>'}</td>`).join("")}</tr>`).join("\n          ")}
        </tbody>
      </table>`;

const LOST = { q9: "r squared by two strings", q10: "sum and count by all six keys" };
const lost = losses.map((name) => {
  if (!LOST[name]) throw new Error(`Polars now wins ${name}: describe it in LOST`);
  return `${LOST[name]} (${name}, ${vsPolars(name)})`;
}).join(", and ");
if (losses.length !== 2 || total !== 25) throw new Error("the copy says that Polars wins two of 25");

const COMMANDS = [["uv", "uv add", "uv add platelet"], ["uv-pip", "uv pip", "uv pip install platelet"], ["pip", "pip", "pip install platelet"]];

const FEATURES = [
  ["Reads only what it needs", "Files are read in pieces, and only the columns and row groups that a query needs."],
  ["One kind of frame", "A frame is a plan until its data is needed: by <code>collect()</code>, by writing a file, or by another library."],
  ["Errors where you made them", "Types are checked when you call a method, so the traceback points at your line and the message suggests a fix."],
  ["Arrow in and out", "It takes tables from pyarrow and Polars, and any library that reads Arrow streams can take a frame."],
  ["The same answer every time", "Row order and float sums don’t depend on the number of threads."],
  ["Nothing else to install", `${mb(download.platelet)} to download, no dependencies. <code>import</code> takes ${importMs("platelet")} on top of starting Python.`],
];

export const page = ({ css, js, code, output }) => `<!doctype html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>${TITLE}</title>
<meta name="description" content="${DESCRIPTION}">
<link rel="canonical" href="https://platelet.dev">
<meta name="theme-color" content="#0b0b0a">
<link rel="icon" href="/favicon.svg" type="image/svg+xml">
<link rel="apple-touch-icon" href="/apple-touch-icon.png">
<link rel="preload" href="/fonts/schibsted-grotesk.woff2" as="font" type="font/woff2" crossorigin>
<link rel="preload" href="/fonts/commit-mono.woff2" as="font" type="font/woff2" crossorigin>
<meta property="og:type" content="website">
<meta property="og:url" content="https://platelet.dev">
<meta property="og:title" content="${TITLE}">
<meta property="og:description" content="${DESCRIPTION}">
<meta property="og:image" content="https://platelet.dev/og.png">
<meta property="og:image:width" content="1200">
<meta property="og:image:height" content="630">
<meta property="og:image:alt" content="platelet. Download sizes as discs to scale: ${LIBRARIES.map((library) => `${NAMES[library]} ${mb(download[library])}`).join(", ")}.">
<meta name="twitter:card" content="summary_large_image">
<style>${css}</style>
</head>
<body>
<main>
  <section class="hero">
    <div>
      <h1>platelet</h1>
      <p class="lede">A small, fast DataFrame library for Python, with an engine written in Blood.</p>
      <fieldset class="install">
        <legend class="hidden">Install with</legend>
        <div class="switch">
          ${COMMANDS.map(([value, label], i) => `<label><input type="radio" name="installer" value="${value}"${i ? "" : " checked"}>${label}</label>`).join("\n          ")}
        </div>
        <div class="command">
          ${COMMANDS.map(([value, , command]) => `<code data-for="${value}">${command}</code>`).join("\n          ")}
          <button type="button" hidden>Copy</button>
        </div>
        <span class="hidden" role="status"></span>
      </fieldset>
      <p class="links"><a href="${GITHUB}">GitHub</a> <a href="${PYPI}">PyPI</a></p>
      <p class="status">Alpha. For macOS 15 or later on Apple silicon.</p>
    </div>
    <figure class="discs">
      ${discs}
      <figcaption>Download size, drawn to scale by area.<br>pandas is counted with NumPy, without pyarrow (${mb(pyarrow).replace(" ", "&nbsp;")}&nbsp;more).</figcaption>
    </figure>
  </section>

  <section aria-labelledby="speed">
    <h2 id="speed">Faster than Polars in ${wins} of ${total} queries</h2>
    <p class="intro">It is faster than pandas in all ${withPandas.length} queries that have a pandas version. Polars wins two: ${lost}.</p>
    <div class="files">${query("spike", "Parquet, 10 million rows", "Filter, group by 1,000 integers", [TIME, MEMORY], true)}${query("scan_mem", "Parquet, 50 million rows", "All columns, group by", [TIME, MEMORY])}${query("csv", "CSV, 10 million rows", "Group by 1,000 integers", [TIME, MEMORY])}
    </div>
    <div class="memory">${query("q1", "Group by", "Sum by 100 strings, in memory", [TIME])}${query("j5", "Join", "Two tables of 10 million rows, in memory", [TIME])}${query("sort", "Sort", "10 million rows by a float, in memory", [TIME])}
    </div>
    <p class="method">${environment.machine}. pandas ${environment.pandas}, and Polars ${environment.polars} with its streaming engine. Median of 25 warm runs. Each chart has its own scale. On data that is already in memory, grouping and sorting takes platelet up to ${extraMemory("polars")}% more memory than Polars, and up to ${extraMemory("pandas")}% more than pandas. <a href="${GITHUB}#compared-with-pandas-and-polars">Method and caveats</a></p>
    <details>
      <summary>All ${total} queries</summary>
      <div class="scroll" role="region" aria-label="All ${total} queries" tabindex="0">
      ${full}
      </div>
    </details>
  </section>

  <section aria-labelledby="example">
    <h2 id="example">What it looks like</h2>
    <p class="intro">It has the parts of the Polars API that analytical queries are made of.</p>
    <div class="example">
      <pre><code>${escape(code.trimEnd())}</code></pre>
      <pre><span class="hidden">Output:
</span><samp>${escape(output.trimEnd())}</samp></pre>
    </div>
    <div class="features">
      ${FEATURES.map(([title, text]) => `<div><h3>${title}</h3><p>${text}</p></div>`).join("\n      ")}
    </div>
  </section>

  <section class="not" aria-labelledby="not">
    <h2 id="not">Not there yet</h2>
    <ul>
      <li>It is an alpha, and it runs only on macOS with Apple silicon. No Linux or Windows yet.</li>
      <li>Nothing spills to disk yet. Joins, sorts and large group-bys hold their rows in memory. When the data is larger than memory, use Polars for those.</li>
      <li>No lists, structs, decimals or cloud storage. <a href="${GITHUB}#not-there-yet">The whole list</a></li>
    </ul>
  </section>
</main>
<footer>
  <a href="${GITHUB}">GitHub</a>
  <a href="${PYPI}">PyPI</a>
  <a href="${GITHUB}/blob/main/LICENSE">MIT license</a>
  <a href="https://blood-lang.org">Written in Blood</a>
</footer>
<script>${js}</script>
</body>
</html>
`;

// The Open Graph image: the hero at 1200x630.
export const card = ({ css }) => `<!doctype html>
<html lang="en"><meta charset="utf-8"><style>${css}
body { width: 1200px; height: 630px; padding: 72px; display: grid; grid-template-columns: 1fr auto; gap: 40px; align-items: end; align-content: center; }
h1 { font-size: 8rem; } .lede { font-size: 2rem; max-width: 14em; } .claim { margin-top: 40px; font-size: 1.5rem; color: var(--muted); }
.discs { --unit: 280px; } .discs span, .discs b { font-size: 1.375rem; } figcaption { font-size: 1.375rem; text-align: center; }
</style>
<body><div><h1>platelet</h1><p class="lede">A small, fast DataFrame library for Python</p><p class="claim">Faster than Polars in ${wins} of ${total} queries</p></div>
<figure class="discs">${discs}<figcaption>Download size</figcaption></figure></body></html>`;
