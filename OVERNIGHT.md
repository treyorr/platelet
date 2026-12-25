# Overnight log

Work on the roadmap (issue #2), branch `now-roadmap`. Newest state first; the log is at the end.

## State

- Suite: 16638 passed, 13 skipped (macOS). `blood test`: 59 of 59.
- CI: green on macOS arm64, Linux x86-64 and Linux arm64, with fuzzing, sanitizers and the check for old processors.
- PDS-H: all 22 run unmodified and match Polars at SF 0.01 and SF 1.

## Next step

q9, q16, q20 and q22 are still slower than Polars. Then push the key test into the right side's own plan, below its group_by and joins, and probe without holding the left side.

## PDS-H at SF 10

The ratios are platelet / Polars, so above 1 is worse. Apple M4, warm medians, Polars 2.2.0 streaming, one round of three runs on a machine that
is in use: rough numbers.

| | Polars ms | platelet ms | time, before | time, pushdown | time, reduced | time, shared | memory, before | memory, pushdown | memory, reduced | memory, shared |
|---|--:|--:|--:|--:|--:|--:|--:|--:|--:|--:|
| q1 | 394 | 344 | 0.89 | 0.90 | 0.89 | 0.87 | 0.14 | 0.14 | 0.14 | 0.14 |
| q2 | 38 | 38 | 5.18 | 2.29 | 1.64 | 1.00 | 4.70 | 2.59 | 0.43 | 0.40 |
| q3 | 249 | 230 | 2.73 | 1.26 | 0.96 | 0.92 | 5.87 | 2.91 | 0.30 | 0.30 |
| q4 | 110 | 119 | 1.63 | 1.37 | 1.07 | 1.08 | 3.17 | 1.89 | 0.24 | 0.24 |
| q5 | 287 | 275 | 5.14 | 1.48 | 0.99 | 0.96 | 6.43 | 4.88 | 0.37 | 0.35 |
| q6 | 151 | 123 | 0.78 | 0.79 | 0.80 | 0.82 | 0.18 | 0.18 | 0.18 | 0.18 |
| q7 | 327 | 275 | 1.59 | 1.06 | 0.91 | 0.84 | 5.45 | 2.46 | 0.34 | 0.37 |
| q8 | 347 | 301 | 6.17 | 1.32 | 0.86 | 0.87 | 6.37 | 4.91 | 0.21 | 0.20 |
| q9 | 417 | 666 | 6.58 | 2.68 | 1.61 | 1.60 | 5.81 | 5.32 | 0.66 | 0.63 |
| q10 | 334 | 332 | 5.70 | 1.10 | 1.01 | 0.99 | 4.98 | 1.39 | 0.86 | 0.86 |
| q11 | 48 | 43 | 1.53 | 1.47 | 1.45 | 0.90 | 1.45 | 1.32 | 1.33 | 0.83 |
| q12 | 110 | 114 | 4.40 | 1.49 | 1.02 | 1.03 | 8.31 | 1.19 | 0.24 | 0.24 |
| q13 | 293 | 290 | 1.00 | 1.01 | 1.02 | 0.99 | 0.78 | 0.76 | 0.79 | 0.80 |
| q14 | 225 | 178 | 2.80 | 0.84 | 0.84 | 0.79 | 3.29 | 0.36 | 0.36 | 0.37 |
| q15 | 204 | 186 | 0.94 | 0.92 | 0.94 | 0.91 | 0.32 | 0.33 | 0.34 | 0.32 |
| q16 | 44 | 87 | 3.25 | 2.23 | 2.01 | 1.99 | 2.45 | 1.54 | 1.06 | 1.09 |
| q17 | 152 | 132 | 2.67 | 2.44 | 2.13 | 0.87 | 6.16 | 5.64 | 0.20 | 0.19 |
| q18 | 346 | 379 | 1.51 | 1.54 | 1.08 | 1.09 | 2.48 | 3.12 | 0.76 | 0.96 |
| q19 | 222 | 208 | 11.67 | 0.99 | 0.98 | 0.94 | 8.46 | 0.31 | 0.21 | 0.22 |
| q20 | 265 | 316 | 1.17 | 1.18 | 1.17 | 1.19 | 1.18 | 1.21 | 1.18 | 1.20 |
| q21 | 449 | 386 | 1.70 | 1.75 | 1.34 | 0.86 | 3.21 | 3.46 | 2.20 | 1.21 |
| q22 | 47 | 78 | 1.61 | 1.66 | 1.68 | 1.65 | 1.63 | 1.63 | 0.56 | 0.56 |
| total, geometric mean | 5058 | 5099 | 2.41 | 1.36 | 1.15 | 1.02 | 2.42 | 1.39 | 0.44 | 0.43 |

## To decide or do by hand

- `v0.1.0a1` is tagged already. The version has to be raised before a release; `release.yml` compares tag and version.
- `release.yml` publishes from the environment `pypi`. A required reviewer there would add a last look before a release.
- `pl.LazyFrame` is now another name for `pl.DataFrame`. The design left it out, but the PDS-H queries name it in their annotations and
  can't be imported without it.
- The Linux x86-64 wheel is 2.16 MB of the 2.2 MB limit.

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
