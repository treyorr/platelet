# Overnight log

Work on the roadmap (issue #2), branch `now-roadmap`. Newest state first; the log is at the end.

## State

- Suite: 16032 passed, 13 skipped (macOS). `blood test`: 59 of 59.
- CI: green on macOS arm64, Linux x86-64 and Linux arm64, with fuzzing, sanitizers and the check for old processors.
- PDS-H: all 22 run unmodified and match Polars at SF 0.01 and SF 1.

## Next step

The rest of the join planner: reduce the larger side of a join by the keys of the other, and probe without holding the left side.

## PDS-H at SF 10

platelet / Polars, so above 1 is worse. Apple M4, warm medians, Polars 2.2.0 streaming, one round of three runs: rough numbers.

| | time before | filters first | memory before | filters first |
|---|--:|--:|--:|--:|
| q1 | 0.89 | 0.90 | 0.14 | 0.14 |
| q2 | 5.18 | 2.29 | 4.70 | 2.59 |
| q3 | 2.73 | 1.26 | 5.87 | 2.91 |
| q4 | 1.63 | 1.37 | 3.17 | 1.89 |
| q5 | 5.14 | 1.48 | 6.43 | 4.88 |
| q6 | 0.78 | 0.79 | 0.18 | 0.18 |
| q7 | 1.59 | 1.06 | 5.45 | 2.46 |
| q8 | 6.17 | 1.32 | 6.37 | 4.91 |
| q9 | 6.58 | 2.68 | 5.81 | 5.32 |
| q10 | 5.70 | 1.10 | 4.98 | 1.39 |
| q11 | 1.53 | 1.47 | 1.45 | 1.32 |
| q12 | 4.40 | 1.49 | 8.31 | 1.19 |
| q13 | 1.00 | 1.01 | 0.78 | 0.76 |
| q14 | 2.80 | 0.84 | 3.29 | 0.36 |
| q15 | 0.94 | 0.92 | 0.32 | 0.33 |
| q16 | 3.25 | 2.23 | 2.45 | 1.54 |
| q17 | 2.67 | 2.44 | 6.16 | 5.64 |
| q18 | 1.51 | 1.54 | 2.48 | 3.12 |
| q19 | 11.67 | 0.99 | 8.46 | 0.31 |
| q20 | 1.17 | 1.18 | 1.18 | 1.21 |
| q21 | 1.70 | 1.75 | 3.21 | 3.46 |
| q22 | 1.61 | 1.66 | 1.63 | 1.63 |
| geometric mean | 2.41 | 1.36 | 2.42 | 1.39 |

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
