# platelet.dev

A landing page and the docs. `build.mjs` fills the template in `src/page.mjs` and writes `dist/`. No page makes requests to other sites. Without JavaScript they show the same content, without the search and the buttons.

```
npm ci
npm run build      # writes dist/
npm run preview    # serves it at http://127.0.0.1:4173
```

**The docs** at `/docs/` are the Markdown files of `../docs`, which read well on GitHub too. [VitePress](https://vitepress.dev) makes the pages; `.vitepress/` has its configuration, colours and the button that copies a page. `npm run docs` serves them while you write, without the files for agents. A new file needs a line in `PAGES` of `src/manual.mjs`. `reference.md` is written by `python docs/reference.py` from the docstrings, and `tests/test_readme.py` checks that it is current and runs the examples of the others.

**For agents**, the build writes each page as Markdown (`/docs/api/` is `/docs/api.md` too), and `/llms.txt` and `/llms-full.txt`. Their rules are `../docs/agents.md`, whose examples and table of replacements are tested. The line under the install command copies `PROMPT` in `src/page.mjs`.

**The build stops** at a dead link or anchor in any page or file for agents, and if the search doesn't know a page.

**Numbers** come from `../bench/results.json`, and for the 22 analytics queries (PDS-H at scale factor 10) from `../bench/pdsh-sf10.json`, and `src/data.mjs` formats them. The build stops if a number on the page differs from the tables in `../docs/benchmarks.md`. The multiples are against Polars, rounded down, and to a tenth if they are below 3. DuckDB and pandas come from `../bench/others-sf10.json`, where pandas ran out of memory in some of the queries.

**The examples** are `src/example.py`, `src/contract.py` and `src/large.py`, which shows no output. The memory beside the last one comes from the table under "New in 0.5.0" in the docs. After changing one of the first two, or the engine, run `npm run example`: it runs them on the built engine, as the Python prompt does, and saves the output. `src/highlight.mjs` colours the code at build time.

**The drawings** are code.

- `src/living.ts` draws the platelet: one outline around a body and its arms, and dots that stick to its skin. The launch video draws the same platelet, from the same seed, with a longer version of this module.
- `src/poses.mjs` says what the platelet does: it rides the wave at the top, holds the result, holds back the crowd at the end, and sits on its name in the share image. On a narrow screen, the last two scenes of the page are mirrored at the diagonal, which keeps the light at the upper left.
- `src/wave.mjs` draws the wave: lines between a few hand-placed profiles, which split where the water widens, and a crest that breaks into red cells. `CLAWS` and `STRIPES` give it its shape and its bulk. The scene has layers, because the script moves the drops, the platelet and the water in front of it.
- `src/engrave.mjs` cuts the lines into the red cells of the ending and the bars, and `src/crowd.mjs` pushes the crowd of the ending together. Only the build uses these and the wave.
- `src/motion.js` moves the platelets. One that is in view stirs for 1.6 seconds every 9 seconds and stands still in between, so that a slow phone has little to do.

The build draws the first frame of everything, so the page is complete without the script and with reduced motion. The bars of the benchmarks are to scale, and grow once when they come into view.

**The images** in `public/`, which are the share image and the icons, are drawn from the same code. The build stops when they are out of date (with `DRAFT=1` it only warns). `npm run images` draws them again; it needs Chrome.

**The sounds** are made in `src/sound.js`, from noise and oscillators. A limiter keeps them below -18 dBFS. They are on by default, but nothing can sound before the first click or key press, and the button at the top turns them off for good.

**To deploy**, upload `dist/` to any static host, at the root of the domain. The build reads files outside this directory, so it needs the whole repository. It needs Node 22.18 or later, which runs TypeScript as it is.

The fonts are Gloock and Commit Mono, and Inter in the docs, all under the SIL Open Font License. For the landing page, the build cuts them down to the characters that it shows. If the script shows new text, set it with `textContent = "..."`, because that is where the build looks for it. Their licenses are published beside them in `dist/fonts/`.
