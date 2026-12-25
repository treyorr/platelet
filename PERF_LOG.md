# Performance log

Work on branch `perf-next-gen`, off `now-roadmap`. The newest state comes first, and the log of what was tried is at the end.
Ratios are platelet / Polars unless a line says otherwise, so above 1 is worse. Apple M4 (4 fast and 6 slow cores, 16 GB), Polars 2.2.0 streaming.

## State

Blood 0.0.23. Against the engine at the start of the branch (`bench/ab.py`, new time / old time): PDS-H SF 10 time 0.69 and memory 0.84, SF 1 time 0.68 and memory 0.94,
core suite time 0.98 (products of measured steps).
The published comparison with Polars in `docs/benchmarks.md` is still that of 0.1.0 (SF 10 time 0.90, SF 1 time 1.02).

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

### Where the time goes at SF 10

Self time, mean of the 22 queries, before any change: zstd sequences 48% (17 to 74%), `pread` 5%, unpacking of bit-packed numbers 4.5%, `narrow` 3.5%
(q4 22%), `test_codes` 3.4% (q19 17%), seeks 3%, `memmove` 2.3%, Huffman literals 1.7%, zstd's tables 1.5%. The queries keep 8.6 of 10 cores busy.
At SF 1 it is 6.4, and only 2.7 to 3.9 for q16, q2, q22, q11 and q10. So small inputs lose their time in waiting, not in work.

### A zstd decoder of our own

Kept. On an M4 a sequence cost 4.2 to 5.4 ns in Blood's decoder and 5.4 to 8 ns in libzstd 1.5.7, nearly all of it latency: about 20 cycles from one
state to the next. `engine/zstd` needs 3.2 to 3.8 ns. New time / old time:

| | time | peak memory | worst query | best query |
|---|--:|--:|--:|--:|
| PDS-H, SF 10 | 0.908 | 0.97 | 0.987 (q18) | 0.826 (q6) |
| PDS-H, SF 1 | 0.915 | 0.94 | 0.984 (q16, q21) | 0.839 (q19) |
| 25 core queries (snappy) | 0.994 | 1.00 | 1.020 (spike_hc) | 0.930 (j3) |

Tried and dropped: decoding the sequences of four blocks in lockstep, and copying afterwards. It hides the latency, but needs about 100 instructions per
sequence instead of 65. It broke even on the fast cores and would lose on the slow ones.

### Small inputs: pages opened first, smaller units, keys as bitmaps

Kept. At SF 1 cores stood idle for 153 of 495 ms, 68 of them in scans of tables with one to four row groups, because no unit can start inside a page
without decompressing it again. Now such a scan opens its pages first and all units share them. Units of scans that don't group are smaller, the keys of
a side that only filters become a bitmap in each unit, and the row lists of joins are rewritten in parallel. New time / old time:

| | time | peak memory | worst query | best query |
|---|--:|--:|--:|--:|
| PDS-H, SF 1 | 0.948 | 1.01 | 1.049 (q20) | 0.650 (q22) |
| PDS-H, SF 10 | 0.975 | 0.99 | 1.104 (q6, best time 1.061) | 0.826 (q2) |
| 25 core queries | 1.011 (best time 0.999) | 1.00 | 1.069 (spike_nulls, best time 1.033) | 0.976 (csv) |

q13 needs 11% more memory at SF 1.

Tried and dropped:
- 32 units for every input. Group-bys of a million rows in memory took up to 1.78 times as long, as their groups have to be combined.
- Opening pages first whenever there would be fewer than 24 units. A group-by of a million rows in row groups of 100,000 took 1.6 to 2 times as long: the
  opened pages leave the cache and take new memory. The limit is eight.
- Combining groups on one thread only up to 8,192 partial groups. It helps a million rows with many groups, but `scan_mem` (50M rows, 100 groups) took 5.5%
  longer: several threads had to visit 1,024 partitions of 191 units for 19,000 groups. The limit now also grows with the number of partitions.

### Groups of keys that ascend

Kept. q18 groups 60M rows by `l_orderkey`, by which the file is sorted. 45% of its time went into partitions and into combining units that have no group
in common. Now a unit whose keys ascend needs no hash table, and units with key ranges of their own are not combined. New time / old time:

| | time | peak memory |
|---|--:|--:|
| q18, SF 10 | 0.442 (382.6 to 169.3 ms) | 0.49 (1,200 to 584 MiB) |
| q18, SF 1 | 0.620 | 0.77 |
| 25 core queries, none of which has such keys | 0.997 | 1.00 |

Group-bys with shuffled keys, 1M and 3M rows with 10 to 3M groups: 1.006 from files, 1.009 in memory.

### Later joins leave rows out of earlier ones

Kept. q21 joined all 38M late lines with the suppliers before the nation left 4% of those. The key of each join is now followed back to the
frame that it is from, and a small, filtered side of a later join runs first and tests that frame. New time / old time:

| | time | peak memory |
|---|--:|--:|
| q21, SF 10 | 0.888 | 0.39 (1,368 to 535 MiB) |
| q11, SF 10 | 0.702 | 0.26 (392 to 102 MiB) |
| q7, SF 10 | 0.977 | 1.13 (269 to 303 MiB) |
| PDS-H, SF 10 | 0.979 | 0.91 |
| PDS-H, SF 1 | 0.979 | 0.98 |

### Text search over a batch, counts without values, smaller blocks of groups

Kept. Three things about q13. Its pattern `special.*requests` started the regular expression engine 15M times for texts of 49 bytes; now one search for
`special` runs over the whole buffer. `count` of a column that a left join attached fetched values only to drop them. And the 381,000 groups of q10 came
in three blocks, so three workers wrote them while seven waited. New time / old time:

| | SF 10 | SF 1 |
|---|--:|--:|
| q13 | 0.690 (260.4 to 179.8 ms) | 0.756 |
| q10 | 0.985 | 0.958 |
| all 22 | 0.978 | 0.980 |

Memory is unchanged. The core suite, measured for the smaller blocks alone, is at 0.999.

### Kernels without branches and chains

Kept. After the decoder, the rest of a scan was the sum of loops that did one row at a time. Six were rewritten:

| kernel | before | now |
|---|---|---|
| place a second test's verdicts at the rows that the first left | a branch per row that can't be predicted (24% of q4) | bit deposit in six rounds of shifts, one shift if all rows are left |
| verdicts of dictionary codes | each bit waits for the last (19% of q19) | a tree of eight, and no bounds check up to 65,536 entries |
| sums and counts for up to 64 groups | each row waits for the last (37% of q1) | eight states per group in turns, rows counted once |
| a join's bitmap as a filter | 8 bytes, then 4 bytes, then a bit for each row | bits |
| unpacking of codes | shifts of one word, and one by one above 14 bits | byte shuffles, eight codes a step up to 25 bits |

New time / old time:

| | time | peak memory | worst query | best query |
|---|--:|--:|--:|--:|
| PDS-H, SF 10 | 0.859 | 1.00 | 0.988 (q13) | 0.631 (q1) |
| PDS-H, SF 1 | 0.875 | 0.99 | 0.992 (q14) | 0.666 (q1) |
| 25 core queries | 0.989 | 1.00 | 1.040 (q8) | 0.935 (spike_polars) |

### Numbers for the keys of joined tables, footers, units of small frames

Kept, three things in one build:

- A `group_by` over a join compared the keys of a side again for each row that names it. Now the named rows of the side are grouped once, and their numbers are the key.
  A group-by of 10M rows by columns of two joined tables: 14 to 8 ms and 38 to 8 ms with text keys, 152 to 31 and 310 to 142 ms with several numbers
  (Polars 25 to 420 ms).
- Parsing a footer kept its position in memory, so every byte waited for the last one. With the position in a register, that of `lineitem` at SF 10 takes 1.55 ms, not 1.95.
- Tables in memory are cut into units of down to 8,192 rows. A group-by of 200,000 rows with many groups takes 0.78 to 0.86 of the time.

New time / old time:

| | time | peak memory | worst query | best query |
|---|--:|--:|--:|--:|
| PDS-H, SF 10 | 0.987 | 1.00 | 1.007 (q14) | 0.946 (q10) |
| PDS-H, SF 1 | 0.977 | 1.02 | 1.020 (q13) | 0.916 (q10) |
| 25 core queries | 0.992 | 1.00 | 1.012 (q2) | 0.954 (q8) |

Tried and dropped:

- A varint parser without a loop. It was slower, because nearly all numbers in a footer have one byte and are predicted.
- Units as small for group-bys over Parquet: q22 took 1.63 times as long at SF 1, and q19 1.10 times.
- Numbers whenever a side's rows are named twice on the mean. Below a million rows that made q16 1.04 times slower, so it takes eight there.
