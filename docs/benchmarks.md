# Benchmarks

platelet is faster than Polars in all 25 queries, and faster than pandas in all 18 that have a pandas version.

The 25 queries are scans, filters, group-bys, single joins and sorts on generated data, one or two tables at a time, on one Apple M4. Queries that
join many tables have [a section of their own](#pds-h-queries-that-join-many-tables), where it is faster in all 22, and so does [writing files](#writing-files). Taken one
at a time, some [operators in memory](#single-operators-in-memory) are still faster in Polars. Nothing here was measured on Linux.

Against pandas 3.1.2 and Polars 2.2.0 with its streaming engine, on an Apple M4 with 10 cores and 16 GB, macOS 27, Python 3.13, 10 threads each. A time is the
median of 25 warm runs, five in each of five fresh processes that took turns, one process at a time. Memory is the most that the process ever held, its input
included. The pandas queries are the fastest spelling we found for each, and seven queries have none.

| 10 million rows | pandas | Polars | platelet | vs. pandas | vs. Polars | pandas, peak | Polars, peak | platelet, peak |
|---|--:|--:|--:|--:|--:|--:|--:|--:|
| Parquet: filter, group by 1,000 integers | 47.7 ms | 13.3 ms | 6.5 ms | 7.3x | 2.03x | 699 MiB | 447 MiB | 136 MiB |
| … by 100 strings | 38.3 ms | 14.5 ms | 6.1 ms | 6.3x | 2.38x | 556 MiB | 444 MiB | 132 MiB |
| … by nearly unique integers | 253.1 ms | 55.5 ms | 34.4 ms | 7.4x | 1.61x | 1,935 MiB | 690 MiB | 407 MiB |
| … on a file that Polars wrote |  | 17.5 ms | 14.0 ms |  | 1.25x |  | 448 MiB | 128 MiB |
| … with 10% nulls |  | 14.9 ms | 9.7 ms |  | 1.54x |  | 434 MiB | 147 MiB |
| Parquet: filter on a sorted column | 8.1 ms | 6.4 ms | 1.2 ms | 6.5x | 5.12x | 245 MiB | 179 MiB | 113 MiB |
| Parquet: 50M rows, all columns, group by | 541.3 ms | 161.2 ms | 95.3 ms | 5.7x | 1.69x | 3,132 MiB | 1,667 MiB | 198 MiB |
| CSV: group by 1,000 integers | 168.6 ms | 97.0 ms | 57.3 ms | 2.9x | 1.69x | 1,922 MiB | 810 MiB | 152 MiB |
| Group by, q1: sum by 100 strings | 68.4 ms | 8.9 ms | 4.6 ms | 15.0x | 1.95x | 2,017 MiB | 2,395 MiB | 2,365 MiB |
| q2: sum by two strings | 166.3 ms | 25.0 ms | 12.3 ms | 13.5x | 2.03x | 2,305 MiB | 2,530 MiB | 2,424 MiB |
| q3: sum, mean by 100,000 strings | 204.5 ms | 71.5 ms | 44.3 ms | 4.6x | 1.61x | 2,021 MiB | 2,722 MiB | 2,955 MiB |
| q4: three means by 100 integers |  | 8.8 ms | 5.9 ms |  | 1.50x |  | 2,383 MiB | 2,360 MiB |
| q5: three sums by 100,000 integers | 117.9 ms | 47.7 ms | 37.6 ms | 3.1x | 1.27x | 2,174 MiB | 2,607 MiB | 2,853 MiB |
| q6: median, sd by two integers |  | 79.9 ms | 50.2 ms |  | 1.59x |  | 2,949 MiB | 2,856 MiB |
| q7: max - min by 100,000 strings | 178.4 ms | 68.6 ms | 45.3 ms | 3.9x | 1.52x | 2,027 MiB | 2,714 MiB | 2,976 MiB |
| q8: two largest per group |  | 99.0 ms | 74.5 ms |  | 1.33x |  | 2,785 MiB | 2,788 MiB |
| q9: r squared by a string and an integer |  | 29.2 ms | 25.3 ms |  | 1.16x |  | 2,549 MiB | 2,478 MiB |
| q10: sum, count by all six keys |  | 255.6 ms | 208.6 ms |  | 1.23x |  | 4,759 MiB | 4,504 MiB |
| Join, j1: small table | 218.8 ms | 31.4 ms | 28.2 ms | 7.8x | 1.11x | 2,469 MiB | 3,874 MiB | 3,053 MiB |
| j2: medium table | 269.9 ms | 38.1 ms | 31.4 ms | 8.6x | 1.21x | 2,710 MiB | 4,295 MiB | 3,240 MiB |
| j3: medium table, left join | 222.4 ms | 33.6 ms | 13.1 ms | 17.0x | 2.57x | 2,145 MiB | 3,813 MiB | 2,511 MiB |
| j4: medium table, on strings | 585.3 ms | 48.8 ms | 35.2 ms | 16.6x | 1.38x | 3,206 MiB | 4,181 MiB | 3,169 MiB |
| j5: table of the same size | 1,395.6 ms | 319.2 ms | 147.6 ms | 9.5x | 2.16x | 4,968 MiB | 5,053 MiB | 4,398 MiB |
| Sort by a float | 1,081.1 ms | 54.1 ms | 42.6 ms | 25.4x | 1.27x | 1,698 MiB | 1,943 MiB | 2,140 MiB |
| Filter half the rows, compute a column | 18.7 ms | 6.2 ms | 5.1 ms | 3.6x | 1.21x | 1,733 MiB | 1,578 MiB | 1,465 MiB |

## What to know about these numbers

- Polars is ahead in the first run of a new process in two queries: j1 and j2. The lead of platelet is smallest in j1 and q9.
- Queries on files take platelet 12% to 63% of the memory that Polars takes, and 6% to 46% of what pandas takes.
- Data that is in memory already is another matter. Grouping and sorting it takes platelet up to 10% more than Polars, and up to 47% more than pandas. In the
  joins platelet needs less than Polars, and up to 24% more than pandas.
- j5 needs more memory than this machine had free, so its times vary: the slowest of the 25 runs took 196 ms on platelet and 559 ms on Polars.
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
| q1 | 40.7 ms | 23.4 ms | 0.58 | 392 ms | 199 ms | 0.51 | 1,309 MiB | 169 MiB | 0.13 |
| q2 | 6.1 ms | 4.8 ms | 0.79 | 38 ms | 23 ms | 0.61 | 397 MiB | 139 MiB | 0.35 |
| q3 | 26.6 ms | 20.0 ms | 0.75 | 246 ms | 165 ms | 0.67 | 889 MiB | 245 MiB | 0.28 |
| q4 | 12.8 ms | 8.8 ms | 0.69 | 111 ms | 73 ms | 0.66 | 841 MiB | 176 MiB | 0.21 |
| q5 | 26.1 ms | 22.1 ms | 0.84 | 287 ms | 194 ms | 0.68 | 984 MiB | 321 MiB | 0.33 |
| q6 | 17.0 ms | 10.3 ms | 0.61 | 153 ms | 91 ms | 0.59 | 797 MiB | 130 MiB | 0.16 |
| q7 | 28.9 ms | 22.0 ms | 0.76 | 310 ms | 197 ms | 0.64 | 973 MiB | 340 MiB | 0.35 |
| q8 | 33.6 ms | 24.7 ms | 0.73 | 346 ms | 219 ms | 0.63 | 1,065 MiB | 206 MiB | 0.19 |
| q9 | 41.5 ms | 37.4 ms | 0.90 | 422 ms | 359 ms | 0.85 | 1,181 MiB | 732 MiB | 0.62 |
| q10 | 39.4 ms | 30.1 ms | 0.76 | 338 ms | 232 ms | 0.69 | 1,276 MiB | 765 MiB | 0.60 |
| q11 | 6.6 ms | 3.1 ms | 0.46 | 46 ms | 20 ms | 0.45 | 719 MiB | 157 MiB | 0.22 |
| q12 | 13.3 ms | 9.4 ms | 0.70 | 112 ms | 71 ms | 0.64 | 706 MiB | 164 MiB | 0.23 |
| q13 | 29.8 ms | 18.0 ms | 0.60 | 291 ms | 137 ms | 0.47 | 1,260 MiB | 773 MiB | 0.61 |
| q14 | 23.6 ms | 15.5 ms | 0.66 | 216 ms | 135 ms | 0.63 | 917 MiB | 254 MiB | 0.28 |
| q15 | 17.8 ms | 13.8 ms | 0.78 | 200 ms | 146 ms | 0.73 | 999 MiB | 286 MiB | 0.29 |
| q16 | 7.8 ms | 6.2 ms | 0.80 | 45 ms | 32 ms | 0.72 | 408 MiB | 241 MiB | 0.59 |
| q17 | 18.3 ms | 11.6 ms | 0.63 | 151 ms | 95 ms | 0.63 | 837 MiB | 143 MiB | 0.17 |
| q18 | 32.2 ms | 18.1 ms | 0.56 | 362 ms | 143 ms | 0.39 | 1,711 MiB | 641 MiB | 0.37 |
| q19 | 24.9 ms | 18.4 ms | 0.74 | 217 ms | 154 ms | 0.71 | 799 MiB | 165 MiB | 0.21 |
| q20 | 24.5 ms | 13.5 ms | 0.55 | 271 ms | 121 ms | 0.45 | 1,401 MiB | 187 MiB | 0.13 |
| q21 | 35.9 ms | 23.1 ms | 0.64 | 452 ms | 224 ms | 0.50 | 1,330 MiB | 585 MiB | 0.44 |
| q22 | 9.4 ms | 5.4 ms | 0.57 | 48 ms | 36 ms | 0.75 | 413 MiB | 200 MiB | 0.48 |
| all | 517 ms | 360 ms | 0.68 | 5,053 ms | 3,068 ms | 0.61 | 901 MiB | 264 MiB | 0.29 |

- platelet is faster in all 22 queries at both scale factors, and takes less memory in each. At scale factor 10 it takes less than a third.
- q9 is the closest, at both scale factors.
- Same machine and versions as above. Medians of 15 warm runs, five in each of three fresh processes. The time includes the scan, and the files are in the page cache.
- These aren't TPC-H results, and can't be compared with any: the data and the rules differ.

## Writing files

The table `lineitem` of PDS-H at scale factor 1, six million rows, read from Parquet and written by `sink_parquet` or `sink_csv` as it is, or after a filter, a join or a group-by. The
files go to a RAM disk, as the SSD of this machine is slower than either library and slows down when it gets warm. Medians of 15 warm runs, as above.

| | Polars | platelet | ratio | peak memory, ratio | file, Polars | file, platelet |
|---|--:|--:|--:|--:|--:|--:|
| Parquet copy, zstd | 296 ms | 236 ms | 0.80 | 0.73 | 160 MiB | 143 MiB |
| Parquet copy, snappy | 205 ms | 180 ms | 0.88 | 0.73 | 223 MiB | 196 MiB |
| Parquet copy, lz4 | 219 ms | 182 ms | 0.83 | 0.69 | 232 MiB | 194 MiB |
| Parquet copy, uncompressed | 158 ms | 147 ms | 0.93 | 0.73 | 435 MiB | 348 MiB |
| Parquet, six columns of numbers | 101 ms | 69 ms | 0.68 | 0.58 | 74 MiB | 66 MiB |
| Parquet, filter | 75 ms | 61 ms | 0.80 | 0.78 | 27 MiB | 23 MiB |
| Parquet, join | 115 ms | 73 ms | 0.63 | 0.87 | 50 MiB | 40 MiB |
| Parquet, group-by | 43 ms | 25 ms | 0.58 | 0.39 | 10 MiB | 9 MiB |
| CSV copy | 303 ms | 198 ms | 0.65 | 0.41 | 717 MiB | 717 MiB |
| CSV, six columns of numbers | 107 ms | 64 ms | 0.60 | 0.33 | 238 MiB | 238 MiB |
| CSV, filter | 93 ms | 62 ms | 0.67 | 0.36 | 138 MiB | 138 MiB |
| all, geometric mean | | | 0.72 | 0.57 | | |

- The closest is a copy of all columns without compression, where most of the time goes to moving bytes.

## Single operators in memory

The time of a query is mostly that of a few operators, which hides the others. These are 84 of them alone, on 20 million rows that are in memory already, medians of 15 warm runs.
platelet takes 0.77 times as long as Polars in the geometric mean, but **Polars is faster in 40**. In 16 of those it is by 10% at most. It is
furthest ahead in rolling extremes (3.3 times), medians and standard deviations of all rows (up to 2.4 and 2.1 times) and rounding (1.7 times), and in `first` and `last`, which take platelet 0.2 ms: that is the
start of its threads.

| 20 million rows | Polars | platelet | ratio |
|---|--:|--:|--:|
| sum of integers | 1.6 ms | 1.5 ms | 0.97 |
| sum of integers with nulls | 3.0 ms | 1.5 ms | 0.52 |
| sum of floats | 1.5 ms | 1.5 ms | **1.01** |
| mean of integers | 1.5 ms | 1.5 ms | **1.02** |
| mean of integers with nulls | 1.5 ms | 1.5 ms | **1.04** |
| mean of floats | 1.5 ms | 1.6 ms | **1.04** |
| min of integers | 1.5 ms | 1.5 ms | **1.03** |
| min of integers with nulls | 1.5 ms | 1.6 ms | **1.04** |
| min of floats | 1.5 ms | 1.5 ms | **1.01** |
| max of integers | 1.5 ms | 1.5 ms | **1.01** |
| max of integers with nulls | 1.5 ms | 1.6 ms | **1.04** |
| max of floats | 1.5 ms | 1.6 ms | **1.06** |
| std of integers | 1.9 ms | 4.0 ms | **2.12** |
| std of integers with nulls | 2.6 ms | 4.6 ms | **1.74** |
| std of floats | 1.6 ms | 2.1 ms | **1.28** |
| first of integers | 0.1 ms | 0.2 ms | **2.24** |
| first of integers with nulls | 0.1 ms | 0.2 ms | **3.37** |
| first of floats | 0.1 ms | 0.2 ms | **2.47** |
| last of integers | 0.1 ms | 0.2 ms | **2.59** |
| last of integers with nulls | 0.1 ms | 0.2 ms | **3.34** |
| last of floats | 0.1 ms | 0.2 ms | **2.40** |
| median of integers | 2.7 ms | 5.6 ms | **2.04** |
| median of integers with nulls | 3.6 ms | 8.5 ms | **2.40** |
| median of floats | 2.9 ms | 6.0 ms | **2.08** |
| n_unique of integers | 170.8 ms | 35.0 ms | 0.20 |
| n_unique of integers with nulls | 172.3 ms | 37.0 ms | 0.22 |
| n_unique of floats | 172.0 ms | 38.1 ms | 0.22 |
| min of texts | 10.0 ms | 6.9 ms | 0.70 |
| first of texts | 0.1 ms | 0.2 ms | **2.16** |
| n_unique of texts | 19.6 ms | 10.1 ms | 0.51 |
| sum of floats, 5 groups | 12.4 ms | 3.2 ms | 0.26 |
| max of floats, 5 groups | 12.5 ms | 7.4 ms | 0.60 |
| std of floats, 5 groups | 15.8 ms | 7.6 ms | 0.48 |
| median of floats, 5 groups | 131.1 ms | 68.0 ms | 0.52 |
| n_unique of floats, 5 groups | 274.6 ms | 49.2 ms | 0.18 |
| sum of floats, 1,000 groups | 13.6 ms | 4.3 ms | 0.32 |
| max of floats, 1,000 groups | 14.1 ms | 5.7 ms | 0.41 |
| std of floats, 1,000 groups | 14.1 ms | 6.3 ms | 0.45 |
| median of floats, 1,000 groups | 80.0 ms | 69.9 ms | 0.87 |
| n_unique of floats, 1,000 groups | 162.6 ms | 46.7 ms | 0.29 |
| sum of floats, n / 20 groups | 154.6 ms | 48.1 ms | 0.31 |
| max of floats, n / 20 groups | 160.3 ms | 55.2 ms | 0.34 |
| std of floats, n / 20 groups | 216.2 ms | 53.8 ms | 0.25 |
| median of floats, n / 20 groups | 243.8 ms | 200.7 ms | 0.82 |
| n_unique of floats, n / 20 groups | 478.1 ms | 154.1 ms | 0.32 |
| i + 1 | 3.7 ms | 3.9 ms | **1.05** |
| i * 2 | 3.6 ms | 3.6 ms | 1.00 |
| i // 7 | 3.6 ms | 3.9 ms | **1.07** |
| i % 7 | 10.2 ms | 3.9 ms | 0.39 |
| i / 3 | 4.2 ms | 6.3 ms | **1.50** |
| f * f | 3.7 ms | 3.8 ms | 1.00 |
| f > 0.5 | 1.7 ms | 1.6 ms | 0.95 |
| i == 3 | 1.8 ms | 1.6 ms | 0.91 |
| is_null | 0.3 ms | 0.3 ms | **1.36** |
| fill_null | 4.9 ms | 4.3 ms | 0.87 |
| abs | 3.7 ms | 4.0 ms | **1.09** |
| cast to Float64 | 3.6 ms | 4.1 ms | **1.13** |
| round(2) | 3.7 ms | 6.3 ms | **1.71** |
| when | 6.6 ms | 6.0 ms | 0.92 |
| is_in 3 values | 1.8 ms | 2.1 ms | **1.20** |
| is_between | 2.1 ms | 2.2 ms | **1.05** |
| shift | 1.1 ms | 0.1 ms | 0.05 |
| diff | 4.3 ms | 3.8 ms | 0.90 |
| cum_sum | 11.2 ms | 11.1 ms | 0.99 |
| rolling_mean(50) | 22.0 ms | 19.5 ms | 0.88 |
| rolling_max(50) | 6.2 ms | 20.9 ms | **3.34** |
| rank | 281.1 ms | 73.9 ms | 0.26 |
| sum over 1,000 groups | 25.3 ms | 16.1 ms | 0.64 |
| to_uppercase | 38.4 ms | 9.4 ms | 0.25 |
| len_chars | 4.3 ms | 6.0 ms | **1.39** |
| s + 'x' | 35.0 ms | 11.3 ms | 0.32 |
| starts_with | 11.4 ms | 8.0 ms | 0.70 |
| contains | 31.0 ms | 35.0 ms | **1.13** |
| slice | 14.9 ms | 13.2 ms | 0.88 |
| filter to half | 7.5 ms | 6.1 ms | 0.81 |
| filter to 1% | 2.3 ms | 2.0 ms | 0.87 |
| sort integers | 50.0 ms | 60.3 ms | **1.21** |
| sort floats | 60.3 ms | 69.5 ms | **1.15** |
| sort by 2 keys, 3 columns | 650.9 ms | 79.2 ms | 0.12 |
| sort, first 10 | 7.7 ms | 2.3 ms | 0.29 |
| sort, first 1,000 | 9.7 ms | 4.1 ms | 0.42 |
| newest 10 of a log | 60.9 ms | 2.7 ms | 0.04 |
| sort by 2 keys, first 10 | 17.9 ms | 27.0 ms | **1.51** |
| unique | 110.4 ms | 98.6 ms | 0.89 |
| all, geometric mean | | | 0.77 |

## Size and import

| | pandas | Polars | platelet |
|---|--:|--:|--:|
| Download | 17.1 MB | 46.6 MB | 2.0 MB |
| Installed | 65.1 MB | 155.1 MB | 4.4 MB |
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

```
python bench/sinks.py polars now --rounds 3 --dir DIR
```

This one writes files into `DIR`, and uses the tables that the one before has made.

```
python bench/operators.py
python bench/ceiling.py --sf 10
```

The first times single operators, and its numbers above are from [bench/operators.json](../bench/operators.json). The second says how far platelet is from what the machine can do at all: from the
bandwidth of its memory, and from the time that libzstd needs just to unpack a query's columns.
