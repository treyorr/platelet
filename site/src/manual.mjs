// The docs: which files of ../../docs are pages, where their links lead, and what coding agents get to read.
// ../.vitepress makes the pages. Its links, the raw Markdown and the llms files all go through here, so they agree.
import { existsSync, readFileSync, readdirSync } from "node:fs";
import { posix } from "node:path";

export const SITE = "https://platelet.dev", GITHUB = "https://github.com/treyorr/platelet";
const BLOB = `${GITHUB}/blob/main/`, ROOT = new URL("../../", import.meta.url);
/** `path` is under /docs/. The order is that of the sidebar and of llms-full.txt. */
export const PAGES = [
  { file: "start.md", path: "", group: "Guide", label: "Getting started", description: "Install Platelet, run a first query, read and write files." },
  { file: "agents.md", path: "agents/", group: "Guide", label: "Coding agents", description: "The rules for writing Platelet code, and what to write instead of Polars calls that it lacks." },
  { file: "contracts.md", path: "contracts/", group: "Guide", label: "Data contracts", description: "Say what a table should be, and split good rows from rejected ones in one pass." },
  { file: "databases.md", path: "databases/", group: "Guide", label: "Databases", description: "Move data to and from DuckDB, sqlite3, ADBC, Narwhals and other Arrow libraries." },
  { file: "interop.md", path: "interop/", group: "Guide", label: "pandas and scikit-learn", description: "Move tables through Arrow to pandas 3 and NumPy arrays for scikit-learn." },
  { file: "lambda.md", path: "lambda/", group: "Guide", label: "AWS Lambda", description: "Package Platelet for Lambda and query objects in S3." },
  { file: "api.md", path: "overview/", group: "Reference", label: "API at a glance", description: "All names on one page, the differences from Polars, and what isn't there yet." },
  { file: "reference.md", path: "api/", group: "Reference", label: "API reference", description: "The signature and meaning of every public function, method, type and error." },
  { file: "benchmarks.md", path: "benchmarks/", group: "Reference", label: "Benchmarks", description: "Times and memory against Polars and pandas, with the method." },
  { file: "benchmarks-linux.md", path: "benchmarks-linux/", group: "Reference", label: "Benchmarks on Linux", description: "The same benchmarks on x86-64 and arm64 machines with Linux." },
];
const unlisted = readdirSync(new URL("docs/", ROOT)).filter((file) => file.endsWith(".md") && !PAGES.some((page) => page.file === file));
if (unlisted.length) throw new Error(`docs/${unlisted.join(", ")}: not in PAGES of site/src/manual.mjs`);

const read = (page) => readFileSync(new URL(`docs/${page.file}`, ROOT), "utf8");
export const urlOf = (page) => `/docs/${page.path}`;
/** Where a page is as Markdown: /docs/api/ is /docs/api.md. */
export const markdownOf = (page) => `/docs/${page.path.replace(/\/$/, "") || "index"}.md`;

/** The anchor that GitHub gives a heading, so that a link works there and here. */
export const slug = (text) => text.replaceAll("`", "").trim().toLowerCase().replace(/[^\p{L}\p{N}\s_-]/gu, "").replace(/\s/g, "-");

/** Where a link in a file of docs/ leads: `{ page, anchor }`, `{ local }` for another file of the site, or `{ href }`. */
export function lead(target, from) {
  if (target.startsWith("#")) return { page: PAGES.find((page) => page.file === from), anchor: target.slice(1) };
  if (target.startsWith(`${SITE}/`)) return { local: target.slice(SITE.length) };
  if (/^https?:/.test(target) && !target.startsWith(BLOB)) return { href: target };
  const [path, anchor] = target.replace(BLOB, "").split("#");
  const file = target.startsWith(BLOB) ? path : posix.join("docs", path);
  if (/^[a-z]+:|^\/|^\.\./i.test(file) || !existsSync(new URL(file, ROOT))) throw new Error(`docs/${from}: a dead link: ${target}`);
  const page = PAGES.find((one) => `docs/${one.file}` === file);
  return page ? { page, anchor } : { href: `${BLOB}${file}${anchor ? `#${anchor}` : ""}` };
}

// ---- For agents

const outsideCode = (text, change) => text.split(/(^```[^]*?^```$)/m).map((part, i) => (i % 2 ? part : change(part))).join("");
/** A page as Markdown that can be read anywhere: its links have the whole address and lead to Markdown too, and comments are gone. */
export const markdown = (page) => outsideCode(read(page), (text) => text
  .replace(/<!--[^]*?-->\n?/g, "")
  .replace(/\]\(([^)\s]+)\)/g, (_, target) => {
    const { page: to, anchor, local, href } = lead(target, page.file);
    return `](${href ?? SITE + (local ?? markdownOf(to) + (anchor ? `#${anchor}` : ""))})`;
  })).trim() + "\n";

/** llms.txt, as https://llmstxt.org describes it, with the rules for writing platelet in it; and llms-full.txt, which has the pages too. */
export function llms(summary) {
  const guide = PAGES.find((page) => page.file === "agents.md"), rules = markdown(guide), start = rules.indexOf("## Install");
  if (start < 0) throw new Error("docs/agents.md: no section Install");
  const head = `# Platelet\n\n> ${summary}\n\n${rules.slice(start)}`;
  const entry = (page) => `- [${page.label}](${SITE}${markdownOf(page)}): ${page.description}\n`;
  const extra = (page) => page.file.startsWith("benchmarks"), rest = PAGES.filter((page) => page !== guide);
  return {
    "llms.txt": `${head}\n## Docs\n\n- [All of the docs in one file](${SITE}/llms-full.txt)\n${rest.filter((page) => !extra(page)).map(entry).join("")}\n## Optional\n\n${rest.filter(extra).map(entry).join("")}- [Source](${GITHUB})\n`,
    "llms-full.txt": `${head}${rest.filter((page) => !extra(page)).map((page) => `\n---\n\n${markdown(page)}`).join("")}`,
  };
}

// ---- The check

/** Every link within the site has to lead to a file, and its anchor to something in it. `files` has the path of each file from the root, and its text. */
export function check(files) {
  const file = (path) => (path.endsWith("/") ? `${path}index.html` : path), dead = [];
  const ids = new Map(), anchors = (path) => {
    if (!ids.has(path)) {
      const text = files.get(path), seen = new Map();
      ids.set(path, new Set(path.endsWith(".html") ? [...text.matchAll(/ id="([^"]*)"/g)].map((found) => found[1])
        : [...text.replace(/^```[^]*?^```$/gm, "").matchAll(/^#{1,6} (.+)$/gm)].map((found) => {
          const base = slug(found[1]), n = seen.get(base) ?? 0;
          seen.set(base, n + 1);
          return n ? `${base}-${n}` : base;
        })));
    }
    return ids.get(path);
  };
  for (const [from, text] of files) {
    const links = from.endsWith(".html") ? [...text.matchAll(/<(?:a|link)\b[^>]*? href="([^"]*)"/g)].map((found) => found[1])
      : /\.(md|txt)$/.test(from) ? [...text.replace(/^```[^]*?^```$/gm, "").matchAll(/\]\(([^)\s]+)\)/g)].map((found) => found[1]) : [];
    for (const link of links) {
      const target = link.startsWith("#") ? from + link : link.replace(SITE, "") || "/";
      if (!target.startsWith("/")) {
        if (!/^https?:/.test(target)) dead.push(`${from}: ${link}`);
        continue;
      }
      const [path, anchor] = target.split("#");
      if (!files.has(file(path)) || (anchor && !anchors(file(path)).has(decodeURIComponent(anchor)))) dead.push(`${from}: ${link}`);
    }
  }
  if (dead.length) throw new Error(`dead links:\n  ${[...new Set(dead)].join("\n  ")}`);
}
