// Every number on the site comes from here: ../bench/results.json, formatted as ../docs/benchmarks.md formats it.
import { readFileSync } from "node:fs";

const read = (path) => readFileSync(new URL(path, import.meta.url), "utf8");
const results = JSON.parse(read("../../bench/results.json"));
const published = read("../../docs/benchmarks.md");

export const LIBRARIES = ["pandas", "polars", "platelet"];
export const NAMES = { pandas: "pandas", polars: "Polars", platelet: "platelet" };

// halfEven, as in Python: CSV in pandas peaks at exactly 1,910.5 MiB.
const number = (value, digits) =>
  value.toLocaleString("en-US", { minimumFractionDigits: digits, maximumFractionDigits: digits, roundingMode: "halfEven" });
export const ms = (seconds) => `${number(seconds * 1000, 1)} ms`;
export const mib = (bytes) => `${number(bytes / 2 ** 20, 0)} MiB`;
export const mb = (bytes) => `${number(bytes / 1e6, 1)} MB`;

// The order of the published table.
const ORDER = [
  "spike", "spike_str", "spike_hc", "spike_polars", "spike_nulls", "skip", "scan_mem", "csv",
  "q1", "q2", "q3", "q4", "q5", "q6", "q7", "q8", "q9", "q10", "j1", "j2", "j3", "j4", "j5", "sort", "filter",
];
const IN_MEMORY = ORDER.slice(8);

export const cases = results.tables["10"];
const unlisted = Object.keys(cases).filter((name) => !ORDER.includes(name));
if (unlisted.length) throw new Error(`results.json has cases that the site doesn't know: ${unlisted}`);

const ratio = (name, other) => cases[name][other].median / cases[name].platelet.median;
const has = (name, library) => cases[name][library]?.median != null;

export const total = ORDER.length;
export const losses = ORDER.filter((name) => ratio(name, "polars") < 1);
export const wins = total - losses.length;
export const withPandas = ORDER.filter((name) => has(name, "pandas"));
if (withPandas.some((name) => ratio(name, "pandas") <= 1)) throw new Error("platelet no longer beats pandas everywhere");
const vsPolars = (name) => `${number(ratio(name, "polars"), 2)}x`;
const vsPandas = (name) => `${number(ratio(name, "pandas"), 1)}x`;

// The page says that platelet saves memory on files, and often takes more than the others on data in memory.
const peak = (name, library) => cases[name][library].peak_rss;
if (!ORDER.slice(0, 8).every((name) => LIBRARIES.every((other) => !has(name, other) || peak(name, "platelet") <= peak(name, other)))
  || IN_MEMORY.filter((name) => peak(name, "platelet") > peak(name, "polars")).length <= IN_MEMORY.length / 2) {
  throw new Error("the line about memory is no longer true");
}

export const download = Object.fromEntries(LIBRARIES.map((library) => [library, results.bytes[library].wheel]));
export const pyarrow = results.bytes.pyarrow.wheel;
export const importMs = (library) =>
  `${number(results.import_ms[library].median - results.import_ms.python.median, 0)} ms`;
export const environment = results.environment;

// All 25 queries, with their published names. The build stops if a single cell differs from docs/benchmarks.md.
const lines = published.split("\n");
const start = lines.findIndex((line) => line.startsWith("| 10 million rows |"));
const cells = (line) => line.split("|").slice(1, -1).map((cell) => cell.replaceAll("**", "").trim());
const columns = cells(lines[start]);
export const table = ORDER.map((name, i) => {
  const expected = cells(lines[start + 2 + i]);
  const each = (format, field) => LIBRARIES.map((library) => (has(name, library) ? format(cases[name][library][field]) : ""));
  const row = [expected[0], ...each(ms, "median"), has(name, "pandas") ? vsPandas(name) : "", vsPolars(name), ...each(mib, "peak_rss")];
  row.forEach((cell, j) => {
    if (cell !== expected[j]) throw new Error(`${name}, ${columns[j]}: results.json gives "${cell}", docs/benchmarks.md says "${expected[j]}"`);
  });
  return { name, title: expected[0] };
});
for (const text of [
  `faster than Polars in ${wins} of ${total} queries, and faster than pandas in all ${withPandas.length} that have a pandas version`,
  LIBRARIES.map((library) => mb(download[library])).join(" | "),
  LIBRARIES.map(importMs).join(" | "),
  mb(pyarrow),
]) if (!published.includes(text)) throw new Error(`docs/benchmarks.md doesn't say "${text}"`);
