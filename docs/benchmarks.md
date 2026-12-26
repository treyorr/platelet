# Benchmarks

platelet is faster than Polars in all 25 queries, and faster than pandas in all 18 that have a pandas version.

The 25 queries are scans, filters, group-bys, single joins and sorts on generated data, one or two tables at a time, on one Apple M4. Queries that
join many tables have [a section of their own](#pds-h-queries-that-join-many-tables), where it is faster in all 22. Copying
whole files is [where Polars still wins some](#writing-files). Nothing here was measured on Linux.

Against pandas 3.1.2 and Polars 2.2.0 with its streaming engine, on an Apple M4 with 10 cores and 16 GB, macOS 27, Python 3.13, 10 threads each. A time is the
median of 25 warm runs, five in each of five fresh processes that took turns, one process at a time. Memory is the most that the process ever held, its input
included. The pandas queries are the fastest spelling we found for each, and seven queries have none.

| 10 million rows | pandas | Polars | platelet | vs. pandas | vs. Polars | pandas, peak | Polars, peak | platelet, peak |
|---|--:|--:|--:|--:|--:|--:|--:|--:|
| Parquet: filter, group by 1,000 integers | 47.8 ms | 13.4 ms | 6.6 ms | 7.3x | 2.03x | 687 MiB | 455 MiB | 135 MiB |
| … by 100 strings | 38.3 ms | 14.6 ms | 6.1 ms | 6.3x | 2.40x | 560 MiB | 441 MiB | 132 MiB |
| … by nearly unique integers | 252.7 ms | 54.8 ms | 34.9 ms | 7.2x | 1.57x | 1,894 MiB | 668 MiB | 408 MiB |
| … on a file that Polars wrote |  | 17.2 ms | 13.9 ms |  | 1.24x |  | 450 MiB | 128 MiB |
| … with 10% nulls |  | 15.0 ms | 9.8 ms |  | 1.52x |  | 440 MiB | 147 MiB |
| Parquet: filter on a sorted column | 8.2 ms | 6.4 ms | 1.2 ms | 6.6x | 5.23x | 250 MiB | 180 MiB | 113 MiB |
| Parquet: 50M rows, all columns, group by | 555.2 ms | 165.4 ms | 96.6 ms | 5.7x | 1.71x | 3,129 MiB | 1,616 MiB | 197 MiB |
| CSV: group by 1,000 integers | 169.9 ms | 99.7 ms | 57.8 ms | 2.9x | 1.72x | 1,934 MiB | 811 MiB | 152 MiB |
| Group by, q1: sum by 100 strings | 68.7 ms | 8.9 ms | 4.5 ms | 15.3x | 1.99x | 2,023 MiB | 2,391 MiB | 2,361 MiB |
| q2: sum by two strings | 167.3 ms | 25.1 ms | 12.4 ms | 13.5x | 2.03x | 2,297 MiB | 2,530 MiB | 2,421 MiB |
| q3: sum, mean by 100,000 strings | 201.4 ms | 71.5 ms | 44.8 ms | 4.5x | 1.60x | 2,033 MiB | 2,728 MiB | 2,959 MiB |
| q4: three means by 100 integers |  | 8.8 ms | 5.7 ms |  | 1.53x |  | 2,385 MiB | 2,359 MiB |
| q5: three sums by 100,000 integers | 118.2 ms | 47.4 ms | 37.8 ms | 3.1x | 1.25x | 2,183 MiB | 2,642 MiB | 2,858 MiB |
| q6: median, sd by two integers |  | 79.1 ms | 49.6 ms |  | 1.59x |  | 2,951 MiB | 2,854 MiB |
| q7: max - min by 100,000 strings | 176.9 ms | 71.2 ms | 45.6 ms | 3.9x | 1.56x | 2,034 MiB | 2,714 MiB | 2,992 MiB |
| q8: two largest per group |  | 100.4 ms | 74.4 ms |  | 1.35x |  | 2,771 MiB | 2,786 MiB |
| q9: r squared by a string and an integer |  | 28.6 ms | 24.9 ms |  | 1.15x |  | 2,552 MiB | 2,479 MiB |
| q10: sum, count by all six keys |  | 279.6 ms | 210.3 ms |  | 1.33x |  | 4,600 MiB | 4,491 MiB |
| Join, j1: small table | 219.2 ms | 32.2 ms | 28.8 ms | 7.6x | 1.12x | 2,407 MiB | 3,893 MiB | 3,030 MiB |
| j2: medium table | 269.0 ms | 42.6 ms | 31.9 ms | 8.4x | 1.33x | 2,714 MiB | 4,272 MiB | 3,236 MiB |
| j3: medium table, left join | 223.4 ms | 34.7 ms | 13.3 ms | 16.7x | 2.60x | 2,162 MiB | 3,733 MiB | 2,501 MiB |
| j4: medium table, on strings | 587.5 ms | 49.8 ms | 36.1 ms | 16.3x | 1.38x | 3,259 MiB | 4,176 MiB | 3,179 MiB |
| j5: table of the same size | 1,434.1 ms | 366.7 ms | 215.8 ms | 6.6x | 1.70x | 4,146 MiB | 4,463 MiB | 4,230 MiB |
| Sort by a float | 1,084.8 ms | 54.3 ms | 42.6 ms | 25.5x | 1.28x | 1,818 MiB | 1,948 MiB | 2,130 MiB |
| Filter half the rows, compute a column | 18.3 ms | 6.2 ms | 5.1 ms | 3.6x | 1.22x | 1,757 MiB | 1,604 MiB | 1,461 MiB |

## What to know about these numbers

- Polars is ahead in the first run of a new process in two queries: j1 and j2. The lead of platelet is smallest in j1 and q9.
- Queries on files take platelet 12% to 63% of the memory that Polars takes, and 6% to 45% of what pandas takes.
- Data that is in memory already is another matter. Grouping and sorting it takes platelet up to 10% more than Polars, and up to 47% more than pandas. In the
  joins platelet needs less than Polars, and up to 26% more than pandas.
- j5 needs more memory than this machine had free, so its times vary: the slowest of the 25 runs took 501 ms on platelet and 677 ms on Polars.
- pandas runs most of these queries on one thread. It reads the CSV file with `engine="pyarrow"`, which is its fastest; its C engine takes about five times
  as long and less than half the memory.
- The joins and q10 need several gigabytes. When another process held gigabytes too, and this machine began to swap, joins that write most of their
  rows took platelet about twice as long as Polars.
- Polars computes the median in q6 outside its streaming engine.
- It is one machine and one kind of data. The queries q1 to q10 and the joins are modelled on [db-benchmark](https://github.com/duckdblabs/db-benchmark).

## PDS-H: queries that join many tables

The 22 queries of the [Polars Decision Support benchmark](https://github.com/pola-rs/polars-benchmark), which derives from TPC-H, run on platelet as Polars'
repository has them, with `platelet` imported for `polars`. Every result is compared with that of Polars, and at scale factor 1 with the published answers.

A ratio is platelet divided by Polars, so **more than 1 means that platelet is slower or takes more memory**. Scale factor 1 is 0.25 GB of Parquet, 10 is 2.6 GB.
Memory is for scale factor 10. The last line has sums, and the geometric means of the ratios.

| | Polars, SF 1 | platelet | ratio | Polars, SF 10 | platelet | ratio | Polars, peak | platelet, peak | ratio |
|---|--:|--:|--:|--:|--:|--:|--:|--:|--:|
| q1 | 41.2 ms | 22.9 ms | 0.56 | 391 ms | 200 ms | 0.51 | 1,307 MiB | 171 MiB | 0.13 |
| q2 | 6.0 ms | 4.8 ms | 0.79 | 38 ms | 23 ms | 0.61 | 386 MiB | 138 MiB | 0.36 |
| q3 | 27.6 ms | 20.4 ms | 0.74 | 247 ms | 164 ms | 0.66 | 855 MiB | 248 MiB | 0.29 |
| q4 | 12.7 ms | 8.7 ms | 0.68 | 112 ms | 73 ms | 0.66 | 823 MiB | 179 MiB | 0.22 |
| q5 | 26.1 ms | 22.6 ms | 0.87 | 291 ms | 195 ms | 0.67 | 925 MiB | 318 MiB | 0.34 |
| q6 | 17.0 ms | 10.3 ms | 0.60 | 156 ms | 91 ms | 0.58 | 739 MiB | 130 MiB | 0.18 |
| q7 | 28.8 ms | 22.1 ms | 0.77 | 310 ms | 197 ms | 0.64 | 944 MiB | 344 MiB | 0.36 |
| q8 | 33.5 ms | 24.2 ms | 0.72 | 344 ms | 218 ms | 0.63 | 1,081 MiB | 206 MiB | 0.19 |
| q9 | 41.3 ms | 38.3 ms | 0.93 | 423 ms | 361 ms | 0.85 | 1,190 MiB | 721 MiB | 0.61 |
| q10 | 40.2 ms | 30.3 ms | 0.76 | 341 ms | 241 ms | 0.71 | 1,269 MiB | 802 MiB | 0.63 |
| q11 | 6.6 ms | 3.1 ms | 0.47 | 47 ms | 21 ms | 0.45 | 714 MiB | 157 MiB | 0.22 |
| q12 | 13.2 ms | 9.4 ms | 0.71 | 110 ms | 72 ms | 0.66 | 692 MiB | 164 MiB | 0.24 |
| q13 | 29.8 ms | 18.3 ms | 0.62 | 291 ms | 138 ms | 0.47 | 1,285 MiB | 709 MiB | 0.55 |
| q14 | 23.7 ms | 15.7 ms | 0.66 | 216 ms | 137 ms | 0.63 | 908 MiB | 254 MiB | 0.28 |
| q15 | 17.8 ms | 13.7 ms | 0.77 | 205 ms | 147 ms | 0.71 | 933 MiB | 287 MiB | 0.31 |
| q16 | 7.5 ms | 7.3 ms | 0.98 | 44 ms | 32 ms | 0.73 | 400 MiB | 239 MiB | 0.60 |
| q17 | 17.7 ms | 11.5 ms | 0.65 | 153 ms | 96 ms | 0.63 | 808 MiB | 142 MiB | 0.18 |
| q18 | 32.3 ms | 18.0 ms | 0.56 | 359 ms | 143 ms | 0.40 | 1,680 MiB | 641 MiB | 0.38 |
| q19 | 25.0 ms | 18.3 ms | 0.73 | 217 ms | 155 ms | 0.71 | 819 MiB | 165 MiB | 0.20 |
| q20 | 24.7 ms | 13.5 ms | 0.55 | 274 ms | 122 ms | 0.45 | 1,400 MiB | 188 MiB | 0.13 |
| q21 | 35.4 ms | 23.4 ms | 0.66 | 457 ms | 226 ms | 0.49 | 1,282 MiB | 584 MiB | 0.46 |
| q22 | 9.5 ms | 5.2 ms | 0.54 | 48 ms | 36 ms | 0.76 | 415 MiB | 201 MiB | 0.48 |
| all | 518 ms | 362 ms | 0.68 | 5,074 ms | 3,091 ms | 0.61 | | | 0.30 |

- platelet is faster in all 22 queries at both scale factors, and takes less memory in each. At scale factor 10 it takes less than a third.
- q16 at scale factor 1 is a tie: 7.3 ms and 7.5 ms are closer than two runs of one library are. q9 is the next closest.
- Same machine and versions as above. Medians of 15 warm runs, five in each of three fresh processes. The time includes the scan, and the files are in the page cache.
- These aren't TPC-H results, and can't be compared with any: the data and the rules differ.

## Writing files

The table `lineitem` of PDS-H at scale factor 1, six million rows, read from Parquet and written by `sink_parquet` or `sink_csv` as it is, or after a filter, a join or a group-by. The
files go to a RAM disk, as the SSD of this machine is slower than either library and slows down when it gets warm. Medians of 15 warm runs, as above.

| | Polars | platelet | ratio | peak memory, ratio | file, Polars | file, platelet |
|---|--:|--:|--:|--:|--:|--:|
| Parquet copy, zstd | 301 ms | 252 ms | 0.84 | 0.67 | 160 MiB | 143 MiB |
| Parquet copy, snappy | 209 ms | 196 ms | 0.94 | 0.71 | 223 MiB | 196 MiB |
| Parquet copy, lz4 | 221 ms | 230 ms | **1.04** | 0.66 | 232 MiB | 202 MiB |
| Parquet copy, uncompressed | 159 ms | 170 ms | **1.07** | 0.72 | 435 MiB | 348 MiB |
| Parquet, six columns of numbers | 104 ms | 72 ms | 0.69 | 0.52 | 74 MiB | 66 MiB |
| Parquet, filter | 76 ms | 57 ms | 0.75 | 0.71 | 27 MiB | 23 MiB |
| Parquet, join | 115 ms | 76 ms | 0.66 | 0.89 | 50 MiB | 40 MiB |
| Parquet, group-by | 44 ms | 27 ms | 0.61 | 0.39 | 10 MiB | 9 MiB |
| CSV copy | 304 ms | 198 ms | 0.65 | 0.40 | 717 MiB | 717 MiB |
| CSV, six columns of numbers | 105 ms | 64 ms | 0.61 | 0.35 | 238 MiB | 238 MiB |
| CSV, filter | 94 ms | 62 ms | 0.66 | 0.38 | 138 MiB | 138 MiB |
| all, geometric mean | | | 0.76 | 0.55 | | |

- Polars is faster at copying all columns with lz4 or without compression, by 4% and 7%. platelet's files are 13% and 20% smaller there.

## Size and import

| | pandas | Polars | platelet |
|---|--:|--:|--:|
| Download | 17.1 MB | 46.6 MB | 2.0 MB |
| Installed | 65.1 MB | 155.1 MB | 4.5 MB |
| `import`, on top of starting Python | 219 ms | 81 ms | 2 ms |

pandas is counted with NumPy and its other requirements, but without pyarrow, which it needs for Parquet: another 38.8 MB to download.
Its import time includes pyarrow, which pandas loads where it is installed.

## Run it yourself

```
python bench/run.py
```

It takes about ten minutes. No time is printed until the results have been compared. The numbers above are from [bench/results.json](../bench/results.json), and
[bench/cases.py](../bench/cases.py) has every query.

```
python bench/pdsh.py --sf 10
```

This one downloads the queries of PDS-H and generates the data the first time, which needs `tpchgen-cli`. Its numbers above are from
[bench/pdsh-sf1.json](../bench/pdsh-sf1.json) and [bench/pdsh-sf10.json](../bench/pdsh-sf10.json).

```
python bench/sinks.py polars now --rounds 3 --dir DIR
```

This one writes files into `DIR`, and uses the tables that the one before has made.
