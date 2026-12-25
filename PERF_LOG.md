# Performance log

Work on branch `perf-next-gen`, off `now-roadmap`. The newest state comes first, and the log of what was tried is at the end.
Ratios are platelet / Polars unless a line says otherwise, so above 1 is worse. Apple M4 (4 fast and 6 slow cores, 16 GB), Polars 2.2.0 streaming.

## State

Blood 0.0.23. No change to the engine yet: the numbers in `docs/benchmarks.md` are the baseline (SF 10 time 0.90, SF 1 time 1.02).

## How to measure

- `bench/ab.py` compares two builds of platelet, which is steadier than a comparison with Polars. Two copies of one build differ by 0.5% on the mean of
  the 22 queries and by up to 6% on one query, so a smaller difference on one query means nothing.
- `PLATELET_SYMBOLS=1 python build_engine.py`, then `bench/pdsh.py --loop q5` and `sample`.

## Log

### Phase 0: Blood 0.0.22 to 0.0.23

Kept. Nothing in the engine had to change. The release fixes a miscompilation of loops over pairs that 0.0.21 and 0.0.22 had, and moves its caches out of
the checkout. New time / old time, geometric means of `bench/ab.py`:

| | time | best time | peak memory |
|---|--:|--:|--:|
| PDS-H, SF 10 | 1.002 | 1.001 | 0.99 |
| PDS-H, SF 1 | 1.001 | 1.008 | 0.98 |
| 25 core queries | 1.015 | 1.010 | 1.00 |

`j5` showed 1.18 in that run and 1.01 when repeated with five rounds. The library is 1.7% smaller: 3,985,440 to 3,919,648 bytes, and 1,912,061 to
1,876,957 compressed. Suite: 17039 passed, 13 skipped. `blood test`: 61 of 61.
