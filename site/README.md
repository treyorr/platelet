# platelet.dev

A landing page and the docs. `build.mjs` fills the template in `src/page.mjs` and writes `dist/`. Each page makes no requests to other sites. Without JavaScript it shows the same content.

```
npm ci
npm run build      # writes dist/
npm run preview    # serves it at http://127.0.0.1:4173
```

**The docs** at `/docs/` are the Markdown files `start.md`, `reference.md`, `lambda.md` and `databases.md` in `../docs`, so they read on GitHub too. `src/docs.mjs` turns them into pages, styled by `src/docs.css`. It knows only the Markdown that they use, and the build stops at anything else and at a dead link or anchor. `reference.md` is written by `python docs/reference.py` from the docstrings, and `tests/test_readme.py` checks that it is current and runs the examples of the others. The docs have their own, larger subsets of the fonts, and no script.

**Numbers** come from `../bench/results.json`, and for PDS-H from `../bench/pdsh-sf10.json`, and `src/data.mjs` formats them. The build stops if a number on the page differs from the tables in `../docs/benchmarks.md`. Every row of the benchmarks shows pandas, Polars and platelet, except PDS-H, which has no pandas version; its multiple is against Polars, rounded down, and to a tenth if it is below 3. Import times are shown to a tenth of a millisecond, and the docs round them to whole ones.

**The example** is `src/example.py`. After changing it, or the engine, run `npm run example`: it runs the code on the built engine, as the Python prompt does, and saves the output. `src/highlight.mjs` colours the code at build time.

**The drawings** are code.

- `src/living.ts` draws the platelet: one outline around a body and its arms, and dots that stick to its skin. The launch video draws the same platelet, from the same seed, with a longer version of this module.
- `src/poses.mjs` says what the platelet does: it sits in the hero, holds the result, holds back the crowd at the end, and sits on its name in the share image. On a narrow screen, the last two scenes of the page are mirrored at the diagonal, which keeps the light at the upper left.
- `src/engrave.mjs` cuts the lines into the red cells and the bars, and `src/crowd.mjs` pushes the crowd of the ending together. Only the build uses them.
- `src/motion.js` moves the platelets. One that is in view stirs for 1.6 seconds every 9 seconds and stands still in between, so that a slow phone has little to do.

The build draws the first frame of everything, so the page is complete without the script and with reduced motion. Areas and lengths in the hero and in the benchmarks are to scale: the build sizes the platelet by the area of its drawing, arms included.

**The images** in `public/`, which are the share image and the icons, are drawn from the same code. The build stops when they are out of date (with `DRAFT=1` it only warns). `npm run images` draws them again; it needs Chrome.

**The sounds** are made in `src/sound.js`, from noise and oscillators. A limiter keeps them below -18 dBFS. They are on by default, but nothing can sound before the first click or key press, and the button at the top turns them off for good.

**To deploy**, upload `dist/` to any static host, at the root of the domain. The build reads files outside this directory, so it needs the whole repository. It needs Node 22.18 or later, which runs TypeScript as it is.

The fonts are Gloock and Commit Mono, both under the SIL Open Font License, cut down by the build to the characters that the page shows. If the script shows new text, set it with `textContent = "..."`, because that is where the build looks for it. Their licenses are published beside them in `dist/fonts/`.
