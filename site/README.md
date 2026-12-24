# platelet.dev

One static page. `build.mjs` fills the template in `src/page.mjs` and writes `dist/`. The page makes no requests to other sites. Without JavaScript it shows the same content, and all three install commands.

```
npm ci
npm run build      # writes dist/
npm run preview    # serves it at http://127.0.0.1:4173
```

**Numbers** come from `../bench/results.json`, and `src/data.mjs` formats them. The build stops if they differ from the tables in `../docs/benchmarks.md`.

**The example** is `src/example.py`. After changing it, or the engine, run `npm run example`: it runs the code on the built engine and saves the output.

**The drawings** are code. `src/cell.mjs` draws the platelet, and `src/engrave.mjs` cuts the lines into the red cells and the bars at build time. Areas and lengths are to scale.

**The images** in `public/` are drawn from the same template and data. The build stops when they are out of date. `npm run images` draws them again; it needs Chrome.

**The sounds** are made in `src/sound.js`, from noise and oscillators. A limiter keeps them below -18 dBFS. They are on by default, but nothing can sound before the first click or key press, and the button at the top turns them off for good.

**To deploy**, upload `dist/` to any static host, at the root of the domain. The build reads files outside this directory, so it needs the whole repository. It needs Node 22 or later.

The fonts are Gloock and Commit Mono, both under the SIL Open Font License, cut down to the characters that the page can need. Their licenses are published beside them in `dist/fonts/`.
