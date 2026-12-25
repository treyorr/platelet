# Overnight log

Work on the roadmap (issue #2), branch `now-roadmap`. Newest state first; the log is at the end.

## State

- Suite: 16563 passed, 13 skipped (macOS). `blood test`: 59 of 59.
- CI: green on macOS arm64, Linux x86-64 and Linux arm64, with fuzzing, sanitizers and the check for old processors.
- PDS-H: all 22 run unmodified and match Polars at SF 0.01 and SF 1.

## Next step

Profile the queries that are still slower than Polars (q2, q9, q11, q16, q17, q20, q21, q22), one change at a time.

## PDS-H at SF 10

The ratios are platelet / Polars, so above 1 is worse. Apple M4, warm medians, Polars 2.2.0 streaming, one round of three runs on a machine that
is in use: rough numbers.

| | Polars ms | platelet ms | time, before | time, pushdown | time, reduced | memory, before | memory, pushdown | memory, reduced |
|---|--:|--:|--:|--:|--:|--:|--:|--:|
| q1 | 388 | 345 | 0.89 | 0.90 | 0.89 | 0.14 | 0.14 | 0.14 |
| q2 | 37 | 61 | 5.18 | 2.29 | 1.64 | 4.70 | 2.59 | 0.43 |
| q3 | 243 | 233 | 2.73 | 1.26 | 0.96 | 5.87 | 2.91 | 0.30 |
| q4 | 112 | 120 | 1.63 | 1.37 | 1.07 | 3.17 | 1.89 | 0.24 |
| q5 | 283 | 280 | 5.14 | 1.48 | 0.99 | 6.43 | 4.88 | 0.37 |
| q6 | 151 | 121 | 0.78 | 0.79 | 0.80 | 0.18 | 0.18 | 0.18 |
| q7 | 304 | 275 | 1.59 | 1.06 | 0.91 | 5.45 | 2.46 | 0.34 |
| q8 | 345 | 298 | 6.17 | 1.32 | 0.86 | 6.37 | 4.91 | 0.21 |
| q9 | 412 | 663 | 6.58 | 2.68 | 1.61 | 5.81 | 5.32 | 0.66 |
| q10 | 334 | 337 | 5.70 | 1.10 | 1.01 | 4.98 | 1.39 | 0.86 |
| q11 | 46 | 67 | 1.53 | 1.47 | 1.45 | 1.45 | 1.32 | 1.33 |
| q12 | 110 | 113 | 4.40 | 1.49 | 1.02 | 8.31 | 1.19 | 0.24 |
| q13 | 286 | 292 | 1.00 | 1.01 | 1.02 | 0.78 | 0.76 | 0.79 |
| q14 | 213 | 179 | 2.80 | 0.84 | 0.84 | 3.29 | 0.36 | 0.36 |
| q15 | 202 | 190 | 0.94 | 0.92 | 0.94 | 0.32 | 0.33 | 0.34 |
| q16 | 44 | 88 | 3.25 | 2.23 | 2.01 | 2.45 | 1.54 | 1.06 |
| q17 | 151 | 321 | 2.67 | 2.44 | 2.13 | 6.16 | 5.64 | 0.20 |
| q18 | 362 | 390 | 1.51 | 1.54 | 1.08 | 2.48 | 3.12 | 0.76 |
| q19 | 215 | 211 | 11.67 | 0.99 | 0.98 | 8.46 | 0.31 | 0.21 |
| q20 | 268 | 315 | 1.17 | 1.18 | 1.17 | 1.18 | 1.21 | 1.18 |
| q21 | 443 | 594 | 1.70 | 1.75 | 1.34 | 3.21 | 3.46 | 2.20 |
| q22 | 47 | 79 | 1.61 | 1.66 | 1.68 | 1.63 | 1.63 | 0.56 |
| total, geometric mean | 4999 | 5572 | 2.41 | 1.36 | 1.15 | 2.42 | 1.39 | 0.44 |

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
