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
| q1 | 41.2 ms | 39.3 ms | 0.95 | 389 ms | 347 ms | 0.89 | 1,315 MiB | 179 MiB | 0.14 |
| q2 | 6.0 ms | 5.5 ms | 0.91 | 38 ms | 37 ms | 0.97 | 397 MiB | 140 MiB | 0.35 |
| q3 | 26.5 ms | 27.7 ms | **1.04** | 246 ms | 215 ms | 0.87 | 899 MiB | 247 MiB | 0.27 |
| q4 | 12.7 ms | 14.9 ms | **1.17** | 111 ms | 117 ms | **1.05** | 815 MiB | 185 MiB | 0.23 |
| q5 | 26.5 ms | 30.9 ms | **1.16** | 286 ms | 264 ms | 0.92 | 955 MiB | 334 MiB | 0.35 |
| q6 | 17.0 ms | 14.1 ms | 0.83 | 154 ms | 120 ms | 0.78 | 754 MiB | 134 MiB | 0.18 |
| q7 | 28.9 ms | 31.5 ms | **1.09** | 309 ms | 268 ms | 0.87 | 947 MiB | 328 MiB | 0.35 |
| q8 | 33.6 ms | 33.0 ms | 0.98 | 343 ms | 288 ms | 0.84 | 1,121 MiB | 219 MiB | 0.20 |
| q9 | 41.1 ms | 50.1 ms | **1.22** | 421 ms | 449 ms | **1.07** | 1,147 MiB | 751 MiB | 0.65 |
| q10 | 40.5 ms | 51.5 ms | **1.27** | 334 ms | 303 ms | 0.91 | 1,260 MiB | 913 MiB | 0.72 |
| q11 | 6.7 ms | 5.8 ms | 0.86 | 46 ms | 39 ms | 0.84 | 727 MiB | 558 MiB | 0.77 |
| q12 | 13.2 ms | 14.8 ms | **1.12** | 107 ms | 107 ms | 1.00 | 720 MiB | 165 MiB | 0.23 |
| q13 | 29.7 ms | 33.8 ms | **1.14** | 288 ms | 289 ms | 1.00 | 1,244 MiB | 952 MiB | 0.77 |
| q14 | 23.4 ms | 21.4 ms | 0.92 | 217 ms | 174 ms | 0.80 | 874 MiB | 296 MiB | 0.34 |
| q15 | 17.7 ms | 16.8 ms | 0.95 | 202 ms | 186 ms | 0.92 | 957 MiB | 292 MiB | 0.31 |
| q16 | 7.7 ms | 13.9 ms | **1.81** | 44 ms | 55 ms | **1.23** | 409 MiB | 249 MiB | 0.61 |
| q17 | 17.9 ms | 15.8 ms | 0.88 | 152 ms | 130 ms | 0.86 | 822 MiB | 147 MiB | 0.18 |
| q18 | 32.2 ms | 35.5 ms | **1.10** | 359 ms | 389 ms | **1.08** | 1,720 MiB | 1,274 MiB | 0.74 |
| q19 | 24.9 ms | 27.4 ms | **1.10** | 215 ms | 207 ms | 0.96 | 828 MiB | 167 MiB | 0.20 |
| q20 | 24.6 ms | 16.9 ms | 0.69 | 273 ms | 164 ms | 0.60 | 1,333 MiB | 183 MiB | 0.14 |
| q21 | 36.0 ms | 38.2 ms | **1.06** | 469 ms | 384 ms | 0.82 | 1,365 MiB | 1,420 MiB | **1.04** |
| q22 | 9.5 ms | 10.9 ms | **1.15** | 49 ms | 54 ms | **1.11** | 408 MiB | 210 MiB | 0.51 |
| all | 518 ms | 550 ms | **1.04** | 5,054 ms | 4,586 ms | 0.92 | | | 0.35 |

- At scale factor 10, platelet is faster in 15 of 22 queries, and takes about a third of the memory. At scale factor 1 it is faster in 9 of 22.
- q16 at scale factor 1 is the worst: it takes platelet 1.8 times as long. It groups by three texts, counts different values and sorts by texts.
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
