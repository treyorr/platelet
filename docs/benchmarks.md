# Benchmarks

platelet is faster than Polars in 23 of 25 queries, and faster than pandas in all 18 that have a pandas version.

The 25 queries are scans, filters, group-bys, single joins and sorts on generated data, one or two tables at a time, on one Apple M4. Queries that
join many tables have [a section of their own](#pds-h-queries-that-join-many-tables), where platelet and Polars are about even. Nothing here was measured on Linux.

Against pandas 3.1.2 and Polars 2.2.0 with its streaming engine, on an Apple M4 with 10 cores and 16 GB, macOS 27, Python 3.13, 10 threads each. A time is the
median of 25 warm runs, five in each of five fresh processes that took turns, one process at a time. Memory is the most that the process ever held, its input
included. The pandas queries are the fastest spelling we found for each, and seven queries have none.

| 10 million rows | pandas | Polars | platelet | vs. pandas | vs. Polars | pandas, peak | Polars, peak | platelet, peak |
|---|--:|--:|--:|--:|--:|--:|--:|--:|
| Parquet: filter, group by 1,000 integers | 48.2 ms | 13.7 ms | 6.7 ms | 7.2x | 2.06x | 692 MiB | 461 MiB | 134 MiB |
| … by 100 strings | 37.5 ms | 14.8 ms | 6.2 ms | 6.0x | 2.39x | 547 MiB | 447 MiB | 132 MiB |
| … by nearly unique integers | 245.4 ms | 53.2 ms | 30.7 ms | 8.0x | 1.73x | 1,903 MiB | 678 MiB | 405 MiB |
| … on a file that Polars wrote |  | 17.1 ms | 13.7 ms |  | 1.25x |  | 431 MiB | 125 MiB |
| … with 10% nulls |  | 15.0 ms | 10.1 ms |  | 1.48x |  | 446 MiB | 145 MiB |
| Parquet: filter on a sorted column | 7.9 ms | 6.4 ms | 1.5 ms | 5.4x | 4.36x | 242 MiB | 182 MiB | 100 MiB |
| Parquet: 50M rows, all columns, group by | 526.6 ms | 156.7 ms | 96.8 ms | 5.4x | 1.62x | 3,132 MiB | 1,670 MiB | 197 MiB |
| CSV: group by 1,000 integers | 166.2 ms | 95.6 ms | 59.4 ms | 2.8x | 1.61x | 1,910 MiB | 812 MiB | 154 MiB |
| Group by, q1: sum by 100 strings | 67.7 ms | 8.9 ms | 6.2 ms | 10.9x | 1.43x | 2,028 MiB | 2,413 MiB | 2,625 MiB |
| q2: sum by two strings | 164.4 ms | 23.7 ms | 15.9 ms | 10.3x | 1.49x | 2,304 MiB | 2,515 MiB | 2,681 MiB |
| q3: sum, mean by 100,000 strings | 200.8 ms | 69.6 ms | 41.5 ms | 4.8x | 1.68x | 2,027 MiB | 2,734 MiB | 3,157 MiB |
| q4: three means by 100 integers |  | 8.6 ms | 7.9 ms |  | 1.09x |  | 2,399 MiB | 2,631 MiB |
| q5: three sums by 100,000 integers | 116.7 ms | 46.3 ms | 38.6 ms | 3.0x | 1.20x | 2,175 MiB | 2,611 MiB | 3,139 MiB |
| q6: median, sd by two integers |  | 75.0 ms | 54.6 ms |  | 1.37x |  | 2,963 MiB | 3,134 MiB |
| q7: max - min by 100,000 strings | 176.0 ms | 66.3 ms | 42.4 ms | 4.2x | 1.56x | 2,028 MiB | 2,698 MiB | 3,167 MiB |
| q8: two largest per group |  | 94.8 ms | 77.2 ms |  | 1.23x |  | 2,780 MiB | 3,095 MiB |
| q9: r squared by a string and an integer |  | 27.9 ms | 30.5 ms |  | **0.91x** |  | 2,562 MiB | 2,762 MiB |
| q10: sum, count by all six keys |  | 247.3 ms | 295.0 ms |  | **0.84x** |  | 4,763 MiB | 4,595 MiB |
| Join, j1: small table | 217.6 ms | 30.1 ms | 26.7 ms | 8.2x | 1.13x | 2,470 MiB | 3,876 MiB | 3,252 MiB |
| j2: medium table | 266.3 ms | 38.7 ms | 30.3 ms | 8.8x | 1.27x | 2,706 MiB | 4,286 MiB | 3,428 MiB |
| j3: medium table, left join | 221.0 ms | 32.8 ms | 13.7 ms | 16.1x | 2.39x | 2,143 MiB | 3,830 MiB | 2,685 MiB |
| j4: medium table, on strings | 577.7 ms | 47.3 ms | 36.4 ms | 15.9x | 1.30x | 3,257 MiB | 4,182 MiB | 3,362 MiB |
| j5: table of the same size | 1,375.0 ms | 311.3 ms | 144.8 ms | 9.5x | 2.15x | 4,981 MiB | 4,990 MiB | 4,762 MiB |
| Sort by a float | 1,067.5 ms | 52.7 ms | 41.9 ms | 25.5x | 1.26x | 1,790 MiB | 1,945 MiB | 2,280 MiB |
| Filter half the rows, compute a column | 18.0 ms | 6.0 ms | 4.9 ms | 3.6x | 1.21x | 1,720 MiB | 1,589 MiB | 1,602 MiB |

## What to know about these numbers

- **Polars is faster in q9 and q10.** q9 is the square of a correlation. Polars has `corr`, and platelet computes it from sums. In q10 nearly every row is a group of its own.
- Polars is also ahead in the first run of a new process in four queries: q9, q10, j1 and j2.
- Queries on files take platelet 12% to 60% of the memory that Polars takes, and 6% to 42% of what pandas takes.
- Data that is in memory already is another matter. Grouping and sorting it takes platelet up to 20% more than Polars, and up to 56% more than pandas. In the
  joins platelet needs less than Polars, and up to 32% more than pandas.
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
| all | 516 ms | 542 ms | **1.02** | 5,025 ms | 4,544 ms | 0.90 | | | 0.35 |

- At scale factor 10, platelet is faster in 17 of 22 queries, and takes about a third of the memory. At scale factor 1 it is faster in 9 of 22.
- q10 at scale factor 1 is the worst: it takes platelet 1.3 times as long.
- q21 is the one query for which platelet takes more memory than Polars.
- Same machine and versions as above. Medians of 12 warm runs, four in each of three fresh processes. The time includes the scan, and the files are in the page cache.
- These aren't TPC-H results, and can't be compared with any: the data and the rules differ.

## Size and import

| | pandas | Polars | platelet |
|---|--:|--:|--:|
| Download | 17.1 MB | 46.6 MB | 2.0 MB |
| Installed | 65.1 MB | 155.1 MB | 4.1 MB |
| `import`, on top of starting Python | 210 ms | 76 ms | 2 ms |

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
