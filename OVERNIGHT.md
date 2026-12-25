# Overnight log

Work on the roadmap (issue #2), branch `now-roadmap`. Newest state first; the log is at the end.

## State

- Suite: 16965 passed, 13 skipped (macOS). `blood test`: 59 of 59.
- CI: green on macOS arm64, Linux x86-64 and Linux arm64, with fuzzing, sanitizers and the check for old processors.
- PDS-H: all 22 run unmodified and match Polars at SF 0.01 and SF 1.

## Next step

Publish the PDS-H table in docs/benchmarks.md, run the 25-query benchmark and every mutation, then file lists and globs (milestone 3).

## PDS-H at SF 10

The ratios are platelet / Polars, so above 1 is worse. Apple M4, warm medians, Polars 2.2.0 streaming, one round of three runs on a machine that
is in use: rough numbers.

| | Polars ms | platelet ms | time, before | time, pushdown | time, reduced | time, shared | time, now | memory, before | memory, pushdown | memory, reduced | memory, shared | memory, now |
|---|--:|--:|--:|--:|--:|--:|--:|--:|--:|--:|--:|--:|
| q1 | 393 | 347 | 0.89 | 0.90 | 0.89 | 0.87 | 0.88 | 0.14 | 0.14 | 0.14 | 0.14 | 0.14 |
| q2 | 38 | 38 | 5.18 | 2.29 | 1.64 | 1.00 | 1.00 | 4.70 | 2.59 | 0.43 | 0.40 | 0.43 |
| q3 | 250 | 233 | 2.73 | 1.26 | 0.96 | 0.92 | 0.93 | 5.87 | 2.91 | 0.30 | 0.30 | 0.30 |
| q4 | 111 | 119 | 1.63 | 1.37 | 1.07 | 1.08 | 1.07 | 3.17 | 1.89 | 0.24 | 0.24 | 0.24 |
| q5 | 286 | 279 | 5.14 | 1.48 | 0.99 | 0.96 | 0.97 | 6.43 | 4.88 | 0.37 | 0.35 | 0.34 |
| q6 | 154 | 120 | 0.78 | 0.79 | 0.80 | 0.82 | 0.78 | 0.18 | 0.18 | 0.18 | 0.18 | 0.19 |
| q7 | 302 | 280 | 1.59 | 1.06 | 0.91 | 0.84 | 0.93 | 5.45 | 2.46 | 0.34 | 0.37 | 0.34 |
| q8 | 339 | 300 | 6.17 | 1.32 | 0.86 | 0.87 | 0.88 | 6.37 | 4.91 | 0.21 | 0.20 | 0.22 |
| q9 | 414 | 463 | 6.58 | 2.68 | 1.61 | 1.60 | 1.12 | 5.81 | 5.32 | 0.66 | 0.63 | 0.63 |
| q10 | 337 | 331 | 5.70 | 1.10 | 1.01 | 0.99 | 0.98 | 4.98 | 1.39 | 0.86 | 0.86 | 0.90 |
| q11 | 45 | 42 | 1.53 | 1.47 | 1.45 | 0.90 | 0.94 | 1.45 | 1.32 | 1.33 | 0.83 | 0.84 |
| q12 | 113 | 114 | 4.40 | 1.49 | 1.02 | 1.03 | 1.01 | 8.31 | 1.19 | 0.24 | 0.24 | 0.24 |
| q13 | 292 | 292 | 1.00 | 1.01 | 1.02 | 0.99 | 1.00 | 0.78 | 0.76 | 0.79 | 0.80 | 0.79 |
| q14 | 214 | 183 | 2.80 | 0.84 | 0.84 | 0.79 | 0.85 | 3.29 | 0.36 | 0.36 | 0.37 | 0.37 |
| q15 | 203 | 189 | 0.94 | 0.92 | 0.94 | 0.91 | 0.93 | 0.32 | 0.33 | 0.34 | 0.32 | 0.32 |
| q16 | 44 | 63 | 3.25 | 2.23 | 2.01 | 1.99 | 1.44 | 2.45 | 1.54 | 1.06 | 1.09 | 0.64 |
| q17 | 149 | 133 | 2.67 | 2.44 | 2.13 | 0.87 | 0.89 | 6.16 | 5.64 | 0.20 | 0.19 | 0.19 |
| q18 | 358 | 366 | 1.51 | 1.54 | 1.08 | 1.09 | 1.02 | 2.48 | 3.12 | 0.76 | 0.96 | 0.75 |
| q19 | 219 | 213 | 11.67 | 0.99 | 0.98 | 0.94 | 0.97 | 8.46 | 0.31 | 0.21 | 0.22 | 0.21 |
| q20 | 273 | 169 | 1.17 | 1.18 | 1.17 | 1.19 | 0.62 | 1.18 | 1.21 | 1.18 | 1.20 | 0.14 |
| q21 | 446 | 370 | 1.70 | 1.75 | 1.34 | 0.86 | 0.83 | 3.21 | 3.46 | 2.20 | 1.21 | 1.11 |
| q22 | 49 | 60 | 1.61 | 1.66 | 1.68 | 1.65 | 1.22 | 1.63 | 1.63 | 0.56 | 0.56 | 0.55 |
| total, geometric mean | 5029 | 4700 | 2.41 | 1.36 | 1.15 | 1.02 | 0.95 | 2.42 | 1.39 | 0.44 | 0.43 | 0.37 |

## To decide or do by hand

- `v0.1.0a1` is tagged already. The version has to be raised before a release; `release.yml` compares tag and version.
- `release.yml` publishes from the environment `pypi`. A required reviewer there would add a last look before a release.
- `pl.LazyFrame` is now another name for `pl.DataFrame`. The design left it out, but the PDS-H queries name it in their annotations and
  can't be imported without it.
- The Linux x86-64 wheel is close to the 2.2 MB limit: see the log for its size. Compressing it with zopfli would save 4% more.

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
