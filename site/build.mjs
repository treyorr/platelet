// node build.mjs           writes dist/
// node build.mjs --images  also draws the images in public/ again, with the Chrome on this machine
import { buildSync } from "esbuild";
import { createHash } from "node:crypto";
import { cpSync, mkdirSync, readFileSync, rmSync, writeFileSync } from "node:fs";
import subsetFont from "subset-font";
import { docs } from "./src/docs.mjs";
import { card, icon, page, styled } from "./src/page.mjs";

const at = (path) => new URL(path, import.meta.url);
const read = (path) => readFileSync(at(path), "utf8");
const FONTS = { gloock: "gloock-latin-400-normal", "commit-mono": "commit-mono-latin-400-normal" };

const sheet = (path) => read(path).replace(/\/\*[^]*?\*\//g, "").replace(/\s+/g, " ").trim();
const css = styled(sheet("src/style.css"));
const js = buildSync({ entryPoints: [at("src/main.js").pathname], bundle: true, minify: true, format: "iife", target: "es2022", write: false }).outputFiles[0].text.trim();
const html = page({ css, js, code: read("src/example.py"), output: read("src/example.txt") });

// The fonts keep the characters that the page shows, all digits, and the strings that the script and the style sheet show.
const texts = (from, pattern) => [...from.matchAll(pattern)].map((match) => match.slice(1).join("").replace(/<[^>]+>/g, "")).join("");
const TEXT = {
  gloock: texts(html, /<(?:h1|h2|li)\b[^>]*>(.*?)<\/(?:h1|h2|li)>|<p class="(?:lede|line|less)">(.*?)<\/p>|class="who">(.*?)</g),
  "commit-mono": texts(html.replace(/<(style|script|svg)\b.*?<\/\1>/gs, ""), />([^<]+)/g)
    + texts(read("src/main.js").split("\n").filter((line) => line.includes("textContent = ")).join() + css.match(/content: "[^"]*"/g).join(), /"([^"]*)"|`([^`]*)`/g) + "0123456789",
};
const ENTITIES = { "&nbsp;": "\u00a0", "&quot;": '"', "&gt;": ">", "&lt;": "<", "&amp;": "&" };
const plain = (text) => text.replace(/&\w+;/g, (entity) => ENTITIES[entity]).replace(/\$\{[^}]*\}|\\u\w{4}|\n/g, "") + "\u00a0";
const subsets = async (text, clean = (shown) => shown) => Object.fromEntries(await Promise.all(Object.entries(FONTS).map(async ([name, file]) =>
  [name, await subsetFont(readFileSync(at(`node_modules/@fontsource/${name}/files/${file}.woff2`)), clean(text[name]), { targetFormat: "woff2" })])));
const fonts = await subsets(TEXT, plain);
// The docs pages show far more characters, so they have fonts of their own, and the landing page's stay small.
const manual = docs(sheet("src/docs.css"));
const manualFonts = await subsets(manual.text);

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
for (const [name, font] of Object.entries(manualFonts)) writeFileSync(at(`dist/fonts/${name}-docs.woff2`), font);
for (const { url, html } of manual.pages) {
  mkdirSync(at(`dist${url}`), { recursive: true });
  writeFileSync(at(`dist${url}index.html`), html);
}
