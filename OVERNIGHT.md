# Overnight log

Work on the roadmap (issue #2), branch `now-roadmap`. Newest state first; the log is at the end.

## State

- Suite: 17039 passed, 13 skipped (macOS). `blood test`: 61 of 61.
- CI: green for `5ff8d19` on macOS arm64, Linux x86-64 and Linux arm64, with fuzzing, sanitizers and the check for old processors. Wheels: x86-64
  2,020,392 bytes, arm64 1,928,902, macOS 1,940,393 (limit 2,200,000).
- All 16 items of "Now" in issue #2 are on this branch and verified. Their boxes aren't ticked, since nothing is merged.
- PDS-H: all 22 run unmodified and match Polars at SF 0.01 and SF 1.

## Next step

All items of "Now" are done and verified, and so are streaming sinks and the memory limit from "Next". What is next on the roadmap: `explain(analyze=True)`, then `order_by` for windows.

## PDS-H at SF 10

The ratios are platelet / Polars, so above 1 is worse. Apple M4, warm medians, Polars 2.2.0 streaming. The two "now" columns, the milliseconds and
the last column (scale factor 1) are the published numbers: three rounds of five runs. The columns between are from single rounds, so they are rough.

| | Polars ms | platelet ms | time, before | time, pushdown | time, reduced | time, shared | time, now | memory, before | memory, pushdown | memory, reduced | memory, shared | memory, now | SF 1, time now |
|---|--:|--:|--:|--:|--:|--:|--:|--:|--:|--:|--:|--:|--:|
| q1 | 388 | 346 | 0.89 | 0.90 | 0.89 | 0.87 | 0.89 | 0.14 | 0.14 | 0.14 | 0.14 | 0.13 | 0.96 |
| q2 | 37 | 36 | 5.18 | 2.29 | 1.64 | 1.00 | 0.98 | 4.70 | 2.59 | 0.43 | 0.40 | 0.33 | 0.91 |
| q3 | 245 | 217 | 2.73 | 1.26 | 0.96 | 0.92 | 0.89 | 5.87 | 2.91 | 0.30 | 0.30 | 0.29 | 1.03 |
| q4 | 111 | 118 | 1.63 | 1.37 | 1.07 | 1.08 | 1.06 | 3.17 | 1.89 | 0.24 | 0.24 | 0.23 | 1.16 |
| q5 | 286 | 263 | 5.14 | 1.48 | 0.99 | 0.96 | 0.92 | 6.43 | 4.88 | 0.37 | 0.35 | 0.35 | 1.19 |
| q6 | 153 | 121 | 0.78 | 0.79 | 0.80 | 0.82 | 0.79 | 0.18 | 0.18 | 0.18 | 0.18 | 0.17 | 0.83 |
| q7 | 307 | 265 | 1.59 | 1.06 | 0.91 | 0.84 | 0.86 | 5.45 | 2.46 | 0.34 | 0.37 | 0.33 | 1.07 |
| q8 | 339 | 287 | 6.17 | 1.32 | 0.86 | 0.87 | 0.85 | 6.37 | 4.91 | 0.21 | 0.20 | 0.19 | 0.99 |
| q9 | 418 | 448 | 6.58 | 2.68 | 1.61 | 1.60 | 1.07 | 5.81 | 5.32 | 0.66 | 0.63 | 0.62 | 1.21 |
| q10 | 336 | 304 | 5.70 | 1.10 | 1.01 | 0.99 | 0.90 | 4.98 | 1.39 | 0.86 | 0.86 | 0.72 | 1.28 |
| q11 | 46 | 38 | 1.53 | 1.47 | 1.45 | 0.90 | 0.83 | 1.45 | 1.32 | 1.33 | 0.83 | 0.80 | 0.86 |
| q12 | 109 | 98 | 4.40 | 1.49 | 1.02 | 1.03 | 0.90 | 8.31 | 1.19 | 0.24 | 0.24 | 0.23 | 1.02 |
| q13 | 290 | 291 | 1.00 | 1.01 | 1.02 | 0.99 | 1.00 | 0.78 | 0.76 | 0.79 | 0.80 | 0.76 | 1.13 |
| q14 | 216 | 175 | 2.80 | 0.84 | 0.84 | 0.79 | 0.81 | 3.29 | 0.36 | 0.36 | 0.37 | 0.33 | 0.90 |
| q15 | 203 | 187 | 0.94 | 0.92 | 0.94 | 0.91 | 0.92 | 0.32 | 0.33 | 0.34 | 0.32 | 0.31 | 0.93 |
| q16 | 44 | 44 | 3.25 | 2.23 | 2.01 | 1.99 | 0.98 | 2.45 | 1.54 | 1.06 | 1.09 | 0.61 | 1.25 |
| q17 | 151 | 130 | 2.67 | 2.44 | 2.13 | 0.87 | 0.86 | 6.16 | 5.64 | 0.20 | 0.19 | 0.18 | 0.87 |
| q18 | 359 | 384 | 1.51 | 1.54 | 1.08 | 1.09 | 1.07 | 2.48 | 3.12 | 0.76 | 0.96 | 0.75 | 1.11 |
| q19 | 216 | 203 | 11.67 | 0.99 | 0.98 | 0.94 | 0.94 | 8.46 | 0.31 | 0.21 | 0.22 | 0.19 | 1.07 |
| q20 | 270 | 165 | 1.17 | 1.18 | 1.17 | 1.19 | 0.61 | 1.18 | 1.21 | 1.18 | 1.20 | 0.13 | 0.70 |
| q21 | 450 | 371 | 1.70 | 1.75 | 1.34 | 0.86 | 0.82 | 3.21 | 3.46 | 2.20 | 1.21 | 1.12 | 1.08 |
| q22 | 48 | 53 | 1.61 | 1.66 | 1.68 | 1.65 | 1.10 | 1.63 | 1.63 | 0.56 | 0.56 | 0.52 | 1.18 |
| total, geometric mean | 5025 | 4544 | 2.41 | 1.36 | 1.15 | 1.02 | 0.90 | 2.42 | 1.39 | 0.44 | 0.43 | 0.35 | 1.02 |

## To decide or do by hand

- `v0.1.0a1` is tagged already. The version has to be raised before a release; `release.yml` compares tag and version.
- `release.yml` publishes from the environment `pypi`. A required reviewer there would add a last look before a release.
- `pl.LazyFrame` is now another name for `pl.DataFrame`. The design left it out, but the PDS-H queries name it in their annotations and
  can't be imported without it.
- `--opt 2` for the engine would take another 4% off the wheels, and made PDS-H about 1% slower on the M4. It isn't used.
- Until a release has Linux wheels, `docs/start.md` and `docs/lambda.md` say that 0.1.0a1 on PyPI is for macOS only. Take both sentences
  out with that release. PyPI also has an empty `0.0.1a0`, which pip installs on Linux when no version is asked for: consider yanking it.
- The docs pages are built by `site/build.mjs` into `dist/docs/`. Nothing deploys them; the README links to https://platelet.dev/docs/.

## Known gaps

- Two memory tests in `tests/test_sharing.py` measure nothing on Linux.
- `csrc/memory.c` is left out of the sanitizer build.
- The suite can't run on Python 3.10, because Polars 2.2.0 needs 3.11. `tests/guard.py` runs there with a smoke test.

## Log

1. Linux and releases: builds, CI, `release.yml`, the import error on old processors, README. A CSV bug that fuzzing found: `"x"\r,y` lost a byte.
2. `pl.sum/min/max/mean`, `not_`, `GroupBy.len`, `pl.col.name`, `pl.LazyFrame`, and the PDS-H benchmark and tests.
3. `Expr.filter` in aggregates and `Expr.unique`. All 22 PDS-H queries run.
4. Filters move below joins and sorts (`engine/exec/early.blood`). SF 10: geometric mean of time 2.41 to 1.36, of memory 2.42 to 1.39.
5. Joins test one side for the keys of the other before holding it (`engine/exec/lighten.blood`). SF 10: time 1.36 to 1.15, memory 1.39 to 0.44.
6. What a plan has twice runs once (`engine/exec/shared.blood`), and key bitmaps are sized by the rows that ask. SF 10: time 1.15 to 1.02. `PLATELET_SYMBOLS=1` keeps function names in the build, for profilers.
7. `153bf83`, `39fcb10`: the keys of a join's left side move into the plan of its right side (q17 0.88, q20 0.63); hashes blanked in the binary, because the x86-64 wheel had grown to 2,207,046 bytes; `n_unique` of groups by a table of pairs (q16 88 to 63 ms); a filtered file that a plan has twice is read once (q22 78 to 59 ms). At SF 10 no query is slower than 1.44 times Polars.
8. Inputs of less than 2 million rows are cut into smaller units, so that small files keep more processors busy: PDS-H at SF 1 went from 1.20 to 1.04 times Polars, SF 10 from 0.95 to 0.92. docs/benchmarks.md lists all 22 queries at both sizes, losses included; the README says what the 25 queries cover. The only query above 1.5 is q16 at SF 1 (1.81).
9. `c1cf42f`: the test of many columns measures processor time, because CI's Macs are shared. The next commit: `scan_parquet` and `scan_csv` take lists, wildcards, bytes and open files. 64 files of a million rows each take 0.10 s and 98 MB, one file 47 MB; Polars takes 0.12 s. Fuzzed with files cut at random (6000 checks).
10. `__arrow_c_schema__` and arrays of structs, so DuckDB and others read frames without pyarrow, both ways; `_repr_html_`; docs site at `/docs/` (start, API from the docstrings, Lambda, databases), whose examples run in the suite. The run of all 58 mutations on `4d50305` caught 57; `deaf_index` has a test now.
11. Streaming sinks: writing lineitem at SF 10 (1.8 GB) again takes 850 MB at most instead of 2,340 (Polars: 1,300) and 4.8 to 7.9 s as before (Polars 5.4 to 5.8); a tenth of it as CSV 237 MB instead of 794 (Polars: 960). The peak stays at 1,000 MB for 2.5 GB of output. CI is green for everything under "Now": macOS, both Linuxes, sanitizers, fuzzing, site.
12. **Memory limit and memory that goes back.** `pl.set_memory_limit(bytes)` and `PLATELET_MEMORY_LIMIT`; a query that is over stops with a `MemoryLimitError` (also a `MemoryError`). Checked with the 22 PDS-H queries under 33 limits each at SF 1 and 16 at SF 10, 1,078 runs: each gave the right answer or the error, none left memory behind, and the most over the limit was 130 MB (mostly 10 to 30). The limit doesn't count blocks below 128 KiB or memory shared with NumPy or Arrow. Found on the way: after a fork (any `subprocess.run`), macOS ignored that freed memory was no longer needed, so 2.5 GB stayed ours; fixed. A busy process now gives back what nobody wanted for ten seconds. 5 new mutations, all caught. **The CI of the streaming sinks had failed**: the x86-64 wheel was 2,208,468 bytes, 8 KB over the limit. The cause was `std`'s sort, compiled 30 times to order the parts of a query; placing them without a sort takes about 150 KB off a wheel, at the same speed (1.004).
13. **No query is above 1.3 times Polars any more.** q16 at SF 1 was the last one over the target of 1.5 (1.81). Two general causes: a test such as `contains` ran for every row of a column that has a dictionary, and now runs once per entry (counting such rows: 2.1 to 0.18 ms); and a sort of fewer than 65,536 rows ran on one thread, and now is cut into ranges from 4,096 rows on (16,000 to 130,000 rows: 1.2 to 3.9 times faster, others unchanged). q16 is at 1.25 now. Published numbers taken again, three rounds of five runs: SF 10 time 0.90 (was 0.92), memory 0.35, faster in 17 of 22; SF 1 time 1.02 (was 1.04), memory 0.50, worst q10 with 1.28. The README and docs/benchmarks.md say so. 4 new mutations, all caught; 16,000 fuzz cases passed. Size of the wheels with the memory limit: x86-64 2,015,606, arm64 1,927,553, macOS 1,936,150 bytes.
