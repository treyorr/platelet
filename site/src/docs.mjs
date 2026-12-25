// The docs pages: the Markdown in ../../docs, which also reads well on GitHub, as pages of the site.
// The converter knows only what those files use, and stops the build at anything else.
import { existsSync, readFileSync } from "node:fs";
import { posix } from "node:path";
import { escape, highlight } from "./highlight.mjs";

const GITHUB = "https://github.com/treyorr/platelet";
const BLOB = `${GITHUB}/blob/main/`;
const ROOT = new URL("../../", import.meta.url);
export const PAGES = [
  { file: "docs/start.md", url: "/docs/", label: "Start", description: "Install platelet and run a first query." },
  { file: "docs/reference.md", url: "/docs/api/", label: "API", description: "Every public function, method and type of platelet." },
  { file: "docs/lambda.md", url: "/docs/lambda/", label: "Lambda", description: "platelet on AWS Lambda with boto3." },
  { file: "docs/databases.md", url: "/docs/databases/", label: "Databases", description: "platelet with DuckDB and other databases." },
];

const read = (file) => readFileSync(new URL(file, ROOT), "utf8");
/** The anchor that GitHub gives a heading. */
const slug = (text) => text.replaceAll("`", "").toLowerCase().replace(/[^\p{L}\p{N}\s_-]/gu, "").replace(/\s/g, "-");
/** Gives each heading its own anchor, as GitHub does. */
const anchors = () => {
  const seen = new Map();
  return (text) => {
    const base = slug(text), n = seen.get(base) ?? 0;
    seen.set(base, n + 1);
    return n ? `${base}-${n}` : base;
  };
};
const headingsOf = (file) => {
  const anchor = anchors();
  return new Set([...read(file).replace(/^```[^]*?^```$/gm, "").matchAll(/^#{1,6} (.+)$/gm)].map((found) => anchor(found[1])));
};

// ---- Links

/** A link of a Markdown file as a link of the site. Files of the repository that aren't pages are read on GitHub. */
function link(target, from) {
  const fail = (why) => { throw new Error(`${from}: ${why}: ${target}`); };
  if (target.startsWith("#")) return target;  // checked with the other links within the site
  if (/^https?:/.test(target) && !target.startsWith(BLOB)) return target;
  const [path, anchor] = (target.startsWith(BLOB) ? target.slice(BLOB.length) : target).split("#");
  const file = target.startsWith(BLOB) ? path : posix.join(posix.dirname(from), path);
  if (/^[a-z]+:|^\/|^\.\./i.test(file) || !existsSync(new URL(file, ROOT))) fail("a dead link");
  const page = PAGES.find((one) => one.file === file);
  if (page) return anchor ? `${page.url}#${anchor}` : page.url;
  if (anchor && file.endsWith(".md") && !headingsOf(file).has(anchor)) fail("a dead anchor");
  return `${BLOB}${file}${anchor ? `#${anchor}` : ""}`;
}

// ---- Markdown

const INLINE = /`([^`]+)`|\[((?:`[^`]*`|[^\]`])+)\]\(([^)\s]+)\)|\*\*(.+?)\*\*/g;

function inline(text, from) {
  const plain = (part) => {
    if (/[`*[\]]|<[a-z/!]|&#?\w+;|~~|(^|\s)_[^\s_].*_($|[\s.,:;])/i.test(part)) throw new Error(`${from}: Markdown that the converter doesn't know: ${part}`);
    return escape(part);
  };
  let html = "", at = 0;
  for (const found of text.matchAll(INLINE)) {
    const [all, code, words, target, bold] = found;
    html += plain(text.slice(at, found.index));
    if (code !== undefined) html += `<code>${escape(code)}</code>`;
    else if (words !== undefined) html += `<a href="${escape(link(target, from))}">${inline(words, from)}</a>`;
    else html += `<strong>${inline(bold, from)}</strong>`;
    at = found.index + all.length;
  }
  return html + plain(text.slice(at));
}

const cells = (line) => line.trim().replace(/^\||\|$/g, "").split("|").map((cell) => cell.trim());
const STARTS = /^(```|#|- |\||<!--)/;
const UNKNOWN = /^(\s|>|\d+[.)] |[*+] |<|!|---|===|___|\*\*\*|~~~)/;

/** A Markdown file as a list of blocks: `{ html }`, and for headings also `{ level, id, text }`. */
export function blocks(source, from) {
  const lines = source.split("\n"), out = [], anchor = anchors();
  let at = 0, after = "";  // the language of the code block that was last, if nothing came after it
  const fail = (why) => { throw new Error(`${from}, line ${at + 1}: ${why}: ${lines[at]}`); };
  while (at < lines.length) {
    const line = lines[at];
    let found;
    if (!line.trim()) { at++; continue; }
    if (line.startsWith("<!--")) {
      while (at < lines.length && !lines[at].includes("-->")) at++;
      if (at === lines.length || !lines[at].trimEnd().endsWith("-->")) fail("a comment that doesn't end its line");
      at++;
      continue;
    }
    if (line.startsWith("```")) {
      const language = line.slice(3), end = lines.indexOf("```", at + 1);
      if (!["", "python", "sh", "text"].includes(language)) fail("a code block in a language that the converter doesn't know");
      if (end < 0) fail("a code block without an end");
      const code = lines.slice(at + 1, end).join("\n");
      if (language) out.push({ html: `<pre class="${language}" tabindex="0"><code>${language === "python" ? highlight(code) : escape(code)}</code></pre>` });
      else if (after === "python") out.push({ html: `<pre class="output${/^platelet\.\w+Error:/.test(code) ? " raised" : ""}" tabindex="0"><span class="hidden">Output:\n</span><samp>${escape(code)}</samp></pre>` });
      else fail("a code block without a language that isn't the output of Python");
      after = language;
      at = end + 1;
      continue;
    }
    after = "";
    if ((found = line.match(/^(#{1,3}) (.+)$/))) {
      const [, marks, text] = found, level = marks.length, id = anchor(text);
      out.push({ level, id, text, html: `<h${level} id="${id}">${inline(text, from)}</h${level}>` });
      at++;
    } else if (line.startsWith("- ")) {
      const items = [];
      for (; at < lines.length && /^(- |  )/.test(lines[at]); at++) {
        if (/^\s+([-*+]|\d+\.) /.test(lines[at])) fail("a list in a list");
        if (lines[at].startsWith("- ")) items.push(lines[at].slice(2));
        else items[items.length - 1] += ` ${lines[at].trim()}`;
      }
      out.push({ html: `<ul>${items.map((item) => `<li>${inline(item, from)}</li>`).join("")}</ul>` });
    } else if (line.startsWith("|")) {
      const rule = lines[at + 1] ?? "";
      if (!/^\|( *:?-+:? *\|)+$/.test(rule)) fail("a table without a line under its head");
      const aligns = cells(rule).map((cell) => cell.endsWith(":") ? (cell.startsWith(":") ? ' class="middle"' : ' class="right"') : "");
      const row = (text, tag) => {
        const all = cells(text);
        if (all.length !== aligns.length) fail("a row of a table with another number of cells");
        return `<tr>${all.map((cell, i) => `<${tag}${aligns[i]}>${inline(cell, from)}</${tag}>`).join("")}</tr>`;
      };
      const head = row(line, "th"), rows = [];
      for (at += 2; lines[at]?.startsWith("|"); at++) rows.push(row(lines[at], "td"));
      out.push({ html: `<div class="table" tabindex="0"><table><thead>${head}</thead><tbody>${rows.join("")}</tbody></table></div>` });
    } else {
      if (UNKNOWN.test(line) || line.startsWith("#")) fail("Markdown that the converter doesn't know");
      const words = [];
      for (; at < lines.length && lines[at].trim() && !STARTS.test(lines[at]); at++) words.push(lines[at].trim());
      out.push({ html: `<p>${inline(words.join(" "), from)}</p>` });
    }
  }
  return out;
}

// ---- Pages

/** The list of the reference: each section, and the names in it without what they belong to. */
function contents(all) {
  const groups = [];
  for (const block of all) {
    if (block.level === 2) groups.push({ ...block, names: [] });
    if (block.level === 3) groups.at(-1).names.push(block);
  }
  const short = (text) => text.replaceAll("`", "").replace(/^(DataFrame|GroupBy|DataType|Expr(\.str|\.dt)?)[. ]/, "");
  return `<nav class="contents" aria-labelledby="on-this-page"><p id="on-this-page">On this page</p><dl>${groups.map((group) =>
    `<div><dt><a href="#${group.id}">${escape(group.text)}</a></dt><dd><ul>${group.names.map((name) =>
      `<li><a href="#${name.id}">${escape(short(name.text))}</a></li>`).join("")}</ul></dd></div>`).join("")}</dl></nav>`;
}

function render(page, all, css) {
  const title = all.find((block) => block.level === 1)?.text;
  if (!title) throw new Error(`${page.file}: no title`);
  const body = all.map((block) => block.html);
  if (page.url === "/docs/api/") body.splice(all.findIndex((block) => block.level === 2), 0, contents(all));
  const full = `${escape(title)} · platelet`;
  return `<!doctype html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>${full}</title>
<meta name="description" content="${page.description}">
<link rel="canonical" href="https://platelet.dev${page.url}">
<meta name="theme-color" content="#090807">
<link rel="icon" href="/favicon.svg" type="image/svg+xml">
<link rel="apple-touch-icon" href="/apple-touch-icon.png">
<link rel="preload" href="/fonts/gloock-docs.woff2" as="font" type="font/woff2" crossorigin>
<link rel="preload" href="/fonts/commit-mono-docs.woff2" as="font" type="font/woff2" crossorigin>
<style>${css}</style>
</head>
<body>
<a class="skip" href="#main">Skip to content</a>
<header>
  <a class="name" href="/">platelet</a>
  <nav aria-label="Docs">${PAGES.map((one) => `<a href="${one.url}"${one === page ? ' aria-current="page"' : ""}>${one.label}</a>`).join(" ")} <a href="${GITHUB}">GitHub</a></nav>
</header>
<main id="main">
${body.join("\n")}
</main>
<footer><a href="${BLOB}${page.file}">This page on GitHub</a></footer>
</body>
</html>
`;
}

/** Every link within the docs has to lead to a page, and its anchor to something on it. */
function check(pages) {
  const ids = new Map(pages.map(({ url, html }) => [url, new Set([...html.matchAll(/ id="([^"]*)"/g)].map((found) => found[1]))]));
  for (const { url, html } of pages) {
    for (const [, href] of html.matchAll(/<a [^>]*href="((?:#|\/docs)[^"]*)"/g)) {
      const [path, anchor] = href.split("#");
      const there = ids.get(path || url);
      if (!there || (anchor !== undefined && !there.has(anchor))) throw new Error(`${url}: a dead link: ${href}`);
    }
  }
}

/** The pages, and the text that each of their fonts has to hold. */
export function docs(css) {
  const pages = PAGES.map((page) => ({ url: page.url, html: render(page, blocks(read(page.file), page.file), css) }));
  check(pages);
  const ENTITIES = { "&quot;": '"', "&gt;": ">", "&lt;": "<", "&amp;": "&" };
  const shown = (pattern) => pages.flatMap(({ html }) => [...html.replace(/<style>[^]*?<\/style>/, "").matchAll(pattern)].map((found) => found[1])).join("")
    .replace(/<[^>]+>/g, "").replace(/&\w+;/g, (entity) => ENTITIES[entity]).replace(/\n/g, "") + "\u00a0";
  return { pages, text: { gloock: shown(/<(?:h1|h2|h3)\b[^>]*>(.*?)<\/h\d>|<a class="name"[^>]*>(platelet)</g) + "platelet", "commit-mono": shown(/<body>([^]*)<\/body>/g) + "·" } };
}
