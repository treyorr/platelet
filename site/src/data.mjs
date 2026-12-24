// Every number on the site comes from here: ../bench/results.json, formatted as ../docs/benchmarks.md formats it.
import { readFileSync } from "node:fs";

const read = (path) => readFileSync(new URL(path, import.meta.url), "utf8");
const results = JSON.parse(read("../../bench/results.json"));
const published = read("../../docs/benchmarks.md");

export const LIBRARIES = ["pandas", "polars", "platelet"];
export const NAMES = { pandas: "pandas", polars: "Polars", platelet: "platelet" };

// halfEven, as in Python.
const number = (value, digits) =>
  value.toLocaleString("en-US", { minimumFractionDigits: digits, maximumFractionDigits: digits, roundingMode: "halfEven" });
const ms = (seconds) => `${number(seconds * 1000, 1)} ms`;
const mib = (bytes) => `${number(bytes / 2 ** 20, 0)} MiB`;
export const mb = (bytes) => `${number(bytes / 1e6, 1)} MB`;

// The build stops if a number on the page differs from the one in docs/benchmarks.md.
const lines = published.split("\n");
const cells = (line) => line.split("|").slice(1, -1).map((cell) => cell.replaceAll("**", "").trim());
const columns = cells(lines.find((line) => line.startsWith("| 10 million rows |")));
const check = (row, column, text) => {
  const line = lines.find((other) => other.startsWith(`| ${row} |`));
  const expected = line && cells(line)[columns.indexOf(column)];
  if (text !== expected) throw new Error(`${row}, ${column}: results.json gives "${text}", docs/benchmarks.md says "${expected}"`);
};

const FIELDS = {
  median: { unit: "ms", format: ms, raw: (x) => x * 1000, column: "" },
  peak_rss: { unit: "MiB", format: mib, raw: (x) => x / 2 ** 20, column: ", peak" },
};
/** One result against one other library. Multiples are rounded down. `share` is platelet's part of the other's bar. */
const claim = (query, row, field, other, title, task, words) => {
  const { unit, format, raw, column } = FIELDS[field];
  const bars = [other, "platelet"].map((library) => {
    const x = results.tables["10"][query][library][field], text = format(x);
    check(row, `${NAMES[library]}${column}`, text);
    return { library, text, x: raw(x) };
  });
  const [theirs, ours] = bars.map(({ x }) => x);
  if (field === "median") check(row, `vs. ${NAMES[other]}`, `${number(theirs / ours, other === "pandas" ? 1 : 2)}x`);
  return { id: query, title, task, words, unit, times: Math.floor(theirs / ours), share: ours / theirs, bars };
};
export const claims = [
  claim("scan_mem", "Parquet: 50M rows, all columns, group by", "peak_rss", "pandas", "Memory", "to group a 50M-row Parquet file", "less memory"),
  claim("sort", "Sort by a float", "median", "pandas", "Sorting", "10M rows by a float", "faster"),
  claim("skip", "Parquet: filter on a sorted column", "median", "polars", "Filtering", "a sorted 10M-row Parquet file", "faster"),
];

export const download = Object.fromEntries(LIBRARIES.map((library) => [library, results.bytes[library].wheel]));
export const importMs = `${number(results.import_ms.platelet.median - results.import_ms.python.median, 0)} ms`;
for (const [name, texts] of [["Download", LIBRARIES.map((library) => mb(download[library]))], ["`import`, on top of starting Python", [, , importMs]]]) {
  const expected = cells(lines.find((line) => line.startsWith(`| ${name} |`))).slice(1);
  texts.forEach((text, i) => { if (text !== expected[i]) throw new Error(`${name}: results.json gives "${text}", docs/benchmarks.md says "${expected[i]}"`); });
}
