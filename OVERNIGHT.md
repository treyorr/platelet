# Overnight log

Work on the roadmap (issue #2), branch `now-roadmap`. Newest state first; the log is at the end.

## State

- Suite: 14874 passed, 12 skipped (macOS). `blood test`: 59 of 59.
- CI: green on macOS arm64, Linux x86-64 and Linux arm64, with fuzzing, sanitizers and the check for old processors.
- PDS-H: 20 of 22 run unmodified and match Polars. q20 needs `Expr.unique`, q21 `Expr.filter` in `agg`.

## Next step

`Expr.filter` in aggregates and `Expr.unique`, then the join planner.

## PDS-H before any planner work

Time and peak memory as platelet / Polars, so above 1 is worse. Apple M4, warm medians, Polars 2.2.0 streaming, on a machine that other work was
running on: rough numbers.

| | time | memory | faster than Polars |
|---|--:|--:|---|
| SF 1 | 2.42 | 1.15 | q1 q6 q15 |
| SF 10 | 2.52 | 2.34 | q1 q6 q13 q15 |

Worst at SF 10: q19 10.4x, q9 7.0x, q8 6.7x, q10 5.8x, q2 5.3x, q5 5.2x.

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
