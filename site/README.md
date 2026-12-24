# platelet.dev

One static page. `build.mjs` fills the template in `src/page.mjs` and writes `dist/`. The page makes no requests to other sites, and works without JavaScript except for the copy button.

```
npm ci
npm run build      # writes dist/
npm run preview    # serves it at http://127.0.0.1:4173
```

**Numbers** come from `../bench/results.json`, and `src/data.mjs` formats them. The build stops if they differ from the tables in `../README.md`.

**The example** is `src/example.py`. After changing it, or the engine, run `npm run example`: it runs the code on the built engine and saves the output.

**The images**, `public/og.png` and `public/apple-touch-icon.png`, are drawn from the same template and data. The build stops when they are out of date. `npm run images` draws them again; it needs Chrome.

**To deploy**, upload `dist/` to any static host, at the root of the domain. The build reads files outside this directory, so it needs the whole repository. It needs Node 22 or later.

The fonts are Schibsted Grotesk and Commit Mono, both under the SIL Open Font License. Their licenses are published beside them in `dist/fonts/`.
