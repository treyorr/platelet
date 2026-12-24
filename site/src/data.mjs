// Every number on the site comes from here: ../bench/results.json, formatted as README.md formats it.
import { readFileSync } from "node:fs";

const read = (path) => readFileSync(new URL(path, import.meta.url), "utf8");
const results = JSON.parse(read("../../bench/results.json"));
const readme = read("../../README.md");

export const LIBRARIES = ["pandas", "polars", "platelet"];
export const NAMES = { pandas: "pandas", polars: "Polars", platelet: "platelet" };

// halfEven, as in Python: CSV in pandas peaks at exactly 1,910.5 MiB.
const number = (value, digits) =>
  value.toLocaleString("en-US", { minimumFractionDigits: digits, maximumFractionDigits: digits, roundingMode: "halfEven" });
export const ms = (seconds) => `${number(seconds * 1000, 1)} ms`;
export const mib = (bytes) => `${number(bytes / 2 ** 20, 0)} MiB`;
export const mb = (bytes) => `${number(bytes / 1e6, 1)} MB`;

// The order of the README's table.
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
export const vsPolars = (name) => `${number(ratio(name, "polars"), 2)}x`;
const vsPandas = (name) => `${number(ratio(name, "pandas"), 1)}x`;

// The most that platelet takes above another library when it groups or sorts data in memory, in percent.
export const extraMemory = (other) =>
  Math.round(100 * (Math.max(...IN_MEMORY.filter((name) => /^q|^sort/.test(name) && has(name, other))
    .map((name) => cases[name].platelet.peak_rss / cases[name][other].peak_rss)) - 1));

export const download = Object.fromEntries(LIBRARIES.map((library) => [library, results.bytes[library].wheel]));
export const pyarrow = results.bytes.pyarrow.wheel;
export const importMs = (library) =>
  `${number(results.import_ms[library].median - results.import_ms.python.median, 0)} ms`;
export const environment = results.environment;

// All 25 queries, with the README's names for them. The build stops if a single cell differs from the README.
const lines = readme.split("\n");
const start = lines.findIndex((line) => line.startsWith("| 10 million rows |"));
const cells = (line) => line.split("|").slice(1, -1).map((cell) => cell.replaceAll("**", "").trim());
export const columns = cells(lines[start]);
export const table = ORDER.map((name, i) => {
  const published = cells(lines[start + 2 + i]);
  const each = (format, field) => LIBRARIES.map((library) => (has(name, library) ? format(cases[name][library][field]) : ""));
  const row = [published[0], ...each(ms, "median"), has(name, "pandas") ? vsPandas(name) : "", vsPolars(name), ...each(mib, "peak_rss")];
  row.forEach((cell, j) => {
    if (cell !== published[j]) throw new Error(`${name}, ${columns[j]}: results.json gives "${cell}", README.md says "${published[j]}"`);
  });
  return { name, row };
});
for (const text of [
  LIBRARIES.map((library) => mb(download[library])).join(" | "),
  LIBRARIES.map(importMs).join(" | "),
  mb(pyarrow),
  `up to ${extraMemory("polars")}% more than Polars, and up to ${extraMemory("pandas")}% more than pandas`,
]) if (!readme.includes(text)) throw new Error(`README.md doesn't say "${text}"`);
