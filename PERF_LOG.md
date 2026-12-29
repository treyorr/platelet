# Performance log

How Platelet got faster. The newest state comes first, and the log of what was tried is at the end.
Ratios are platelet / Polars unless a line says otherwise, so above 1 is worse. Apple M4 (4 fast and 6 slow cores, 16 GB), Polars 2.2.0 streaming.

## perf-research-sprint: packed multi-key Front

On `perf-research-sprint`, against the v0.5.1 engine snap, three rounds of five runs (`bench/operators.py`, 20 million rows).

- **`sort(few, i).head(10)`** was 25.6 ms and **1.40× Polars** (18.4 ms) in the published table. On this machine it is **7.3 ms and 0.42×** (Polars 17.4 ms). Against v0.5.1 that is **0.29**.
- The first key took only a few values, so Front kept about four million ties and the radix sort did the rest. Numeric keys are now packed into one word from the sample's range (`engine/rows/front.blood` `Packed`). A value below the sample takes the reserved low code, a value above it the high code, and a null its own code. Later keys leave their bits empty after a low or high code, as many values share it: with them, a later key dropped rows that sort earlier. Ties on that word stay; the sort of what remains is the same.
- **`sort(i).head(10)`** is unchanged (2.3 ms, 0.29–0.30). Core queries vs v0.5.1 are 0.995 in the geometric mean; PDS-H SF 1 is 0.992.

## 0.5.0: memory and spilling

Measured on the branch `next`, on the machine below, with `bench/ab.py`, `bench/pdsh.py` and `bench/tasks.py`.

- **Against 0.4.0** nothing got slower: 1.000 in the geometric mean of the 22 queries at SF 1 (memory 1.02), and 1.001 in that of the 25 core queries (memory 1.00).
- **Against Polars** 0.60 at SF 10 and 0.67 at SF 1, with 0.29 and 0.46 times the memory, faster in 22 of 22 at both. The closest are q15 (0.74) at SF 10 and q5 (0.83) at SF 1.
- **Against DuckDB 2.0.1 and pandas 3.1.2** (`bench/others.py`) at SF 10: 3.2 s for all 22 queries, 6.5 on DuckDB, and typical peaks of 260 and 464 MiB. Faster in 22 of 22 at both sizes.
  DuckDB needs less memory in q10 (625 MiB, 763 here). pandas ran out of 8 GB in 9 of 22.
- **Without a limit, queries wrote to disk too early.** The budget was a fixed part of the RAM, and each step planned for half of it. A group-by of 100 million rows took 8.2 s
  instead of 4.8 without a budget, and a sort of three columns 5.8 instead of 4.1 (one run each, busy machine). The budget is now what the system has free, and it is asked again before anything is written.
- **A sort of 60 million rows in a container of 1 GB** took 53 and 40 s, and 34 and 29 s before the out-of-core sort told the kernel which pieces it reads next. It did so for every
  piece, and most have about 150 bytes, so the kernel worked 241 and 225 s instead of 179 and 136. Pieces below 64 KB are now left out. On macOS, 20 million rows below 600 MB, that saved a sixth of the
  kernel's time (6.75 to 5.65 s). It hasn't been timed again on Linux. The rest of the spread is the disk, whose speed fell from 1,340 to 50 MB/s while such tests ran.

## State

Ready for 0.2.0. The optimizing stops here. Blood 0.0.23. Against the engine of 0.1.0, which is the one at the start of the branch, measured directly with `bench/ab.py` (three rounds of
five runs), new time / old time in the geometric mean:

| | time | peak memory | worst | best |
|---|--:|--:|--:|--:|
| PDS-H, SF 10 | 0.665 | 0.81 | 0.78 (q15) | 0.38 (q18) |
| PDS-H, SF 1 | 0.653 | 0.92 | 0.88 (q2) | 0.48 (q22) |
| 25 core queries | 0.838 | 0.97 | 1.02 (csv, spike_hc) | 0.43 (q10) |

j1 to j4 and most queries of the core suite on Parquet are where they were. The comparisons with Polars below are the published ones, also in `docs/benchmarks.md`. Those of 0.1.0 were SF 10 time 0.90, SF 1 time 1.02.

What is still behind: 38 of 84 single operators, q16 at 2.5 times its floor, sums of 1,000 groups at 1.58 times theirs, and j1 and j2 in the first run of a process.

### PDS-H against Polars

Commit `c8c6c97`, version 0.2.0, three rounds of five runs (`bench/pdsh.py`). Warm medians in ms, peak RSS in MiB. Faster in 22 of 22 at both scale factors; the closest are q22 (0.81) and q9 (0.75) at SF 10, and q5 (0.85) and q9 (0.82) at SF 1.

| | SF 10 Polars | platelet | ratio | MiB Polars | platelet | ratio | SF 1 Polars | platelet | ratio | MiB Polars | platelet | ratio |
|---|--:|--:|--:|--:|--:|--:|--:|--:|--:|--:|--:|--:|
| q1 | 392.2 | 203.6 | 0.52 | 1350 | 171 | 0.13 | 41.7 | 22.6 | 0.54 | 491 | 168 | 0.34 |
| q2 | 38.3 | 23.4 | 0.61 | 426 | 141 | 0.33 | 6.0 | 4.7 | 0.79 | 211 | 118 | 0.56 |
| q3 | 249.7 | 169.4 | 0.68 | 838 | 247 | 0.29 | 26.6 | 20.0 | 0.75 | 314 | 157 | 0.50 |
| q4 | 115.1 | 75.2 | 0.65 | 834 | 180 | 0.22 | 12.8 | 9.2 | 0.72 | 301 | 128 | 0.43 |
| q5 | 291.9 | 201.2 | 0.69 | 916 | 318 | 0.35 | 26.0 | 22.1 | 0.85 | 319 | 162 | 0.51 |
| q6 | 155.0 | 92.1 | 0.59 | 802 | 130 | 0.16 | 16.9 | 10.3 | 0.61 | 287 | 133 | 0.46 |
| q7 | 313.3 | 196.1 | 0.63 | 986 | 337 | 0.34 | 29.1 | 21.4 | 0.74 | 334 | 165 | 0.49 |
| q8 | 345.4 | 218.3 | 0.63 | 1106 | 207 | 0.19 | 33.8 | 24.1 | 0.71 | 374 | 161 | 0.43 |
| q9 | 423.6 | 317.4 | 0.75 | 1188 | 730 | 0.61 | 41.3 | 33.9 | 0.82 | 425 | 203 | 0.48 |
| q10 | 343.6 | 235.1 | 0.68 | 1258 | 763 | 0.61 | 40.8 | 30.1 | 0.74 | 466 | 225 | 0.48 |
| q11 | 47.1 | 20.5 | 0.44 | 751 | 158 | 0.21 | 6.7 | 3.1 | 0.46 | 246 | 122 | 0.50 |
| q12 | 108.1 | 70.6 | 0.65 | 718 | 167 | 0.23 | 13.3 | 9.4 | 0.70 | 274 | 135 | 0.49 |
| q13 | 293.6 | 138.9 | 0.47 | 1297 | 779 | 0.60 | 29.8 | 17.8 | 0.60 | 426 | 181 | 0.42 |
| q14 | 222.2 | 135.6 | 0.61 | 889 | 255 | 0.29 | 23.5 | 15.5 | 0.66 | 320 | 148 | 0.46 |
| q15 | 205.0 | 147.9 | 0.72 | 947 | 284 | 0.30 | 17.9 | 13.7 | 0.76 | 302 | 150 | 0.50 |
| q16 | 45.3 | 30.9 | 0.68 | 416 | 236 | 0.57 | 7.6 | 6.0 | 0.79 | 209 | 124 | 0.59 |
| q17 | 152.9 | 95.9 | 0.63 | 811 | 141 | 0.17 | 17.9 | 11.6 | 0.65 | 293 | 131 | 0.45 |
| q18 | 379.1 | 146.0 | 0.39 | 1695 | 642 | 0.38 | 31.8 | 18.1 | 0.57 | 415 | 179 | 0.43 |
| q19 | 226.8 | 157.1 | 0.69 | 836 | 165 | 0.20 | 24.9 | 18.2 | 0.73 | 319 | 158 | 0.50 |
| q20 | 309.6 | 126.8 | 0.41 | 1346 | 189 | 0.14 | 24.3 | 13.6 | 0.56 | 351 | 152 | 0.43 |
| q21 | 477.2 | 241.6 | 0.51 | 1298 | 588 | 0.45 | 36.1 | 23.7 | 0.66 | 537 | 170 | 0.32 |
| q22 | 51.0 | 41.2 | 0.81 | 424 | 202 | 0.48 | 9.5 | 5.4 | 0.56 | 210 | 116 | 0.55 |
| **geomean** | | | **0.60** | | | **0.29** | | | **0.67** | | | **0.47** |

### Streaming sinks against Polars

`bench/sinks.py`, lineitem at SF 1 into a RAM disk, since the SSD throttles and hides the engine. Medians in ms, three rounds of five runs.

| | Polars | platelet | time | memory | file MiB Polars | platelet |
|---|--:|--:|--:|--:|--:|--:|
| parquet_copy_zstd | 293 | 234 | 0.80 | 0.74 | 160 | 143 |
| parquet_copy_snappy | 203 | 180 | 0.89 | 0.70 | 223 | 196 |
| parquet_copy_lz4 | 220 | 183 | 0.83 | 0.75 | 232 | 194 |
| parquet_copy_uncompressed | 155 | 145 | 0.93 | 0.71 | 435 | 348 |
| parquet_numbers | 101 | 69 | 0.68 | 0.57 | 74 | 66 |
| parquet_filter | 77 | 61 | 0.80 | 0.81 | 27 | 23 |
| parquet_join | 115 | 74 | 0.64 | 0.87 | 50 | 40 |
| parquet_group | 42 | 25 | 0.59 | 0.40 | 10.4 | 8.6 |
| csv_copy | 302 | 198 | 0.65 | 0.37 | 717 | 717 |
| csv_numbers | 105 | 63 | 0.60 | 0.32 | 238 | 238 |
| csv_filter | 93 | 61 | 0.65 | 0.37 | 138 | 138 |
| **geomean** | | | **0.73** | **0.57** | | |

### Core suite against Polars

`bench/run.py`, five rounds of five runs: platelet is faster in 25 of 25, 0.50 in the geometric mean, by 1.18 (filter) to 5.09 times (skip). In the published run of 0.1.0 Polars was the faster one in q9 (by 1.09)
and q10 (by 1.19); now platelet leads there by 1.77 and 3.94. This machine had too little memory for q10, which slowed Polars more: by the fastest runs it is 2.9. The full table is in `docs/benchmarks.md`.

### Single operators against Polars

`bench/operators.py`, 84 operators on 20M rows in memory: 0.75 in the geometric mean, faster in 46 and slower in 38, 17 of them by 10% at most. Furthest behind are rolling_max (3.35), `first` and `last` (2.2 to 3.3, but 0.2 ms),
medians of a whole column (2.1 to 2.6), its standard deviation (1.3 to 2.1), round (1.63), len_chars (1.48), i / 3 and the first 10 by two keys (1.40). All are in `docs/benchmarks.md`.

### How far from the hardware

`bench/ceiling.py` measures floors on the same machine and divides by them. No other library is in this.

Memory reads at 70 GB/s with one thread and 115 with all, copies (read and written) at 91 and 107. Operators on 50M rows in memory, against the time that plain C needs to move the same bytes:

| | GB/s | platelet / floor |
|---|--:|--:|
| max of integers | 109 | 1.06 |
| sum of integers | 109 | 1.06 |
| sum of floats | 109 | 1.06 |
| sum of a product | 108 | 1.06 |
| filter to 1%, sum | 171 | 0.67 (most cache lines of the second column aren't needed) |
| filter to half, sum | 107 | 1.08 |
| a + b | 95 | 1.13 |
| group by 1,000 keys, sum | 73 | 1.58 |

PDS-H, whole query / the time libzstd 1.5.7 needs on all threads for nothing but unpacking the columns that the query names, from memory into a buffer in cache:

| | q1 | q2 | q3 | q4 | q5 | q6 | q7 | q8 | q9 | q10 | q11 | q12 | q13 | q14 | q15 | q16 | q17 | q18 | q19 | q20 | q21 | q22 | geomean |
|---|--:|--:|--:|--:|--:|--:|--:|--:|--:|--:|--:|--:|--:|--:|--:|--:|--:|--:|--:|--:|--:|--:|--:|
| SF 10 | 1.25 | 1.28 | 1.05 | 1.86 | 0.96 | 0.88 | 0.95 | 0.82 | 1.14 | 1.29 | 1.15 | 1.76 | 1.41 | 0.80 | 0.97 | 2.50 | 0.81 | 1.57 | 0.91 | 0.99 | 1.58 | 1.63 | **1.19** |
| SF 1 | 1.46 | 2.33 | 1.24 | 2.01 | 1.30 | 0.96 | 1.23 | 1.01 | 1.39 | 1.60 | 1.81 | 2.06 | 1.72 | 0.85 | 1.17 | 3.80 | 0.93 | 1.95 | 1.04 | 1.42 | 2.76 | 1.92 | **1.52** |

- At SF 10 everything a query does, with reading, decoding, joins and groups, takes 1.2 times as long as libzstd takes to unpack its input, and less than that for nine of the 22, since our own
  zstd decoder is faster or pages were skipped. 7.0 to 9.3 of the 10 cores are busy.
- Next to memory bandwidth there is a factor of 13 at SF 10, which is the price of zstd and not of the engine: the unpacked bytes of q6 could be read in 9.6 ms, unpacking them takes libzstd 104, and the query takes 91.
- What is farthest away is q16 (2.5 at SF 10, 3.8 at SF 1): it reads little and then groups, joins and counts different values on 7 and 4 cores. At SF 1 a query lasts 3 to 33 ms, and its serial parts weigh more.
- Copies of `lineitem` against unpacking it, packing it with the C library of the codec and writing it, one after the other (at `fc3220a`): zstd 1.47, lz4 1.38, uncompressed 1.95 (it also has to decode, choose encodings
  and build dictionaries, which is all that there is without a codec).

### Wheels

CI at `c8c6c97`: Linux x86-64 2,160,385 bytes, Linux arm64 2,052,086, macOS arm64 2,065,121, of 2,200,000. That is 40 KB of room on the largest. Import takes 2.5 ms on top of Python.

### Checks

CI is green on macOS arm64, Linux x86-64 and Linux arm64, with fuzzing, the sanitizers and the old processors. 18,937 tests pass on macOS and 18,935 on Linux, 78 of Blood's own, and all 22 queries agree with Polars at SF 0.01 and SF 1.
`tests/mutate.py --check` finds that every bug in its list can still be planted, and the suite catches the 14 that came with the steps since `0b293e0`, and the 3 that had to move with the code. The full list was last run before those steps, and not again.

### Left out: NDJSON and Decimal

Both were on the list "if the wheel stays comfortably under 2.2 MB". With windows the largest wheel, Linux x86-64, had 2,134,732 bytes, and now has 2,160,385. JSON lines need a splitter of their own (a
key for each value, and values that don't touch), unescaping, and inference over keys that come and go, of the CSV reader only the parsing of numbers can be shared; Decimal would
add a 128-bit variant to most kernels. Either would use up most of what is left, so neither was begun.

## How to measure

- `tests/mutate.py` for all bugs takes four hours at `-j 4`, and Blood keeps about 170 MB in `~/.cache/blood` for each. With little room on the disk, use `--only` for a dozen at a time.
- `bench/operators.py` times single operators on 20M rows in memory, on Polars and platelet. `PYTHONPATH` picks another build.
- `bench/ceiling.py` says how far queries, copies and operators are from what the machine can do at all.
- `bench/sinks.py polars NAME --dir DIR` compares two builds, or one and Polars, on writing files. It checks that they hold the same rows before it times them.
- `bench/hive.py` times queries over folders such as `year=1995/month=3` against Polars, and says how many files each reads.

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

### Sinks: a task for each column, writes at offsets, encoders for numbers

At the start of this step platelet was 1.07 to 1.60 times as slow as Polars on Parquet sinks: a row group was encoded by one worker, and one thread wrote the file,
at 1.1 GB/s. Two to four threads that write at offsets reach 2.0 to 2.6 GB/s on this SSD.

| step | time, new / old | what |
|---|--:|---|
| columns as tasks, writes at offsets | 0.91 | peak memory 0.68; the bytes of the file still don't depend on the timing |
| kernels for ranges, dictionaries, codes and levels | 0.88 | same files |
| columns freed as they are encoded, bounded backlog | 1.00 | peak memory 0.91; csv_copy 906 to 372 MiB |
| own zstd encoder for pages of numbers | 0.74 to 0.90 on the zstd cases | files 3 to 6% smaller, but 4 to 8% larger for sorted keys of a join or group |

Read back by Polars and platelet, the new files take as long as the old ones or less.

Tried and dropped: pages of 128 KiB in place of 1 MiB, so that they stay in the L2 cache (no difference); a match finder of our own for text, twice (at best 0.285
of the size at 370 MB/s, where std has 0.274 at 421).

### Sinks again: text that shares its bytes, and which columns get a dictionary

Copying one column at a time against Polars showed two outliers. `l_shipinstruct`, four texts, took 142 ms of CPU time where Polars took 47: each row's text was copied
out of the dictionary, and hashed byte by byte to find its code again. `l_suppkey`, 10,000 numbers in any order, got no dictionary, because it showed more than 4,096
in its first 16,384, and took 48 MB uncompressed where Polars had 15.6.

- A text from a dictionary is copied once per batch, and the writer remembers the codes of views: `l_shipinstruct` 142 to 46 ms of CPU time.
- The trial of a dictionary asks whether new values become rarer: `l_suppkey` 48 to 14.8 MB, with zstd 145 to 62 ms of CPU time; `l_orderkey` with zstd 5.4 to 2.5 MB, since
  sorted keys get none any more. The first version gave them one everywhere, 8.7 MB, and was changed.

New / old, two rounds: zstd 0.91, snappy 0.92, lz4 0.95, uncompressed 0.98, numbers 0.87, filter 0.90, join 0.90, group 1.02, CSV 0.99 to 1.02; files 0 to 11% smaller, memory 0.97.
The core suite is unchanged (0.998). Sums of keys over the new file take 0.6 times as long, in Polars too. Copies stay slower than Polars' without compression (1.06) and level with lz4 (1.01).

### CSV: columns into cells, cells into rows

Formatting was 75% of the CPU time of a CSV sink, about 20 ns for a value: a loop over rows that asked for each value's type and appended digits to a vector. Now each
column is written into cells of 16, 32 or 48 bytes, 256 rows at a time, by loops without branches, and rows are put together from the cells.

| | before | after | Polars |
|---|--:|--:|--:|
| csv_copy, ms | 317 | 199 | 304 |
| csv_numbers | 96 | 64 | 106 |
| csv_filter | 89 | 63 | 94 |
| cast 5M Int64 to String | 12.2 | 5.0 | 5.5 |
| cast 5M prices | 28.6 | 7.9 | 12.2 |
| cast 5M random floats, 17 digits | 32.7 | 29.1 | 22.6 |
| cast 5M dates | 26.5 | 7.6 | 25.6 |
| cast 5M times | 47 | 20 | 52 |
| year of 5M dates | 4.1 | 1.8 | 1.1 |

Floats of 16 or 17 digits stay slower than in Polars: that is std's shortest-digits search, and one of our own would need 10 KB of tables.

The size of the library: `with_input`, which is compiled for each of its nine results, now calls one copy of what doesn't depend on them (17 KB less in the wheel).
Workers that leave their results in a shared place, so that std's fork isn't compiled for each result type (100 KB of code), were tried three ways and dropped: a channel
of each type is larger still, and Blood doesn't let a closure under a lock use the file system.

### Joins index the smaller side

`explain(analyze=True)` showed q13 with 161 of its 176 ms and its peak of 870 MiB in one step, a left join of 1.5M customers with 15M orders, and that a join always
indexed its right side. DESIGN.md said that this gives the order for free. It does, but an index of the larger side costs more than putting the pairs in order. Joins of frames in
memory, sums of one column of each side, in ms (`k` is dense or 60 random bits, unique on the left):

| rows left, right | dense before | after | random before | after |
|---|--:|--:|--:|--:|
| 40,000, 100,000 | 1.36 | 0.72 | 2.01 | 1.33 |
| 900,000, 1,000,000 | 7.6 | 5.3 | 11.1 | 8.8 |
| 1,000,000, 2,100,000 | 12.5 | 7.6 | 16.3 | 14.2 |
| 3,000,000, 3,100,000 | 34.1 | 18.4 | 45.3 | 32.6 |
| 3,000,000, 6,500,000 | 60.1 | 32.0 | 73.6 | 54.7 |
| 1,000,000, 10,000,000 | 48.9 | 35.7 | 53.6 | 50.4 |

- The first version took up to 25% longer where keys repeat on the left, since the index was built for nothing. A look at 16,384 keys first makes that 5% at most.
- Integer keys of several columns become one word: 400,000 rows with 3.2M by two keys take 16 ms and not 24, and the other way around 10 and not 15 (Polars 10 and 11).
- Dropped: lookups in passes over 256 keys, so that the memory they wait for is asked for at once (13% slower: it is the bandwidth of cache lines that limits a large index, not
  waiting), and key and row in one slot (10% faster for random integers, 10 to 15% slower for texts).
- Polars is still ahead where few rows meet many and no order is asked of it: 15M rows that find one of 1.5M random keys take it 38 ms and us 85, a third of which is the
  order. Joins whose order nobody can see could do without; that would need to follow the order through the plan.

### The size of the wheel

Linux x86-64 has the largest, and new joins would have left 25 KB below the limit of 2.2 MB. `squeeze.py` compresses wheels again with zopfli, which only looks longer for the same
format: 2,185,058 to 2,109,256 bytes on Linux x86-64, and 2,076,972 to 1,999,494 on macOS. `--icf=all` in place of `safe` saved 307 bytes and was dropped. What else was tried, for the macOS library compressed with gzip:

| | KB | core suite |
|---|--:|--:|
| `--opt 3` (as it is) | 2,043 | 1.00 |
| `--opt 2` | 1,959 | 1.02 |
| `--opt s` | 1,700 | 1.05 |
| `--lto thin`, `full` | 2,157, 2,069 | |
| `@cold` on 166 functions of the planner | 2,036 | |

Blood can't build a library for C with a profile (PGO). std's fork is compiled for each kind of worker (137 KB); a version on top of `par_for_chunks_mut` would be a third of
that, but the thread that called may then not run a worker itself, and it is the one that has to notice Ctrl-C.

Then Linux x86-64 was at 2,155,681 again. Blood gives Clang its LLVM IR as text, so a script in place of Clang (`small_cc.py`) can set LLVM's `minsize optsize` on single functions.
Which groups are worth it, for the macOS library compressed with gzip (2,097,453 bytes at first), with the time of PDS-H at SF 0.01, where a query takes 1.3 ms and noise is 0.7%:

| for size | bytes | SF 0.01 |
|---|--:|--:|
| the parser of regular expressions, Parquet's footer, std's profiler and system calls | 2,062,290 | 1.01 |
| those, the bindings, std's tasks, pools and locks (kept) | 1,998,136 | 1.02 |
| those, and the planner at `optsize` | 1,986,821 | 1.025 |
| those, and the planner at `minsize` | 1,943,190 | 1.03 |

What was kept costs about 25 µs per query, and nothing that can be measured at SF 1 (1.004) or in the core suite (0.998). The matcher of regular expressions was up to 30% slower for size, and
writing gzip 17%, so both stay at `-O3`.

### Search for text

Kept. A quarter of the CPU time of q13 was `std.bytes.find` over order comments, at 2.4 GB/s a core. It compares two bytes of the literal, and prose is full of places where those
two are right by chance: "special" is told by `p.c`, which "packages" has as well. It also starts anew after each hit. `sweep` now does the search itself, with three bytes at 64
places at a time and no restart. 3M order comments (146 MB) in memory, one thread, ms:

| | before | after | Polars |
|---|--:|--:|--:|
| `special.*requests` | 59.6 | 22.8 | 61.0 |
| `special` | 50.8 | 14.3 | 43.6 |
| `packages` | 50.4 | 17.6 | 38.3 |
| `green` (in no row) | 57.2 | 7.3 | 36.9 |
| `the` (in half of the rows) | 90.2 | 33.0 | 44.2 |
| `x` | 20.5 | 21.9 | 37.2 |

q13 at SF 10: 168.5 to 140.5 ms. The other queries and the core suite are the same.

A look at CPU time per step showed 8.5 to 9.2 of 10 cores busy in all large steps at SF 10, so there is no idle time left to win by better scheduling.

### Windows

New: `over(order_by=...)`, rolling sums, means and extremes, `cum_min`, `cum_max`, `cum_count`, `forward_fill`, `backward_fill`, `diff` and `pct_change`. The first version did
rows as they lie on one thread, in 110 to 150 ms; lots of rows side by side and buffers that are used again made it 10 to 17. 10M rows, 100,000 groups, ms:

| | platelet | Polars | |
|---|--:|--:|--:|
| `cum_sum` | 10 | 6 | 1.66 |
| `rolling_mean(50)` | 15 | 13 | 1.18 |
| `rolling_max(50)` | 17 | 3 | 4.80 |
| `rolling_sum(5000)` of integers | 10 | 5 | 2.31 |
| `cum_sum` over groups | 111 | 75 | 1.48 |
| `shift` over groups | 64 | 77 | 0.84 |
| `cum_sum` over groups, `order_by` | 109 | 150 | 0.73 |
| `rolling_mean(7)` over groups, `order_by` | 118 | 166 | 0.71 |
| `cum_sum` over all, `order_by` | 279 | 364 | 0.77 |
| `first` over groups, `order_by` | 72 | 147 | 0.49 |

Rows as they lie are copied twice on the way, which is most of what is left there. The library grew by 50 KB before compression.

### Sorts by text, and stages that kept one core busy

Kept. A timeline of q16 at SF 1 showed 30 ms of CPU time in 7.8 ms, 3.9 of 10 cores, and a final sort of 18,000 rows that took 4 ms of CPU time and 0.9 ms with nearly everything in one
range. A sort was cut into ranges by the first eight bytes of a text, so names such as `Customer#000000001` were all in one range, which one core sorted, and rows that tied
in a text compared their bytes again and again. The published suite sorts by numbers only and hid it. Now a text key becomes one of these:

- its rank, if each stack of rows has at most 4,096 different texts and one for four rows. The next keys then fit the same word.
- else the eight bytes behind those that all texts begin with. If all have the same length and end there, the next keys fit as well.

If all keys fit 64 bits and there is room, the number of the row fills the rest, so that the rows of one frequent value are shared out. 2M rows, medians in ms:

| sorted by | before | after | Polars |
|---|--:|--:|--:|
| names with a common beginning | 187 | 15.4 | 44.2 |
| URLs | 211 | 37.1 | 56.9 |
| 8 hexadecimal digits | 10.6 | 10.3 | 82.6 |
| one of 4 texts | 21.4 | 11.9 | 16.4 |
| one of 4 texts, then a number | 29.3 | 13.4 | 55.8 |
| one of 2,000 texts, one of 4 | 208 | 19.3 | 72.0 |
| the same, then a number | 282 | 19.8 | 86.9 |

With that, a result of few blocks is copied a column at a time by several workers, and the pairs of a join and the groups of a numbering are split four times as finely: q16 at SF 1 took
7.2 ms and takes 6.2. The other queries and the core suite are the same (0.99 and 1.00).

### Whole copies with lz4 and without compression

Kept. These were the two sinks that Polars won, by 4% and 7%. A timeline of every worker showed no lack of tasks, so CPU time had to go. Steps, with whole copies of `lineitem` at SF 1:

| | zstd | snappy | lz4 | none |
|---|--:|--:|--:|--:|
| before, ms | 250 | 196 | 228 | 168 |
| longest column first at the end of a file | 249 | 194 | 223 | 168 |
| large pages move to the file without a copy | 250 | 194 | 222 | 163 |
| the heap of a text column grows once, texts copied 32 bytes at a time | 240 | 186 | 215 | 156 |
| numbers and views encoded where they lie | 237 | 185 | 215 | 152 |
| dictionaries of whole numbers through an array up to 4 numbers a value | 237 | 183 | 211 | 147 |
| an LZ4 encoder of our own | 236 | 184 | 187 | 147 |
| Polars | 298 | 209 | 219 | 157 |

- What limits an LZ4 encoder is a chain: the end of a match says where the next look is, and that takes about 9 ns for every match, in liblz4 as well. A look at two places at once, longer
  least matches, and finding all candidates before choosing among them were all no faster (495 to 625 MB/s on text, liblz4 630). For numbers the chain can be cut, because the
  next look is at the next number whatever the match was: 2.0 to 2.7 GB/s.
- The same finder writing Snappy was as fast as the package for numbers and 7% slower for text, so it was dropped.
- Preferring the longest column all the time, not only at the end, took 15% more memory for the same time.


### Everyday operators in memory

Kept. The suites are dominated by scans, group-bys and joins, so an operator that is slow by itself never showed. `bench/operators.py` times 84 of them alone on 20M rows in memory. The
first run had platelet at 1.88 times the time of Polars in the geometric mean, with losses of up to 81 times (the first of all texts); now it's 0.77, and the 84 take 0.41 of the time they did. ms:

| | before | after | Polars |
|---|--:|--:|--:|
| min of integers | 4.1 | 1.5 | 1.5 |
| max of floats | 9.5 | 1.6 | 1.5 |
| std of integers | 9.7 | 4.0 | 1.9 |
| std of floats | 7.9 | 2.1 | 1.6 |
| last of integers | 2.9 | 0.2 | 0.1 |
| median of integers | 54.7 | 5.6 | 2.7 |
| n_unique of floats | 229.7 | 38.1 | 172.0 |
| n_unique of texts | 52.6 | 10.1 | 19.6 |
| min of texts | 16.3 | 6.9 | 10.0 |
| n_unique of floats, 1,000 groups | 250.4 | 46.7 | 162.6 |
| i // 7 | 12.5 | 3.9 | 3.6 |
| round(2) | 21.7 | 6.3 | 3.7 |
| is_in 3 values | 7.4 | 2.1 | 1.8 |
| is_between | 3.3 | 2.2 | 2.1 |
| shift | 9.9 | 0.1 | 1.1 |
| diff | 14.3 | 3.8 | 4.3 |
| cum_sum | 18.6 | 11.1 | 11.2 |
| rolling_mean(50) | 28.9 | 19.5 | 22.0 |
| rolling_max(50) | 30.5 | 20.9 | 6.2 |
| to_uppercase | 48.4 | 9.4 | 38.4 |
| len_chars | 17.0 | 6.0 | 4.3 |
| s + 'x' | 43.8 | 11.3 | 35.0 |
| starts_with | 27.4 | 8.0 | 11.4 |
| slice | 49.7 | 13.2 | 14.9 |
| sort integers | 71.8 | 60.3 | 50.0 |
| sort by 2 keys, 3 columns | 100.2 | 79.2 | 650.9 |
| sort, first 10 | 54.6 | 2.3 | 7.7 |
| newest 10 of a log | 64.0 | 2.7 | 60.9 |
| sort by 2 keys, first 10 | 61.0 | 27.0 | 17.9 |

What it was, by cause:

- **One value after another where the machine does several.** Aggregates of all rows went through the table of groups with one group. Sixteen states side by side reach memory speed.
  The same for comparisons with the constant on the left, `is_in` with a few values, `round`, and `//` and `%` by one number, which multiply instead of dividing.
- **Sorting what nobody asked for.** The first rows of a sort now come from a pass that drops what can't be among them, and a quantile from one that keeps what lies between two values of
  a sample. Without the sample, the newest rows of a log took twice as long as before: every row is better than all before it.
- **Copies.** A shift gives the blocks other edges. An integer that is sorted by is read back from its key.
- **Texts through their bytes.** Texts of up to 12 bytes lie in their views, and are cut, joined and changed there.
- **Numbering before counting.** Floats don't need numbers to be counted, just one pattern of bits for both zeros and every NaN.
- **Rolling windows.** Putting windows together from ones of half the width does several rows at a time. It takes a step for each time they double, and at a million rows a window
  took three times as long as before, so windows of more than 8,192 rows are still made from runs.

Polars still wins 40 of the 84, 16 of them by 10% at most. The large ones are `rolling_max` (3.3 times), medians of all rows (2.0 to 2.4), `std` of all rows (1.3 to 2.1), `round` (1.7), `i / 3` and the first
10 by two keys (1.5), `len_chars` (1.4), and sorts of one column (1.2). `first` and `last` take 0.2 ms, which is starting the workers. `std` over 5 groups became 11% slower (6.9 to 7.6 ms) by a
fix: the variance of values above 1e154 was NaN.

New time / old time elsewhere: SF 0.01 1.000, SF 1 1.001, SF 10 0.996, core suite 0.998, with the same memory. The library grew by 40 KB compressed.

### The core suite: slots, shared tables, tables that go on

Everything that a group-by in memory does more than once was looked for, with profiles of q1 to q10. New time / old time (`bench/ab.py`, against `0b293e0`):

| | before | after | ratio | memory |
|---|--:|--:|--:|--:|
| q1 | 4.6 | 3.1 | 0.68 | 1.01 |
| q2 | 12.3 | 7.5 | 0.61 | 0.99 |
| q3 | 44.4 | 38.7 | 0.87 | 0.85 |
| q4 | 5.8 | 4.9 | 0.84 | 1.00 |
| q5 | 38.1 | 21.0 | 0.55 | 0.86 |
| q7 | 45.5 | 38.8 | 0.85 | 0.85 |
| q8 | 72.2 | 49.1 | 0.68 | 1.01 |
| q9 | 25.2 | 16.5 | 0.65 | 0.97 |
| q6 | 50.4 | 46.6 | 0.93 | 1.00 |
| q10 | 206.0 | 92.8 | 0.45 | 0.79 |
| j5 | 146.5 | 121.1 | 0.83 | 1.05 |
| sort | 42.7 | 30.0 | 0.70 | 0.87 |
| all 25, sum of the times | 1035.9 | 804.0 | 0.78 | 0.96 |

- **Keys of rows in memory aren't stored** (q10). A group's first row shows them, and is all that is written.
- **Close integers have slots** (q5, q8). No unit looks a key up, and units are combined slot by slot.
- **A table from a sample** (q3, q7). All units look keys up in one table, instead of giving up their own and sorting rows by hash.
- **A worker's table goes on** (q2, q9) if no aggregate depends on the order of the rows: a quarter of q9 was combining the same 10,000 groups 40 times.
- **A first look** in a small array (q1, q2, q9) before the index: 2.8 to 1.4 ns for a short text.
- **Products of 32 bits** (q9) take a fifth of the time of those of 64.
- **Picks by region** (j5, q6). A pick from a long column read a line of 128 bytes for a value of 8. Regions of 2^15 to 2^17 rows take the same time.
- **Keys that seldom repeat are grouped by hash** (q10), and every pair of rows with the same hash is compared afterwards. Two or three such keys take 0.57 to 0.69 of the time.
  With keys that come twice it is even, and with five times 1.4 times slower, so a sample decides: 1,024 rows first, then as many that 16 pairs or so would show.
- **Joins keep no order that nobody sees** (PDS-H q9 0.85 at SF 10 and 0.90 at SF 1, q7 and q8 0.97, q16 0.94). A small left side was joined to a large right one, and the pairs were then put in the
  order of the left, so that the large table was read from all over it later on. Doing the same if the small side has keys twice made q14 1.10 times slower, so that stays as it was.
- **Sorted floats are read back** from the words that they were sorted by (sort), rows get no numbers if all columns move along, and a table with up to three comparisons replaces the tree that finds a range.

Tried and reverted:

- Copying picks run by run instead of one by one in `gather`: j1 to j4 1.00, j5 1.03. Joins already copy at 85 of the 107 GB/s that memory allows.
- All the state of a slot side by side, added in runs of 512 rows: q5 1.01, q3 and q7 1.00 to 1.03. Later columns became nearly free, but the first touch of a slot costs 8 ns: ten workers with 3 MB of slots each overflow the L2 cache either way.
- The table from a sample for several keys: q2 1.40, q9 1.17. Numbers of combined values are quicker to look up.
- Moving selected rows together two at a time, with a select instead of a chain: filter 0.99 to 1.00, spike 0.98, PDS-H 1.00. Memory and starting the workers are what is left there.

### The wheel again

The steps above took Linux x86-64 to 2,248,000 bytes, 48 KB over the limit, which stayed where it is. What starts and ends a step (tasks, the combining of units, the runtime's sorts) is now built for size
like the bindings: 2,160,385 bytes. PDS-H at SF 1 takes 0.999 of the time that it took before.

### Blood 0.0.23 to 0.0.24

Kept. The release checks borrows more strictly and refused 13 definitions. Two had `from` clauses that named more than the result holds. The others came from generic structs with many fields,
which the compiler now takes to borrow from any argument, so what fills a block no longer holds whole parts, only their groups. New time / old time in the geometric mean of `bench/ab.py`:
PDS-H at SF 1 1.004 with 0.99 of the memory, and the 25 core queries 0.987 with 1.00. On macOS the library goes from 4,403,776 to 4,222,064 bytes, but compresses no better.
Grouping 30 million rows of a file by a sorted key takes 848 MiB, against 833: a first version, which freed the groups only at the end, took 1,100.

### Data contracts

`DataFrame.check` against `filter` by the same four conditions, `bench/check.py` at SF 1, medians of five runs, ratio check / filter:

| | 4% rejected | 1 row rejected |
|---|--:|--:|
| annotate, collect | 1.18 | 1.25 |
| split | 1.34 | 1.21 |
| Parquet | 1.09 | 1.06 |
| CSV | 1.10 | 0.83 (disk noise) |
| summary, against the count of a filter | 2.85 | 3.13 |

- `summary` takes 25.7 ms, and four sums over the rules alone take 23.8. 13 of them go to `is_in` on text, which a filter asks of the dictionary and an expression of every row. That would be the next thing to improve.
- All writes go through the fork now, also those without rules, and plain queries didn't get slower: new / old time PDS-H at SF 1 0.987, the 25 core queries 0.999, memory 1.00. In `bench/sinks.py` most cases are at 0.97 to 1.04.
  Three were far off in both directions (0.43, 0.48, 1.59) with the disk nearly full, and at 1.04, 1.03 and 0.97 when run again.
- 60 million rows into two files take 953 to 1,043 MiB, and into one after a filter 759 to 825. Both work under a memory limit of 1 GB, and under 700 MB only the filter does.
- The Linux x86-64 wheel first came to 2,201,735 bytes, over the limit. Clang builds more of what runs once per query for size, `explain` and date formats among it, and now it is 2,197,243, 25 KB more than before.

### Contracts as schemas

`pl.Contract` replaces the rules of `check`, and declares columns. A column that isn't `nullable()` is one more rule, so a contract for all 16 columns of `lineitem` has 20.
`bench/check.py` at SF 1, medians of 11 runs, ratio contract / `filter` by the same four conditions, files written to a RAM disk because the SSD was 87% full and its times varied by a factor of two:

| | 4% rejected | 1 row rejected |
|---|--:|--:|
| check, collect | 1.15 | 1.34 |
| split | 1.33 | 1.28 |
| Parquet | 1.13 | 1.06 |
| CSV, 5 columns | 1.31 | 1.26 |
| count by reasons, against the count of a filter | 2.98 | 3.05 |

- **Columns that are only asked for their nulls aren't read** if the statistics or the schema of the file rule nulls out. Counting by reasons with 16 declared columns went from 86.6 to 26.4 ms, against 25.6 with only the 5 that rules use.
- **Nulls without values.** `is_null` on a column that also goes to the sink decoded all its values into a register first. 16 declared columns without rules cost 131 ms of CPU time in a `split` of 6 million rows, and now 11.
- CSV is dearer than in the table above it, because the disk no longer hides the difference: `filter` takes 59 ms here.
- `is_in` on text still asks every row in an expression, and a filter only the dictionary. That stays the next thing to improve in the count.
- Plain queries didn't change: new / old time PDS-H at SF 1 0.991 (before the step above) and the 25 core queries 0.998, memory 0.99 and 1.00. Against 0.2.0, built with Blood 0.0.23, a second
  measurement gave PDS-H 1.009 and the core queries 0.962. `spike` was at 1.04 in a few runs, and at 0.99 to 1.00 against both older builds in 24 rounds.
- `import platelet` takes 6.5 ms on Linux under emulation, as before. Under load the guard measured 18.
- **One place to trap per function.** `small_cc.py` lets all checks of a function share a call that never returns, which names the check but not the line; `PLATELET_SYMBOLS=1` keeps the lines. The Linux x86-64 wheel goes
  from 2,197,243 to 2,102,811 bytes, and the library on macOS from 4,271,984 to 3,923,056. Measured alone, this saves 72 KB of the 94.

### Folders that choose files

`bench/hive.py`, lineitem at SF 1 in one file for each month (84) or day (2,526), files in the page cache. Warm medians in ms of three rounds of five runs, with the time to find the files.

| | files read | platelet | Polars | ratio |
|---|--:|--:|--:|--:|
| all | 84 of 84 | 11.1 | 18.6 | 0.59 |
| all, grouped by year and month | 84 of 84 | 7.4 | 13.7 | 0.54 |
| all, `hive_partitioning=False` | 84 | 11.4 | 18.5 | 0.62 |
| one year | 12 of 84 | 3.4 | 5.6 | 0.61 |
| one month | 1 of 84 | 2.1 | 3.4 | 0.63 |
| the same month, by a date in the files | 84 | 3.7 | 5.3 | 0.71 |
| a condition on folders and rows | 13 of 84 | 3.9 | 7.6 | 0.52 |
| nothing | 0 of 84 | 1.6 | 2.2 | 0.72 |
| one day | 1 of 2,526 | 45.2 | 48.4 | 0.93 |
| all days | 2,526 of 2,526 | 97.1 | 111.7 | 0.87 |

Leaving files out saves less than one might think where the statistics of row groups do the same and footers are in memory: 2.1 ms against 3.7. With thousands of files the time goes to the
system, which lists the folders: 43 of the 49 ms of CPU that `scan_parquet` takes for 2,526 of them. The types, the filter and the one file come to about 3 ms.

Other scans are as fast as before, by `bench/ab.py` against 0.2.0: PDS-H at SF 1 0.994, 25 core queries 1.007, peak memory 0.98 and 0.99. `spike` showed 1.19 and `j4` 1.18 in that run, and 1.00 and 1.04
when repeated with nine rounds of nine runs. The Linux x86-64 wheel went from 2,160,394 to 2,173,994 bytes.

On top of contracts and Blood 0.0.24, against that branch alone: PDS-H at SF 1 1.008, 25 core queries 0.997, peak memory 0.98 and 1.00, and the table above comes out the same within 0.05. The wheel has 2,115,263 bytes.
