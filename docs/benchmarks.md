# Benchmarks

platelet is faster than Polars in all 25 queries, and faster than pandas in all 18 that have a pandas version.

The 25 queries are scans, filters, group-bys, single joins and sorts on generated data, one or two tables at a time, on one Apple M4. Queries that
join many tables have [a section of their own](#pds-h-queries-that-join-many-tables), where platelet and Polars are about even. Nothing here was measured on Linux.

Against pandas 3.1.2 and Polars 2.2.0 with its streaming engine, on an Apple M4 with 10 cores and 16 GB, macOS 27, Python 3.13, 10 threads each. A time is the
median of 25 warm runs, five in each of five fresh processes that took turns, one process at a time. Memory is the most that the process ever held, its input
included. The pandas queries are the fastest spelling we found for each, and seven queries have none.

| 10 million rows | pandas | Polars | platelet | vs. pandas | vs. Polars | pandas, peak | Polars, peak | platelet, peak |
|---|--:|--:|--:|--:|--:|--:|--:|--:|
| Parquet: filter, group by 1,000 integers | 47.0 ms | 13.3 ms | 6.8 ms | 6.9x | 1.95x | 690 MiB | 446 MiB | 134 MiB |
| … by 100 strings | 38.0 ms | 14.7 ms | 6.5 ms | 5.9x | 2.27x | 557 MiB | 441 MiB | 131 MiB |
| … by nearly unique integers | 253.1 ms | 54.7 ms | 34.1 ms | 7.4x | 1.60x | 1,903 MiB | 690 MiB | 405 MiB |
| … on a file that Polars wrote |  | 17.5 ms | 13.9 ms |  | 1.26x |  | 434 MiB | 126 MiB |
| … with 10% nulls |  | 14.9 ms | 10.0 ms |  | 1.49x |  | 438 MiB | 145 MiB |
| Parquet: filter on a sorted column | 8.1 ms | 6.4 ms | 1.3 ms | 6.5x | 5.11x | 246 MiB | 184 MiB | 113 MiB |
| Parquet: 50M rows, all columns, group by | 546.3 ms | 163.4 ms | 100.7 ms | 5.4x | 1.62x | 3,127 MiB | 1,653 MiB | 199 MiB |
| CSV: group by 1,000 integers | 168.1 ms | 98.2 ms | 56.6 ms | 3.0x | 1.73x | 1,925 MiB | 809 MiB | 152 MiB |
| Group by, q1: sum by 100 strings | 68.1 ms | 9.3 ms | 4.5 ms | 15.2x | 2.09x | 2,032 MiB | 2,391 MiB | 2,368 MiB |
| q2: sum by two strings | 165.1 ms | 24.4 ms | 12.4 ms | 13.3x | 1.96x | 2,306 MiB | 2,516 MiB | 2,424 MiB |
| q3: sum, mean by 100,000 strings | 204.8 ms | 72.0 ms | 45.0 ms | 4.6x | 1.60x | 2,032 MiB | 2,738 MiB | 2,950 MiB |
| q4: three means by 100 integers |  | 8.8 ms | 5.7 ms |  | 1.53x |  | 2,386 MiB | 2,362 MiB |
| q5: three sums by 100,000 integers | 118.7 ms | 49.4 ms | 39.6 ms | 3.0x | 1.25x | 2,178 MiB | 2,610 MiB | 2,857 MiB |
| q6: median, sd by two integers |  | 83.6 ms | 51.7 ms |  | 1.62x |  | 2,959 MiB | 2,864 MiB |
| q7: max - min by 100,000 strings | 176.7 ms | 72.4 ms | 47.8 ms | 3.7x | 1.51x | 2,043 MiB | 2,697 MiB | 2,986 MiB |
| q8: two largest per group |  | 101.9 ms | 75.4 ms |  | 1.35x |  | 2,792 MiB | 2,773 MiB |
| q9: r squared by a string and an integer |  | 29.8 ms | 25.2 ms |  | 1.18x |  | 2,549 MiB | 2,477 MiB |
| q10: sum, count by all six keys |  | 261.2 ms | 214.5 ms |  | 1.22x |  | 4,743 MiB | 4,521 MiB |
| Join, j1: small table | 219.4 ms | 31.6 ms | 28.6 ms | 7.7x | 1.10x | 2,470 MiB | 3,894 MiB | 3,032 MiB |
| j2: medium table | 270.0 ms | 38.6 ms | 31.7 ms | 8.5x | 1.22x | 2,692 MiB | 4,305 MiB | 3,244 MiB |
| j3: medium table, left join | 222.6 ms | 34.2 ms | 13.0 ms | 17.1x | 2.63x | 2,131 MiB | 3,834 MiB | 2,509 MiB |
| j4: medium table, on strings | 586.9 ms | 49.1 ms | 36.2 ms | 16.2x | 1.36x | 3,220 MiB | 4,152 MiB | 3,182 MiB |
| j5: table of the same size | 1,414.2 ms | 318.2 ms | 146.9 ms | 9.6x | 2.17x | 5,094 MiB | 5,039 MiB | 4,382 MiB |
| Sort by a float | 1,082.2 ms | 54.6 ms | 42.8 ms | 25.3x | 1.27x | 1,788 MiB | 1,963 MiB | 2,129 MiB |
| Filter half the rows, compute a column | 18.6 ms | 6.3 ms | 5.2 ms | 3.6x | 1.21x | 1,655 MiB | 1,587 MiB | 1,470 MiB |

## What to know about these numbers

- The smallest leads over Polars are in j1 and q9, at 1.10x and 1.18x. Polars is ahead in the first run of a new process in one query, j1.
- Queries on files take platelet 12% to 62% of the memory that Polars takes, and 6% to 46% of what pandas takes.
- Data that is in memory already is another matter. Grouping and sorting it takes platelet up to 11% more than Polars, and up to 46% more than pandas. In the
  joins platelet needs less than Polars, and up to 23% more than pandas.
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
Memory is for scale factor 10. The last line has the sums of the times, and the geometric means of the peaks and of the ratios.

| | Polars, SF 1 | platelet | ratio | Polars, SF 10 | platelet | ratio | Polars, peak | platelet, peak | ratio |
|---|--:|--:|--:|--:|--:|--:|--:|--:|--:|
| q1 | 40.7 ms | 39.0 ms | 0.96 | 388 ms | 346 ms | 0.89 | 1,345 MiB | 181 MiB | 0.13 |
| q2 | 6.1 ms | 5.5 ms | 0.91 | 37 ms | 36 ms | 0.98 | 416 MiB | 139 MiB | 0.33 |
| q3 | 26.7 ms | 27.6 ms | **1.03** | 245 ms | 217 ms | 0.89 | 856 MiB | 249 MiB | 0.29 |
| q4 | 12.8 ms | 14.8 ms | **1.16** | 111 ms | 118 ms | **1.06** | 799 MiB | 186 MiB | 0.23 |
| q5 | 26.0 ms | 30.9 ms | **1.19** | 286 ms | 263 ms | 0.92 | 944 MiB | 330 MiB | 0.35 |
| q6 | 17.0 ms | 14.2 ms | 0.83 | 153 ms | 121 ms | 0.79 | 792 MiB | 135 MiB | 0.17 |
| q7 | 28.9 ms | 31.0 ms | **1.07** | 307 ms | 265 ms | 0.86 | 999 MiB | 331 MiB | 0.33 |
| q8 | 33.3 ms | 33.1 ms | 0.99 | 339 ms | 287 ms | 0.85 | 1,136 MiB | 218 MiB | 0.19 |
| q9 | 40.9 ms | 49.5 ms | **1.21** | 418 ms | 448 ms | **1.07** | 1,209 MiB | 752 MiB | 0.62 |
| q10 | 40.0 ms | 51.2 ms | **1.28** | 336 ms | 304 ms | 0.90 | 1,268 MiB | 917 MiB | 0.72 |
| q11 | 6.7 ms | 5.7 ms | 0.86 | 46 ms | 38 ms | 0.83 | 691 MiB | 556 MiB | 0.80 |
| q12 | 13.3 ms | 13.6 ms | **1.02** | 109 ms | 98 ms | 0.90 | 713 MiB | 164 MiB | 0.23 |
| q13 | 29.6 ms | 33.3 ms | **1.13** | 290 ms | 291 ms | 1.00 | 1,252 MiB | 955 MiB | 0.76 |
| q14 | 24.0 ms | 21.6 ms | 0.90 | 216 ms | 175 ms | 0.81 | 908 MiB | 298 MiB | 0.33 |
| q15 | 18.1 ms | 16.9 ms | 0.93 | 203 ms | 187 ms | 0.92 | 930 MiB | 291 MiB | 0.31 |
| q16 | 7.5 ms | 9.4 ms | **1.25** | 44 ms | 44 ms | 0.98 | 403 MiB | 246 MiB | 0.61 |
| q17 | 18.1 ms | 15.8 ms | 0.87 | 151 ms | 130 ms | 0.86 | 801 MiB | 147 MiB | 0.18 |
| q18 | 32.4 ms | 35.9 ms | **1.11** | 359 ms | 384 ms | **1.07** | 1,712 MiB | 1,277 MiB | 0.75 |
| q19 | 24.8 ms | 26.6 ms | **1.07** | 216 ms | 203 ms | 0.94 | 858 MiB | 166 MiB | 0.19 |
| q20 | 24.5 ms | 17.0 ms | 0.70 | 270 ms | 165 ms | 0.61 | 1,383 MiB | 186 MiB | 0.13 |
| q21 | 35.4 ms | 38.3 ms | **1.08** | 450 ms | 371 ms | 0.82 | 1,270 MiB | 1,424 MiB | **1.12** |
| q22 | 9.3 ms | 11.0 ms | **1.18** | 48 ms | 53 ms | **1.10** | 411 MiB | 213 MiB | 0.52 |
| all | 516 ms | 542 ms | **1.02** | 5,025 ms | 4,544 ms | 0.90 | 896 MiB | 314 MiB | 0.35 |

- At scale factor 10, platelet is faster in 17 of 22 queries, and takes about a third of the memory. At scale factor 1 it is faster in 9 of 22.
- q10 at scale factor 1 is the worst: it takes platelet 1.3 times as long.
- q21 is the one query for which platelet takes more memory than Polars.
- Same machine and versions as above. Medians of 12 warm runs, four in each of three fresh processes. The time includes the scan, and the files are in the page cache.
- These aren't TPC-H results, and can't be compared with any: the data and the rules differ.

## Size and import

| | pandas | Polars | platelet |
|---|--:|--:|--:|
| Download | 17.1 MB | 46.6 MB | 1.9 MB |
| Installed | 65.1 MB | 155.1 MB | 4.1 MB |
| `import`, on top of starting Python | 217 ms | 80 ms | 2 ms |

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
