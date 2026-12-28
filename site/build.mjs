// node build.mjs           writes dist/
// node build.mjs --images  also draws the images in public/ again, with the Chrome on this machine
import { buildSync } from "esbuild";
import { createHash } from "node:crypto";
import { cpSync, mkdirSync, readFileSync, readdirSync, rmSync, writeFileSync } from "node:fs";
import subsetFont from "subset-font";
import { build } from "vitepress";
import { mb, download } from "./src/data.mjs";
import { PAGES, check, llms, markdown, markdownOf, urlOf } from "./src/manual.mjs";
import { card, icon, page, styled } from "./src/page.mjs";

const at = (path) => new URL(path, import.meta.url);
const read = (path) => readFileSync(at(path), "utf8");
const FONTS = { gloock: "gloock-latin-400-normal", "commit-mono": "commit-mono-latin-400-normal" };

const sheet = (path) => read(path).replace(/\/\*[^]*?\*\//g, "").replace(/\s+/g, " ").trim();
const css = styled(sheet("src/style.css"));
const js = buildSync({ entryPoints: [at("src/main.js").pathname], bundle: true, minify: true, format: "iife", target: "es2022", write: false }).outputFiles[0].text.trim();
const html = page({ css, js, code: read("src/example.py"), output: read("src/example.txt"), contract: read("src/contract.py"), rows: JSON.parse(read("src/contract.json")), large: read("src/large.py") });

// The fonts keep the characters that the page shows, all digits, and the strings that the script and the style sheet show.
const texts = (from, pattern) => [...from.matchAll(pattern)].map((match) => match.slice(1).join("").replace(/<[^>]+>/g, "")).join("");
const TEXT = {
  gloock: texts(html, /<(?:h1|h2)\b[^>]*>(.*?)<\/(?:h1|h2)>|<p class="(?:lede|line|less)">(.*?)<\/p>|class="who">(.*?)</g),
  "commit-mono": texts(html.replace(/<(style|script|svg)\b.*?<\/\1>/gs, ""), />([^<]+)/g)
    + texts(read("src/main.js").split("\n").filter((line) => line.includes("textContent = ")).join() + css.match(/content: "[^"]*"/g).join(), /"([^"]*)"|`([^`]*)`/g) + "0123456789",
};
const ENTITIES = { "&nbsp;": "\u00a0", "&quot;": '"', "&gt;": ">", "&lt;": "<", "&amp;": "&" };
const plain = (text) => text.replace(/&\w+;/g, (entity) => ENTITIES[entity]).replace(/\$\{[^}]*\}|\\u\w{4}|\n/g, "") + "\u00a0";
const fonts = Object.fromEntries(await Promise.all(Object.entries(FONTS).map(async ([name, file]) =>
  [name, await subsetFont(readFileSync(at(`node_modules/@fontsource/${name}/files/${file}.woff2`)), plain(TEXT[name]), { targetFormat: "woff2" })])));

// The images are committed, so a build needs no browser. The stamp stops it if they show an older design.
const touch = `<!doctype html><style>body{margin:0}svg{display:block;width:180px}</style>${icon({ dotted: true })}`;
const icons = { favicon: icon(), "favicon-held": icon({ held: true }) };
const stamp = createHash("sha256").update(JSON.stringify([card(), touch, icons])).digest("hex");
if (process.argv.includes("--images")) {
  const { chromium } = await import("playwright-core");
  const browser = await chromium.launch({ channel: "chrome" });
  for (const [name, drawing, width, height] of [["og", card(`data:font/woff2;base64,${fonts.gloock.toString("base64")}`), 1200, 630], ["apple-touch-icon", touch, 180, 180]]) {
    const tab = await browser.newPage({ viewport: { width, height } });
    await tab.setContent(drawing);
    await tab.evaluate(() => document.fonts.ready);
    await tab.screenshot({ path: at(`public/${name}.png`).pathname });
  }
  await browser.close();
  for (const [name, svg] of Object.entries(icons)) writeFileSync(at(`public/${name}.svg`), svg);
  writeFileSync(at("src/images.sha256"), `${stamp}\n`);
} else if (read("src/images.sha256").trim() !== stamp) {
  if (process.env.DRAFT) console.warn("the images are out of date");
  else throw new Error("the images are out of date: run `npm run images`");
}

rmSync(at("dist"), { recursive: true, force: true });
mkdirSync(at("dist/fonts"), { recursive: true });
cpSync(at("public"), at("dist"), { recursive: true });
for (const [name, font] of Object.entries(fonts)) {
  writeFileSync(at(`dist/fonts/${name}.woff2`), font);
  cpSync(at(`node_modules/@fontsource/${name}/LICENSE`), at(`dist/fonts/${name}-OFL.txt`));
}
writeFileSync(at("dist/index.html"), html);

// The docs, with fonts of their own, and what they are for agents.
await build(at(".").pathname);
cpSync(at("node_modules/@fontsource-variable/inter/LICENSE"), at("dist/fonts/inter-OFL.txt"));
for (const one of PAGES) writeFileSync(at(`dist${markdownOf(one)}`), markdown(one));
const summary = `A small, fast DataFrame library for Python with the core of the Polars API under the same names. It is lazy and streams files, is a ${mb(download.platelet)} download, and has no dependencies.`;
for (const [name, text] of Object.entries(llms(summary))) writeFileSync(at(`dist/${name}`), text);

const files = readdirSync(at("dist"), { recursive: true, withFileTypes: true }).filter((one) => one.isFile()).map((one) => `${one.parentPath}/${one.name}`);
const root = at("dist").pathname;
const index = files.filter((path) => path.includes("@localSearchIndex")).map((path) => readFileSync(path, "utf8")).join();
for (const one of PAGES) if (!index.includes(`"${urlOf(one)}#`)) throw new Error(`the search doesn't find ${urlOf(one)}`);
check(new Map(files.map((path) => [path.slice(root.length), /\.(html|md|txt)$/.test(path) ? readFileSync(path, "utf8") : ""])));
