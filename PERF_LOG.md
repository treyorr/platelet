# Performance log

Work on branch `perf-next-gen`, off `now-roadmap`. The newest state comes first, and the log of what was tried is at the end.
Ratios are platelet / Polars unless a line says otherwise, so above 1 is worse. Apple M4 (4 fast and 6 slow cores, 16 GB), Polars 2.2.0 streaming.

## State

Blood 0.0.23. Against the engine at the start of the branch (`bench/ab.py`, new time / old time): PDS-H SF 10 time 0.68 and memory 0.84, SF 1 time 0.68 and memory 0.94,
core suite time 0.98 (products of measured steps).
The published comparison with Polars in `docs/benchmarks.md` is still that of 0.1.0 (SF 10 time 0.90, SF 1 time 1.02).

### PDS-H against Polars

Commit `358088a`, one round of five runs (`bench/pdsh.py`). Warm medians in ms, peak RSS in MiB. The published numbers will be three rounds.

| | SF 10 Polars | platelet | ratio | MiB Polars | platelet | ratio | SF 1 Polars | platelet | ratio | MiB Polars | platelet | ratio |
|---|--:|--:|--:|--:|--:|--:|--:|--:|--:|--:|--:|--:|
| q1 | 399.8 | 202.4 | 0.51 | 1332 | 169 | 0.13 | 42.2 | 24.0 | 0.57 | 483 | 167 | 0.35 |
| q2 | 38.2 | 22.9 | 0.60 | 390 | 138 | 0.36 | 6.2 | 4.9 | 0.80 | 206 | 117 | 0.56 |
| q3 | 249.6 | 166.8 | 0.67 | 831 | 246 | 0.30 | 26.5 | 20.7 | 0.78 | 301 | 155 | 0.51 |
| q4 | 112.4 | 73.6 | 0.66 | 807 | 183 | 0.23 | 12.8 | 8.7 | 0.68 | 298 | 132 | 0.44 |
| q5 | 291.9 | 197.8 | 0.68 | 937 | 335 | 0.36 | 25.9 | 22.2 | 0.86 | 313 | 161 | 0.51 |
| q6 | 157.0 | 90.8 | 0.58 | 749 | 130 | 0.17 | 16.9 | 10.3 | 0.61 | 280 | 136 | 0.48 |
| q7 | 313.4 | 200.4 | 0.64 | 958 | 360 | 0.38 | 29.3 | 21.9 | 0.75 | 331 | 166 | 0.50 |
| q8 | 338.1 | 221.5 | 0.66 | 1124 | 205 | 0.18 | 33.8 | 24.8 | 0.74 | 378 | 161 | 0.42 |
| q9 | 422.5 | 366.4 | 0.87 | 1150 | 753 | 0.65 | 41.2 | 38.1 | 0.92 | 424 | 201 | 0.48 |
| q10 | 341.6 | 242.4 | 0.71 | 1265 | 799 | 0.63 | 40.3 | 31.1 | 0.77 | 441 | 227 | 0.51 |
| q11 | 46.5 | 20.3 | 0.44 | 674 | 157 | 0.23 | 7.1 | 3.2 | 0.46 | 237 | 123 | 0.52 |
| q12 | 109.7 | 72.2 | 0.66 | 736 | 169 | 0.23 | 13.0 | 9.5 | 0.73 | 267 | 133 | 0.50 |
| q13 | 289.8 | 179.6 | 0.62 | 1245 | 909 | 0.73 | 29.9 | 21.2 | 0.71 | 413 | 185 | 0.45 |
| q14 | 216.3 | 144.9 | 0.67 | 892 | 299 | 0.34 | 23.7 | 16.3 | 0.69 | 313 | 147 | 0.47 |
| q15 | 206.4 | 153.2 | 0.74 | 892 | 287 | 0.32 | 17.9 | 13.7 | 0.77 | 310 | 147 | 0.47 |
| q16 | 45.1 | 34.1 | 0.76 | 411 | 247 | 0.60 | 7.6 | 7.7 | 1.01 | 201 | 125 | 0.62 |
| q17 | 153.9 | 96.6 | 0.63 | 793 | 146 | 0.18 | 17.7 | 11.5 | 0.65 | 292 | 131 | 0.45 |
| q18 | 363.7 | 142.8 | 0.39 | 1698 | 639 | 0.38 | 31.8 | 18.0 | 0.56 | 413 | 178 | 0.43 |
| q19 | 218.2 | 155.9 | 0.71 | 797 | 163 | 0.20 | 24.4 | 18.2 | 0.75 | 317 | 156 | 0.49 |
| q20 | 273.3 | 125.4 | 0.46 | 1408 | 189 | 0.13 | 24.6 | 13.6 | 0.55 | 345 | 151 | 0.44 |
| q21 | 457.4 | 225.9 | 0.49 | 1265 | 580 | 0.46 | 36.2 | 22.9 | 0.63 | 530 | 170 | 0.32 |
| q22 | 46.9 | 35.9 | 0.77 | 404 | 200 | 0.50 | 9.3 | 5.5 | 0.59 | 203 | 115 | 0.57 |
| **geomean** | | | **0.62** | | | **0.31** | | | **0.70** | | | **0.47** |

### Streaming sinks against Polars

`bench/sinks.py`, lineitem at SF 1 into a RAM disk, since the SSD throttles and hides the engine. Medians in ms, one round.

| | Polars | platelet | time | memory | file MiB Polars | platelet |
|---|--:|--:|--:|--:|--:|--:|
| parquet_copy_zstd | 298 | 270 | 0.91 | 0.71 | 160 | 146 |
| parquet_copy_snappy | 212 | 207 | 0.98 | 0.65 | 223 | 207 |
| parquet_copy_lz4 | 221 | 240 | 1.09 | 0.74 | 232 | 214 |
| parquet_copy_uncompressed | 158 | 171 | 1.08 | 0.66 | 435 | 391 |
| parquet_numbers | 103 | 84 | 0.81 | 0.50 | 74 | 68 |
| parquet_filter | 77 | 60 | 0.78 | 0.67 | 27 | 23 |
| parquet_join | 114 | 87 | 0.77 | 0.95 | 50 | 42 |
| parquet_group | 42 | 24 | 0.57 | 0.38 | 10.4 | 8.6 |
| csv_copy | 304 | 199 | 0.65 | 0.36 | 717 | 717 |
| csv_numbers | 106 | 64 | 0.60 | 0.33 | 238 | 238 |
| csv_filter | 94 | 63 | 0.67 | 0.38 | 138 | 138 |
| **geomean** | | | **0.80** | **0.55** | | |

### Left out: NDJSON and Decimal

Both were on the list "if the wheel stays comfortably under 2.2 MB". With windows the largest wheel, Linux x86-64, has 2,134,732 bytes. JSON lines need a splitter of their own (a
key for each value, and values that don't touch), unescaping, and inference over keys that come and go, of the CSV reader only the parsing of numbers can be shared; Decimal would
add a 128-bit variant to most kernels. Either would use up most of the 65 KB that are left, so neither was begun.

## How to measure

- `bench/sinks.py polars NAME --dir DIR` compares two builds, or one and Polars, on writing files. It checks that they hold the same rows before it times them.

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
