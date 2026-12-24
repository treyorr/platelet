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

/** Every row shows all three libraries. The multiple is against Polars and rounded down, to a tenth where it is small. `share` is a part of the longest bar. */
const row = (id, title, task, words, unit, values, texts) => {
  const most = Math.max(...Object.values(values)), times = values.polars / values.platelet;
  const bars = LIBRARIES.map((library) => ({ library, text: texts[library], x: values[library], share: values[library] / most }));
  return { id, title, task, words, unit, times: times < 3 ? (Math.floor(times * 10) / 10).toFixed(1) : String(Math.floor(times)), bars };
};
const each = (make) => Object.fromEntries(LIBRARIES.map((library) => [library, make(library)]));
const FIELDS = {
  median: { unit: "ms", format: ms, raw: (x) => x * 1000, column: "" },
  peak_rss: { unit: "MiB", format: mib, raw: (x) => x / 2 ** 20, column: ", peak" },
};
const claim = (query, published, field, title, task, words) => {
  const { unit, format, raw, column } = FIELDS[field], result = each((library) => results.tables["10"][query][library][field]);
  const texts = each((library) => format(result[library]));
  for (const library of LIBRARIES) check(published, `${NAMES[library]}${column}`, texts[library]);
  if (field === "median") check(published, "vs. Polars", `${number(result.polars / result.platelet, 2)}x`);
  return row(query, title, task, words, unit, each((library) => raw(result[library])), texts);
};
/** Milliseconds on top of starting Python. docs/benchmarks.md rounds them to whole ones. */
const imports = each((library) => results.import_ms[library].median - results.import_ms.python.median);
export const claims = [
  claim("scan_mem", "Parquet: 50M rows, all columns, group by", "peak_rss", "Memory", "to group a 50M-row Parquet file", "less memory"),
  claim("skip", "Parquet: filter on a sorted column", "median", "Filter", "a sorted 10M-row Parquet file", "faster"),
  claim("j3", "j3: medium table, left join", "median", "Left join", "10M rows to a 10k-row table", "faster"),
  row("import", "Import", "on top of starting Python", "faster", "ms", imports, each((library) => `${number(imports[library], 1)} ms`)),
];

export const download = Object.fromEntries(LIBRARIES.map((library) => [library, results.bytes[library].wheel]));
const whole = each((library) => `${number(imports[library], 0)} ms`);
export const importMs = whole.platelet;
for (const [name, texts] of [["Download", LIBRARIES.map((library) => mb(download[library]))], ["`import`, on top of starting Python", LIBRARIES.map((library) => whole[library])]]) {
  const expected = cells(lines.find((line) => line.startsWith(`| ${name} |`))).slice(1);
  texts.forEach((text, i) => { if (text !== expected[i]) throw new Error(`${name}: results.json gives "${text}", docs/benchmarks.md says "${expected[i]}"`); });
}
