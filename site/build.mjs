// node build.mjs           writes dist/
// node build.mjs --images  also draws the images in public/ again, with the Chrome on this machine
import { buildSync } from "esbuild";
import { createHash } from "node:crypto";
import { cpSync, mkdirSync, readFileSync, rmSync, writeFileSync } from "node:fs";
import subsetFont from "subset-font";
import { card, icon, page, styled } from "./src/page.mjs";

const at = (path) => new URL(path, import.meta.url);
const read = (path) => readFileSync(at(path), "utf8");
const FONTS = { gloock: "gloock-latin-400-normal", "commit-mono": "commit-mono-latin-400-normal" };

const css = styled(read("src/style.css").replace(/\/\*[^]*?\*\//g, "").replace(/\s+/g, " ").trim());
const touch = `<!doctype html><style>body{margin:0}svg{display:block;width:180px}</style>${icon(1)}`;

// The fonts keep the characters that a page like this can need.
const TEXT = `${Array.from({ length: 95 }, (_, i) => String.fromCharCode(32 + i)).join("")}\u00a0…’“”×`;
const fonts = Object.fromEntries(await Promise.all(Object.entries(FONTS).map(async ([name, file]) =>
  [name, await subsetFont(readFileSync(at(`node_modules/@fontsource/${name}/files/${file}.woff2`)), TEXT, { targetFormat: "woff2" })])));

// The images are committed, so a build needs no browser. The stamp stops it if they show older numbers or an older design.
const stamp = createHash("sha256").update(card({ css })).update(touch).update(icon(0)).digest("hex");
if (process.argv.includes("--images")) {
  const { chromium } = await import("playwright-core");
  const browser = await chromium.launch({ channel: "chrome" });
  const inline = css.replace(/\/fonts\/([\w-]+)\.woff2/g, (_, name) => `data:font/woff2;base64,${fonts[name].toString("base64")}`);
  for (const [name, html, width, height] of [["og", card({ css: inline }), 1200, 630], ["apple-touch-icon", touch, 180, 180]]) {
    const tab = await browser.newPage({ viewport: { width, height } });
    await tab.setContent(html);
    await tab.evaluate(() => document.fonts.ready);
    await tab.screenshot({ path: at(`public/${name}.png`).pathname });
  }
  await browser.close();
  writeFileSync(at("public/favicon.svg"), icon(0));
  writeFileSync(at("public/favicon-held.svg"), icon(1));
  writeFileSync(at("src/images.sha256"), `${stamp}\n`);
} else if (read("src/images.sha256").trim() !== stamp) {
  if (process.env.DRAFT) console.warn("the images are out of date");
  else throw new Error("the images are out of date: run `npm run images`");
}

const js = buildSync({ entryPoints: [at("src/main.js").pathname], bundle: true, minify: true, format: "iife", target: "es2022", write: false }).outputFiles[0].text.trim();
rmSync(at("dist"), { recursive: true, force: true });
mkdirSync(at("dist/fonts"), { recursive: true });
cpSync(at("public"), at("dist"), { recursive: true });
for (const [name, font] of Object.entries(fonts)) {
  writeFileSync(at(`dist/fonts/${name}.woff2`), font);
  cpSync(at(`node_modules/@fontsource/${name}/LICENSE`), at(`dist/fonts/${name}-OFL.txt`));
}
writeFileSync(at("dist/index.html"), page({ css, js, code: read("src/example.py"), output: read("src/example.txt") }));
