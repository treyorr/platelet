// node build.mjs           writes dist/
// node build.mjs --images  also draws public/og.png and public/apple-touch-icon.png again, with the Chrome on this machine
import { createHash } from "node:crypto";
import { cpSync, mkdirSync, readFileSync, rmSync, writeFileSync } from "node:fs";
import { card, page } from "./src/page.mjs";

const at = (path) => new URL(path, import.meta.url);
const read = (path) => readFileSync(at(path), "utf8");
const FONTS = {
  "schibsted-grotesk": ["@fontsource-variable/schibsted-grotesk", "schibsted-grotesk-latin-wght-normal"],
  "commit-mono": ["@fontsource/commit-mono", "commit-mono-latin-400-normal"],
};

const css = read("src/style.css").replace(/\/\*[^]*?\*\//g, "").replace(/\s+/g, " ").trim();
const icon = `<!doctype html><style>body{margin:0;background:#0b0b0a}svg{display:block;width:180px}</style>${read("public/favicon.svg")}`;

// The images are committed, so a build needs no browser. The stamp stops it if they show older numbers or an older design.
const stamp = createHash("sha256").update(card({ css })).update(icon).digest("hex");
if (process.argv.includes("--images")) {
  const { chromium } = await import("playwright-core");
  const browser = await chromium.launch({ channel: "chrome" });
  const inline = css.replace(/\/fonts\/([\w-]+)\.woff2/g, (_, name) =>
    `data:font/woff2;base64,${readFileSync(at(`node_modules/${FONTS[name][0]}/files/${FONTS[name][1]}.woff2`)).toString("base64")}`);
  for (const [name, html, width, height] of [["og", card({ css: inline }), 1200, 630], ["apple-touch-icon", icon, 180, 180]]) {
    const tab = await browser.newPage({ viewport: { width, height } });
    await tab.setContent(html);
    await tab.evaluate(() => document.fonts.ready);
    await tab.screenshot({ path: at(`public/${name}.png`).pathname });
  }
  await browser.close();
  writeFileSync(at("src/images.sha256"), `${stamp}\n`);
} else if (read("src/images.sha256").trim() !== stamp) {
  throw new Error("the images are out of date: run `npm run images`");
}

rmSync(at("dist"), { recursive: true, force: true });
mkdirSync(at("dist/fonts"), { recursive: true });
cpSync(at("public"), at("dist"), { recursive: true });
for (const [name, [pack, file]] of Object.entries(FONTS)) {
  cpSync(at(`node_modules/${pack}/files/${file}.woff2`), at(`dist/fonts/${name}.woff2`));
  cpSync(at(`node_modules/${pack}/LICENSE`), at(`dist/fonts/${name}-OFL.txt`));
}
writeFileSync(at("dist/index.html"), page({ css, js: read("src/copy.js").trim(), code: read("src/example.py"), output: read("src/example.txt") }));
