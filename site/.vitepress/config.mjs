// The docs pages, made by VitePress from the Markdown in ../../docs, which reads well on GitHub too.
import { fileURLToPath } from "node:url";
import { GITHUB, PAGES, SITE, lead, markdownOf, slug, urlOf } from "../src/manual.mjs";
import code from "./code.mjs";

const pageOf = (file) => PAGES.find((page) => page.file === file.split("/").at(-1));

/** Links as src/manual.mjs reads them, and what Python prints under the code that prints it. */
function platelet(md) {
  md.core.ruler.push("platelet", ({ tokens, env }) => {
    const from = pageOf(env.realPath ?? env.path).file;  // the search index has only `path`
    tokens.forEach((token, i) => {
      const before = tokens[i - 1];
      if (token.type === "fence" && !token.info && before?.type === "fence" && before.info === "python") token.meta = { output: true };
      for (const link of token.children ?? []) {
        if (link.type !== "link_open" || link.attrGet("href").startsWith("#")) continue;  // the search finds headings by their own link
        const { page, anchor, local, href } = lead(link.attrGet("href"), from);
        if (local) link.meta = { local };
        else link.attrSet("href", href ?? `/${page.path}${anchor ? `#${anchor}` : ""}`);  // VitePress puts the base before it
      }
    });
  });
  const { fence, link_open: open } = md.renderer.rules;
  md.renderer.rules.fence = (tokens, i, ...rest) => tokens[i].meta?.output ? `<div class="output">${fence(tokens, i, ...rest)}</div>` : fence(tokens, i, ...rest);
  // A file beside the docs, which the router must not take for a page.
  md.renderer.rules.link_open = (tokens, i, ...rest) => tokens[i].meta?.local ? `<a href="${tokens[i].meta.local}" target="_self">` : open(tokens, i, ...rest);
}

/** The Markdown is outside this directory, so its pages find Vue as if they were in it. */
const HERE = fileURLToPath(import.meta.url), DOCS = fileURLToPath(new URL("../../docs/", import.meta.url));
const here = {
  name: "platelet-docs",
  enforce: "pre",
  resolveId(source, importer) { return /^vue(\/|$)/.test(source) && importer?.startsWith(DOCS) ? this.resolve(source, HERE, { skipSelf: true }) : null; },
};

export default {
  title: "Platelet",
  titleTemplate: ":title · Platelet",
  lang: "en",
  base: "/docs/",
  srcDir: "../docs",
  outDir: "dist/docs",
  rewrites: Object.fromEntries(PAGES.map((page) => [page.file, `${page.path}index.md`])),
  vite: { plugins: [here] },
  appearance: false,
  head: [
    ["link", { rel: "icon", href: "/favicon.svg", type: "image/svg+xml" }],
    ["link", { rel: "apple-touch-icon", href: "/apple-touch-icon.png" }],
    ["meta", { name: "theme-color", content: "#f3f1f1" }],
  ],
  // Without this the text moves when its font arrives, away from the anchor that was asked for.
  transformHead: ({ assets }) => assets.filter((path) => path.endsWith(".woff2")).map((href) => ["link", { rel: "preload", href, as: "font", type: "font/woff2", crossorigin: "" }]),
  transformPageData(data) {
    const page = pageOf(data.filePath);
    data.description = page.description;
    data.frontmatter.markdown = markdownOf(page);
    if (page.file === "benchmarks.md") data.frontmatter.aside = false;  // its tables need the room
    data.frontmatter.head = [
      ["link", { rel: "canonical", href: SITE + urlOf(page) }],
      ["link", { rel: "alternate", type: "text/markdown", href: markdownOf(page) }],
    ];
  },
  markdown: { theme: code, anchor: { slugify: slug }, config: platelet },
  themeConfig: {
    siteTitle: "Platelet",
    logoLink: { link: "/", target: "_self" },
    nav: [
      { text: "Guide", link: "/", activeMatch: "^/(agents/|contracts/|databases/|interop/|lambda/|overview/)?$" },
      { text: "API", link: "/api/" },
      { text: "Benchmarks", link: "/benchmarks/" },
    ],
    sidebar: [...new Set(PAGES.map((page) => page.group))].map((group) => ({
      text: group, items: PAGES.filter((page) => page.group === group).map((page) => ({ text: page.label, link: `/${page.path}` })),
    })),
    outline: { level: [2, 3] },
    search: { provider: "local" },
    socialLinks: [{ icon: "github", link: GITHUB }],
    editLink: {
      text: "Edit this page on GitHub",
      // The reference is made from the docstrings. This function runs in the browser, so it can't use a name from outside.
      pattern: ({ filePath }) => `https://github.com/treyorr/platelet/${filePath === "reference.md" ? "tree/main/src/platelet" : `edit/main/docs/${filePath}`}`,
    },
  },
};
