// Every number on the site comes from here: ../bench/results.json and ../bench/pdsh-sf10.json, formatted as ../docs/benchmarks.md formats them.
import { readFileSync } from "node:fs";

const read = (path) => readFileSync(new URL(path, import.meta.url), "utf8");
const results = JSON.parse(read("../../bench/results.json"));
const published = read("../../docs/benchmarks.md");
const pdsh = Object.values(JSON.parse(read("../../bench/pdsh-sf10.json")).queries);

export const LIBRARIES = ["pandas", "duckdb", "polars", "platelet"];
export const NAMES = { pandas: "pandas", duckdb: "DuckDB", polars: "Polars", platelet: "Platelet" };

// halfEven, as in Python.
const number = (value, digits) =>
  value.toLocaleString("en-US", { minimumFractionDigits: digits, maximumFractionDigits: digits, roundingMode: "halfEven" });
export const mb = (bytes) => `${number(bytes / 1e6, 1)} MB`;
const each = (make, libraries = LIBRARIES) => Object.fromEntries(libraries.map((library) => [library, make(library)]));
const sum = (values) => values.reduce((a, b) => a + b, 0);

/** The build stops if a number differs from the one in docs/benchmarks.md. A row is found by its first cell, and `at` is the first of its cells to look at. */
const lines = published.split("\n");
const check = (row, at, texts) => {
  const line = lines.find((other) => other.startsWith(`| ${row} |`));
  const said = line?.split("|").slice(1, -1).map((cell) => cell.replaceAll("**", "").trim()).slice(at, at + texts.length);
  if (String(said) !== String(texts)) throw new Error(`${row}: the results give "${texts}", docs/benchmarks.md says "${said}"`);
};

/** A row shows the libraries that it has values for. The multiple is against Polars and rounded down, to a tenth where it is small. `share` is a part of the longest bar. A library that couldn't run has only a text. */
const row = (id, title, task, words, unit, values, texts) => {
  const most = Math.max(...Object.values(values)), times = values.polars / values.platelet;
  const bars = LIBRARIES.filter((library) => library in texts).map((library) => ({ library, text: texts[library], x: values[library], share: library in values ? values[library] / most : undefined }));
  return { id, title, task, words, unit, times: times < 3 ? (Math.floor(times * 10) / 10).toFixed(1) : String(Math.floor(times)), bars };
};

// The 22 queries of PDS-H at scale factor 10, whose largest table has 59,986,052 rows: the time of all queries, and the geometric mean of their peaks.
// DuckDB and pandas are in a file of their own, of the same shape. A query that needed more than the limit there has no time, so pandas has no sum.
const others = JSON.parse(read("../../bench/others-sf10.json")), more = Object.values(others.queries);
const runs = { pandas: more.map((query) => query.pandas), duckdb: more.map((query) => query.duckdb), polars: pdsh.map((query) => query.polars), platelet: pdsh.map((query) => query.platelet) };
/** How many of the 22 queries pandas had no memory for, and how much each library had. */
export const failed = runs.pandas.filter((run) => run.out_of_memory).length, limit = `${others.memory / 1e9} GB`;
const RAN = ["duckdb", "polars", "platelet"], NONE = { pandas: `Failed ${failed} of ${more.length}` };
const total = each((library) => sum(runs[library].map((run) => run.median)) * 1000, RAN);
const peak = each((library) => Math.exp(sum(runs[library].map((run) => Math.log(run.peak_rss))) / pdsh.length) / 2 ** 20, RAN);
const mib = each((library) => `${number(peak[library], 0)} MiB`, RAN);
check("Time of all 22", 2, RAN.map((library) => `${number(total[library] / 1000, 1)} s`));
check("Typical peak", 2, RAN.map((library) => mib[library]));

/** Milliseconds on top of starting Python. docs/benchmarks.md rounds them to whole ones. */
const imports = each((library) => results.import_ms[library].median - results.import_ms.python.median);
check("`import`, on top of starting Python", 1, LIBRARIES.map((library) => `${number(imports[library], 0)} ms`));

export const download = each((library) => results.bytes[library].wheel);
check("Download", 1, LIBRARIES.map((library) => mb(download[library])));

export const claims = [
  // The page says above them what was measured.
  row("memory", "Memory", "Typical peak of a query", "less memory", "MiB", peak, { ...NONE, ...mib }),
  row("speed", "Speed", "All 22 queries", "faster", "s", total, { ...NONE, ...each((library) => `${number(total[library] / 1000, 1)} s`, RAN) }),
  row("import", "Import", "Time to load the library", "faster", "ms", imports, each((library) => `${number(imports[library], 1)} ms`)),
];

/** The memory of the large join, which bench/tasks.py measures. */
const join = lines.find((line) => line.startsWith("| Join, peak memory |")).split("|").map((cell) => cell.trim()).slice(2);
const held = each((library) => join[LIBRARIES.indexOf(library)]);
export const large = row("join", "Join", "60 million rows with 100,000", "less memory", "MiB", each((library) => parseFloat(held[library].replace(",", ""))), held);
