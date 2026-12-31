# Benchmarks

On an Apple M4, Platelet is faster than Polars in all 25 queries, and faster than pandas in all 18 that have a pandas version. [On Linux](#on-linux) it is faster in most, but not in all.

The 25 queries are scans, filters, group-bys, single joins and sorts on generated data, one or two tables at a time, on one Apple M4. Queries that
join many tables have [a section of their own](#22-analytics-queries-on-60-million-sales-rows), where it is faster in all 22, and so does [writing files](#writing-files). Taken one
at a time, some [operators in memory](#single-operators-in-memory) are still faster in Polars.

Against pandas 3.1.2 and Polars 2.2.0 with its streaming engine, on an Apple M4 with 10 cores and 16 GB, macOS 27, Python 3.13, 10 threads each. A time is the
median of 25 warm runs, five in each of five fresh processes that took turns, one process at a time. Memory is the most that the process ever held, its input
included. The pandas queries are the fastest spelling we found for each, and seven queries have none.

| 10 million rows | pandas | Polars | Platelet | vs. pandas | vs. Polars | pandas, peak | Polars, peak | Platelet, peak |
|---|--:|--:|--:|--:|--:|--:|--:|--:|
| Parquet: filter, group by 1,000 integers | 47.0 ms | 13.6 ms | 6.6 ms | 7.2x | 2.08x | 686 MiB | 469 MiB | 136 MiB |
| … by 100 strings | 38.0 ms | 15.2 ms | 6.0 ms | 6.3x | 2.53x | 556 MiB | 446 MiB | 132 MiB |
| … by nearly unique integers | 251.9 ms | 54.6 ms | 33.9 ms | 7.4x | 1.61x | 1,905 MiB | 665 MiB | 412 MiB |
| … on a file that Polars wrote |  | 17.4 ms | 14.0 ms |  | 1.24x |  | 438 MiB | 128 MiB |
| … with 10% nulls |  | 15.5 ms | 9.7 ms |  | 1.59x |  | 450 MiB | 145 MiB |
| Parquet: filter on a sorted column | 8.0 ms | 6.4 ms | 1.3 ms | 6.4x | 5.09x | 243 MiB | 181 MiB | 113 MiB |
| Parquet: 50M rows, all columns, group by | 541.9 ms | 162.2 ms | 92.0 ms | 5.9x | 1.76x | 3,125 MiB | 1,628 MiB | 197 MiB |
| CSV: group by 1,000 integers | 167.1 ms | 97.8 ms | 55.9 ms | 3.0x | 1.75x | 1,910 MiB | 812 MiB | 153 MiB |
| Group by, q1: sum by 100 strings | 67.8 ms | 8.9 ms | 3.1 ms | 22.0x | 2.88x | 2,029 MiB | 2,397 MiB | 2,359 MiB |
| q2: sum by two strings | 165.7 ms | 25.7 ms | 7.6 ms | 21.7x | 3.36x | 2,294 MiB | 2,537 MiB | 2,389 MiB |
| q3: sum, mean by 100,000 strings | 203.0 ms | 71.2 ms | 39.1 ms | 5.2x | 1.82x | 2,040 MiB | 2,735 MiB | 2,520 MiB |
| q4: three means by 100 integers |  | 8.8 ms | 4.9 ms |  | 1.80x |  | 2,386 MiB | 2,353 MiB |
| q5: three sums by 100,000 integers | 117.2 ms | 46.8 ms | 21.5 ms | 5.5x | 2.18x | 2,224 MiB | 2,628 MiB | 2,479 MiB |
| q6: median, sd by two integers |  | 77.8 ms | 46.5 ms |  | 1.67x |  | 2,948 MiB | 2,866 MiB |
| q7: max - min by 100,000 strings | 176.2 ms | 70.9 ms | 39.0 ms | 4.5x | 1.82x | 2,033 MiB | 2,725 MiB | 2,566 MiB |
| q8: two largest per group |  | 97.6 ms | 44.4 ms |  | 2.20x |  | 2,780 MiB | 2,802 MiB |
| q9: r squared by a string and an integer |  | 28.9 ms | 16.3 ms |  | 1.77x |  | 2,560 MiB | 2,406 MiB |
| q10: sum, count by all six keys |  | 364.0 ms | 92.4 ms |  | 3.94x |  | 3,947 MiB | 3,533 MiB |
| Join, j1: small table | 218.1 ms | 36.9 ms | 28.0 ms | 7.8x | 1.32x | 2,453 MiB | 3,618 MiB | 3,043 MiB |
| j2: medium table | 269.0 ms | 42.5 ms | 30.6 ms | 8.8x | 1.39x | 2,680 MiB | 4,145 MiB | 3,234 MiB |
| j3: medium table, left join | 223.8 ms | 34.7 ms | 13.0 ms | 17.3x | 2.67x | 2,129 MiB | 3,788 MiB | 2,508 MiB |
| j4: medium table, on strings | 582.5 ms | 57.0 ms | 34.7 ms | 16.8x | 1.64x | 3,171 MiB | 3,800 MiB | 3,182 MiB |
| j5: table of the same size | 1,366.4 ms | 325.8 ms | 155.1 ms | 8.8x | 2.10x | 4,526 MiB | 4,689 MiB | 4,586 MiB |
| Sort by a float | 1,046.4 ms | 52.7 ms | 28.7 ms | 36.5x | 1.84x | 1,726 MiB | 1,938 MiB | 1,855 MiB |
| Filter half the rows, compute a column | 18.7 ms | 5.9 ms | 5.0 ms | 3.7x | 1.18x | 1,707 MiB | 1,596 MiB | 1,468 MiB |

## What to know about these numbers

- Platelet takes half as long as Polars in the geometric mean. Its lead is smallest when it filters a table in memory (1.18 times) and reads a file that Polars wrote (1.24).
- Polars is ahead in the first run of a new process in two queries, j1 and j2, by 1% and 3%.
- Queries on files take Platelet 12% to 63% of the memory that Polars takes, and 6% to 47% of what pandas takes.
- Data that is in memory already is another matter. There Platelet takes 66% to 101% of the memory of Polars, and up to 26% more than pandas.
- q10 and j5 need more memory than this machine had free, so their times vary. Of 25 runs of q10 Polars took 255 ms in the fastest and 598 in the slowest, and Platelet 88 and 195: by the
  fastest, Platelet leads by 2.9 times and not by 3.9. The slowest run of j5 took 515 ms on Platelet and 428 ms on Polars.
- pandas runs most of these queries on one thread. It reads the CSV file with `engine="pyarrow"`, which is its fastest; its C engine takes about five times
  as long and less than half the memory.
- The joins and q10 need several gigabytes. When another process held gigabytes too, and this machine began to swap, joins that write most of their
  rows took Platelet about twice as long as Polars.
- Polars computes the median in q6 outside its streaming engine.
- It is one machine and one kind of data. The queries q1 to q10 and the joins are modelled on [db-benchmark](https://github.com/duckdblabs/db-benchmark).

## On Linux

The same benchmarks on rented machines with four processors. The numbers are Platelet's time as a share of Polars', in the geometric mean, and the queries in which Polars is faster.

| | Apple M4, 10 cores | arm64 Linux, 4 processors | x86-64 Linux, 4 processors |
|---|--:|--:|--:|
| The 25 queries above | 0.50, none | 0.58, 2 of 25 | 0.61, 3 of 25 |
| 22 analytics queries, 6 million rows | 0.67, none | 0.68, none | 0.89, 10 of 22 |
| … 60 million rows | 0.60, none | 0.60, none | 0.78, 1 of 22 |
| 84 single operators | 0.74, 37 of 84 | 0.77, 38 of 84 | 0.69, 30 of 84 |

On x86-64 the lead is smaller, and in the shorter queries there Polars is faster by up to 15%. [Every number, the machines and the method](benchmarks-linux.md)

## 22 analytics queries on 60 million sales rows

Business questions about a wholesaler's orders, customers, parts and suppliers, such as revenue by region and year. Most join several of the eight tables. They are measured at two sizes:

| | Largest table | All tables | Parquet files | In benchmark terms |
|---|--:|--:|--:|---|
| Small | 6 million rows | 8.7 million rows | 0.25 GB | scale factor 1 |
| Large | 60 million rows | 86.6 million rows | 2.6 GB | scale factor 10 |

These are the queries of [PDS-H](https://github.com/pola-rs/polars-benchmark), the benchmark that Polars publishes, which derives from TPC-H. They run on Platelet as Polars'
repository has them, with `platelet` imported for `polars`. Every result is compared with that of Polars, and at the small size with the published answers.

A ratio is Platelet divided by Polars, so **more than 1 means that Platelet is slower or takes more memory**. Memory is for the large size. The last line has the sums of the times, and the geometric means of the peaks and of the ratios.

| | Polars, 6M rows | Platelet | ratio | Polars, 60M rows | Platelet | ratio | Polars, peak | Platelet, peak | ratio |
|---|--:|--:|--:|--:|--:|--:|--:|--:|--:|
| q1 | 46.4 ms | 26.6 ms | 0.57 | 398 ms | 212 ms | 0.53 | 1,364 MiB | 173 MiB | 0.13 |
| q2 | 6.4 ms | 5.0 ms | 0.79 | 38 ms | 23 ms | 0.61 | 421 MiB | 141 MiB | 0.34 |
| q3 | 28.6 ms | 21.9 ms | 0.77 | 253 ms | 174 ms | 0.69 | 858 MiB | 247 MiB | 0.29 |
| q4 | 14.4 ms | 9.9 ms | 0.69 | 118 ms | 78 ms | 0.66 | 825 MiB | 182 MiB | 0.22 |
| q5 | 31.9 ms | 26.5 ms | 0.83 | 293 ms | 202 ms | 0.69 | 954 MiB | 302 MiB | 0.32 |
| q6 | 20.7 ms | 12.3 ms | 0.59 | 155 ms | 93 ms | 0.60 | 810 MiB | 132 MiB | 0.16 |
| q7 | 32.0 ms | 23.9 ms | 0.75 | 312 ms | 201 ms | 0.64 | 973 MiB | 339 MiB | 0.35 |
| q8 | 39.1 ms | 26.4 ms | 0.68 | 388 ms | 263 ms | 0.68 | 1,059 MiB | 205 MiB | 0.19 |
| q9 | 46.7 ms | 35.1 ms | 0.75 | 488 ms | 339 ms | 0.69 | 1,200 MiB | 626 MiB | 0.52 |
| q10 | 44.2 ms | 33.7 ms | 0.76 | 353 ms | 246 ms | 0.70 | 1,290 MiB | 756 MiB | 0.59 |
| q11 | 7.0 ms | 3.1 ms | 0.45 | 49 ms | 21 ms | 0.43 | 730 MiB | 155 MiB | 0.21 |
| q12 | 14.2 ms | 10.2 ms | 0.72 | 114 ms | 76 ms | 0.67 | 706 MiB | 166 MiB | 0.24 |
| q13 | 30.1 ms | 18.6 ms | 0.62 | 304 ms | 140 ms | 0.46 | 1,285 MiB | 783 MiB | 0.61 |
| q14 | 24.7 ms | 16.3 ms | 0.66 | 223 ms | 142 ms | 0.64 | 910 MiB | 220 MiB | 0.24 |
| q15 | 18.3 ms | 13.8 ms | 0.75 | 209 ms | 155 ms | 0.74 | 944 MiB | 287 MiB | 0.30 |
| q16 | 7.8 ms | 6.0 ms | 0.78 | 46 ms | 30 ms | 0.65 | 418 MiB | 222 MiB | 0.53 |
| q17 | 18.4 ms | 11.9 ms | 0.65 | 158 ms | 100 ms | 0.63 | 846 MiB | 143 MiB | 0.17 |
| q18 | 33.5 ms | 18.6 ms | 0.56 | 367 ms | 148 ms | 0.40 | 1,628 MiB | 635 MiB | 0.39 |
| q19 | 26.0 ms | 18.1 ms | 0.70 | 223 ms | 148 ms | 0.66 | 834 MiB | 188 MiB | 0.23 |
| q20 | 25.4 ms | 13.7 ms | 0.54 | 289 ms | 132 ms | 0.46 | 1,405 MiB | 190 MiB | 0.14 |
| q21 | 38.3 ms | 24.3 ms | 0.64 | 480 ms | 240 ms | 0.50 | 1,299 MiB | 501 MiB | 0.39 |
| q22 | 9.6 ms | 5.5 ms | 0.58 | 55 ms | 41 ms | 0.73 | 411 MiB | 201 MiB | 0.49 |
| all | 563 ms | 382 ms | 0.67 | 5,312 ms | 3,203 ms | 0.60 | 902 MiB | 260 MiB | 0.29 |

- Platelet is faster in all 22 queries at both sizes, and takes less memory in each: less than a third at the large size, in the geometric mean.
- The closest are q15 and q22 at the large size, and q5 and q2 at the small one.
- Measured with version 0.5.0, on the same machine as above. Medians of 15 warm runs, five in each of three fresh processes. The time includes the scan, and the files are in the page cache.
- These aren't TPC-H results, and can't be compared with any: the data and the rules differ.

### With DuckDB and pandas

The same queries at the large size, as the same repository has them for DuckDB 2.0.1 and pandas 3.1.2. DuckDB and pandas were stopped where they needed more than 8 GB, which Polars and Platelet stayed far below.
**pandas ran out of memory in 9 of the 22.** Platelet is the fastest in all 22, and needs the least memory in all but q10, where DuckDB takes 625 MiB and Platelet 763.

| 60 million sales rows | pandas | DuckDB | Polars | Platelet |
|---|--:|--:|--:|--:|
| Time of all 22 | failed 9 | 6.5 s | 5.3 s | 3.2 s |
| Typical peak | failed 9 | 464 MiB | 902 MiB | 260 MiB |
| Join, peak memory | 4,831 MiB | 167 MiB | 844 MiB | 78 MiB |

| | pandas | DuckDB | Polars | Platelet |
|---|--:|--:|--:|--:|
| q1 | out of memory | 393 ms | 398 ms | 212 ms |
| q2 | 887 ms | 74 ms | 38 ms | 23 ms |
| q3 | 3,330 ms | 343 ms | 253 ms | 174 ms |
| q4 | 1,564 ms | 143 ms | 118 ms | 78 ms |
| q5 | out of memory | 318 ms | 293 ms | 202 ms |
| q6 | 372 ms | 172 ms | 155 ms | 93 ms |
| q7 | 5,506 ms | 345 ms | 312 ms | 201 ms |
| q8 | out of memory | 399 ms | 388 ms | 263 ms |
| q9 | out of memory | 696 ms | 488 ms | 339 ms |
| q10 | out of memory | 367 ms | 353 ms | 246 ms |
| q11 | 300 ms | 58 ms | 49 ms | 21 ms |
| q12 | out of memory | 167 ms | 114 ms | 76 ms |
| q13 | 3,196 ms | 452 ms | 304 ms | 140 ms |
| q14 | out of memory | 282 ms | 223 ms | 142 ms |
| q15 | 376 ms | 290 ms | 209 ms | 155 ms |
| q16 | 527 ms | 82 ms | 46 ms | 30 ms |
| q17 | 1,286 ms | 323 ms | 158 ms | 100 ms |
| q18 | 2,168 ms | 421 ms | 367 ms | 148 ms |
| q19 | out of memory | 310 ms | 223 ms | 148 ms |
| q20 | 2,438 ms | 259 ms | 289 ms | 132 ms |
| q21 | out of memory | 562 ms | 480 ms | 240 ms |
| q22 | 217 ms | 74 ms | 55 ms | 41 ms |

- The typical peak is the geometric mean of the 22. The join is the one of [New in 0.5.0](#new-in-050): 60 million sales rows with 100,000 suppliers.
- With more memory pandas would finish more of them. It holds whole columns, though it is given only those that a query names, which the benchmark itself doesn't do.
- At the small size all four finish all queries: pandas in 6.7 s, DuckDB in 0.71, Polars in 0.56 and Platelet in 0.38, with typical peaks of 1,083, 263, 331 and 153 MiB.
- DuckDB has its default settings and returns an Arrow table. Its times are medians of 15 warm runs like the others, and those of pandas of two warm runs in one process.
- In five queries pandas gets a `date` in place of a `Timestamp`, which pandas 3 refuses to compare with the dates of these files. At the small size all results were compared with the published answers.

## New in 0.5.0

Three tasks that 0.5.0 does better than 0.4.0, or that 0.4.0 couldn't do. The results of all three were compared.

| | Polars | 0.4.0 | 0.5.0 | Polars, peak | 0.4.0, peak | 0.5.0, peak |
|---|--:|--:|--:|--:|--:|--:|
| Join 60 million sales rows with 100,000 suppliers, then group by country | 196 ms | 117 ms | 99 ms | 844 MiB | 1,780 MiB | 78 MiB |
| `to_numpy()`, 10 million rows of 4 floats | 8 ms | 1,254 ms | 39 ms | 901 MiB | 2,483 MiB | 952 MiB |
| Split a CSV file of 5 million orders, 1% with `N/A` for a price, into good and rejected rows | 91 ms | stops | 56 ms | 751 MiB | | 352 MiB |

- **`to_numpy()` packed each column and stacked them (39 ms).** Polars was more than four times faster. 0.5.1 writes Fortran-order columns: [New in 0.5.1](#new-in-051).
- Polars has no contracts. There the third task is a query written by hand: it reads all values as text, casts them, and writes two files. Unlike a contract, it gives no reasons.
- Medians of five warm runs in one process for each, with `bench/tasks.py`.
- Everything else takes as long as in 0.4.0: the ratio is 1.00 in the geometric mean of the 25 queries at the top, and 1.00 in that of the 22 at the small size.
  The other tables on this page were measured with 0.2.0.

When memory runs out, a query goes on from disk, and then the disk sets the pace. No time is given for that, as it varied by a factor of two between runs on this machine.

## New in 0.6.0

Packed multi-key Front keeps fewer ties when only the first rows of a sort are asked for. On 20 million rows in memory, `sort(few, i).head(10)` takes 7.3 ms, against 17.4 ms in Polars and 25.6 ms in 0.5.1. Single-key `sort(i).head(10)` is unchanged. Core queries and PDS-H at SF 1 stay within 1% of 0.5.1.

## New in 0.5.1

`to_numpy()` writes Fortran-order columns directly: one copy per numeric column. 7 ms for 10 million rows of four floats, against 8 ms in Polars and 39 ms in 0.5.0. Peak memory is unchanged.

| | Polars | 0.5.0 | 0.5.1 | Polars, peak | 0.5.0, peak | 0.5.1, peak |
|---|--:|--:|--:|--:|--:|--:|
| `to_numpy()`, 10 million rows of 4 floats | 8 ms | 39 ms | 7 ms | 901 MiB | 952 MiB | 952 MiB |

## New in 0.7.0

Three million events with eight columns: 464 MB as NDJSON. The JSON array has the first million of them (154 MB), and the NDJSON file with nested columns has the same million (250 MB). The sets of 200 files hold all
three million, a third of the files without one column and a third with integers where the others have floats. Medians of 25 warm runs, five in each of five fresh processes, on the machine above, against Polars 2.2.0 with its streaming engine
and DuckDB 2.0.1.

| | Polars | DuckDB | Platelet | vs. Polars | vs. DuckDB | Polars, peak | DuckDB, peak | Platelet, peak |
|---|--:|--:|--:|--:|--:|--:|--:|--:|
| NDJSON: filter, group by a string | 162.2 ms | 89.5 ms | 46.6 ms | 3.48x | 1.92x | 654 MiB | 306 MiB | 69 MiB |
| … all columns, collected | 185.7 ms | 121.9 ms | 65.2 ms | 2.85x | 1.87x | 1,281 MiB | 687 MiB | 492 MiB |
| … filter for few rows | 176.9 ms | 89.6 ms | 38.3 ms | 4.62x | 2.34x | 670 MiB | 298 MiB | 68 MiB |
| … group by, beside nested columns that it doesn't read | 91.1 ms | 48.6 ms | 22.9 ms | 3.98x | 2.12x | 454 MiB | 305 MiB | 68 MiB |
| JSON array: filter, group by a string | 445.3 ms | 227.6 ms | 18.9 ms | 23.55x | 12.04x | 1,816 MiB | 116 MiB | 71 MiB |
| … all columns, collected | 439.0 ms | 280.6 ms | 25.4 ms | 17.26x | 11.03x | 1,780 MiB | 242 MiB | 222 MiB |
| 200 NDJSON files that differ, group by | 160.7 ms | 93.0 ms | 59.7 ms | 2.69x | 1.56x | 979 MiB | 163 MiB | 82 MiB |
| 200 Parquet files that differ, group by | 30.5 ms | 20.7 ms | 10.6 ms | 2.88x | 1.96x | 322 MiB | 128 MiB | 49 MiB |
| 200 CSV files that differ, group by | 72.3 ms | 1,995.6 ms | 30.6 ms | 2.36x | 65.27x | 886 MiB | 633 MiB | 64 MiB |
| 200 Parquet files that are alike, group by | 14.7 ms | 17.0 ms | 11.6 ms | 1.26x | 1.46x | 142 MiB | 129 MiB | 50 MiB |

- The arrays are where the lead is largest, because the others read an array on one thread. Polars' `read_json` isn't lazy either, and reads all columns.
- Polars reads files that differ through `concat(.., how="diagonal_relaxed")` of a scan for each file, as a single scan has no setting for a column whose type differs. DuckDB has `union_by_name`.
- DuckDB is told the columns and types of the JSON files, so that it has nothing to infer. With CSV files that isn't possible when they differ, and it looks at each of the 200 files on its own first.
- Nested values are text in Platelet, and structs and lists in the other two. The query beside nested columns doesn't read them, so nobody makes any.
- It is generated data with one order of keys. Objects whose keys come in ever new orders take longer.
- Queries on Parquet and CSV files whose columns are alike take as long as in 0.6.0: 0.99 times in the geometric mean of the file queries at the top, and 1.00 in that of the 22 at the small size.

## Writing files

Six million sales rows with 16 columns, the largest table of the small size above, read from Parquet and written by `sink_parquet` or `sink_csv` as it is, or after a filter, a join or a group-by. The
files go to a RAM disk, as the SSD of this machine is slower than either library and slows down when it gets warm. Medians of 15 warm runs, as above.

| | Polars | Platelet | ratio | peak memory, ratio | file, Polars | file, Platelet |
|---|--:|--:|--:|--:|--:|--:|
| Parquet copy, zstd | 293 ms | 234 ms | 0.80 | 0.74 | 160 MiB | 143 MiB |
| Parquet copy, snappy | 203 ms | 180 ms | 0.89 | 0.70 | 223 MiB | 196 MiB |
| Parquet copy, lz4 | 220 ms | 183 ms | 0.83 | 0.75 | 232 MiB | 194 MiB |
| Parquet copy, uncompressed | 155 ms | 145 ms | 0.93 | 0.71 | 435 MiB | 348 MiB |
| Parquet, six columns of numbers | 101 ms | 69 ms | 0.68 | 0.57 | 74 MiB | 66 MiB |
| Parquet, filter | 77 ms | 61 ms | 0.80 | 0.81 | 27 MiB | 23 MiB |
| Parquet, join | 115 ms | 74 ms | 0.64 | 0.87 | 50 MiB | 40 MiB |
| Parquet, group-by | 42 ms | 25 ms | 0.59 | 0.40 | 10 MiB | 9 MiB |
| CSV copy | 302 ms | 198 ms | 0.65 | 0.37 | 717 MiB | 717 MiB |
| CSV, six columns of numbers | 105 ms | 63 ms | 0.60 | 0.32 | 238 MiB | 238 MiB |
| CSV, filter | 93 ms | 61 ms | 0.65 | 0.37 | 138 MiB | 138 MiB |
| all, geometric mean | | | 0.73 | 0.57 | | |

- The closest is a copy of all columns without compression, where most of the time goes to moving bytes.

## Single operators in memory

The time of a query is mostly that of a few operators, which hides the others. These are 84 of them alone, on 20 million rows that are in memory already, medians of 15 warm runs.
Platelet takes 0.74 times as long as Polars in the geometric mean, but **Polars is faster in 37**. In 17 of those it is by 10% at most. It is
furthest ahead in rolling extremes (3.3 times), medians and standard deviations of all rows (up to 2.6 and 2.1 times) and rounding (1.6 times), and in `first` and `last`, which take Platelet 0.2 ms: that is the
start of its threads.

| 20 million rows | Polars | Platelet | ratio |
|---|--:|--:|--:|
| sum of integers | 1.6 ms | 1.5 ms | 1.00 |
| sum of integers with nulls | 3.0 ms | 1.5 ms | 0.52 |
| sum of floats | 1.5 ms | 1.6 ms | **1.02** |
| mean of integers | 1.5 ms | 1.5 ms | **1.02** |
| mean of integers with nulls | 1.5 ms | 1.6 ms | **1.03** |
| mean of floats | 1.5 ms | 1.6 ms | **1.03** |
| min of integers | 1.5 ms | 1.6 ms | **1.03** |
| min of integers with nulls | 1.5 ms | 1.6 ms | **1.04** |
| min of floats | 1.5 ms | 1.5 ms | **1.03** |
| max of integers | 1.5 ms | 1.5 ms | **1.03** |
| max of integers with nulls | 1.5 ms | 1.6 ms | **1.05** |
| max of floats | 1.5 ms | 1.6 ms | **1.05** |
| std of integers | 1.8 ms | 3.8 ms | **2.09** |
| std of integers with nulls | 2.6 ms | 4.5 ms | **1.71** |
| std of floats | 1.6 ms | 2.1 ms | **1.27** |
| first of integers | 0.1 ms | 0.2 ms | **2.24** |
| first of integers with nulls | 0.1 ms | 0.2 ms | **3.19** |
| first of floats | 0.1 ms | 0.2 ms | **2.32** |
| last of integers | 0.1 ms | 0.2 ms | **2.53** |
| last of integers with nulls | 0.1 ms | 0.2 ms | **3.29** |
| last of floats | 0.1 ms | 0.2 ms | **2.57** |
| median of integers | 2.6 ms | 5.4 ms | **2.07** |
| median of integers with nulls | 3.3 ms | 8.5 ms | **2.59** |
| median of floats | 2.7 ms | 6.0 ms | **2.22** |
| n_unique of integers | 170.3 ms | 36.6 ms | 0.21 |
| n_unique of integers with nulls | 171.2 ms | 39.0 ms | 0.23 |
| n_unique of floats | 170.1 ms | 39.8 ms | 0.23 |
| min of texts | 10.0 ms | 7.1 ms | 0.71 |
| first of texts | 0.1 ms | 0.2 ms | **2.23** |
| n_unique of texts | 19.4 ms | 8.3 ms | 0.43 |
| sum of floats, 5 groups | 11.9 ms | 3.3 ms | 0.27 |
| max of floats, 5 groups | 11.9 ms | 7.5 ms | 0.63 |
| std of floats, 5 groups | 15.4 ms | 7.5 ms | 0.49 |
| median of floats, 5 groups | 133.3 ms | 60.2 ms | 0.45 |
| n_unique of floats, 5 groups | 254.0 ms | 50.7 ms | 0.20 |
| sum of floats, 1,000 groups | 13.2 ms | 4.4 ms | 0.33 |
| max of floats, 1,000 groups | 13.7 ms | 6.1 ms | 0.44 |
| std of floats, 1,000 groups | 13.6 ms | 6.5 ms | 0.48 |
| median of floats, 1,000 groups | 79.1 ms | 60.6 ms | 0.77 |
| n_unique of floats, 1,000 groups | 157.9 ms | 47.9 ms | 0.30 |
| sum of floats, n / 20 groups | 154.6 ms | 48.2 ms | 0.31 |
| max of floats, n / 20 groups | 156.5 ms | 54.5 ms | 0.35 |
| std of floats, n / 20 groups | 212.6 ms | 53.5 ms | 0.25 |
| median of floats, n / 20 groups | 241.4 ms | 189.5 ms | 0.79 |
| n_unique of floats, n / 20 groups | 486.6 ms | 156.0 ms | 0.32 |
| i + 1 | 3.8 ms | 3.9 ms | **1.02** |
| i * 2 | 3.8 ms | 3.5 ms | 0.93 |
| i // 7 | 3.6 ms | 3.7 ms | **1.02** |
| i % 7 | 10.2 ms | 3.9 ms | 0.38 |
| i / 3 | 4.2 ms | 5.9 ms | **1.40** |
| f * f | 3.7 ms | 3.8 ms | **1.02** |
| f > 0.5 | 2.1 ms | 1.6 ms | 0.78 |
| i == 3 | 1.7 ms | 1.6 ms | 0.97 |
| is_null | 0.3 ms | 0.4 ms | **1.26** |
| fill_null | 5.0 ms | 4.3 ms | 0.86 |
| abs | 3.7 ms | 3.9 ms | **1.05** |
| cast to Float64 | 3.6 ms | 3.9 ms | **1.09** |
| round(2) | 3.8 ms | 6.2 ms | **1.63** |
| when | 6.4 ms | 6.0 ms | 0.95 |
| is_in 3 values | 1.7 ms | 2.1 ms | **1.24** |
| is_between | 2.2 ms | 2.2 ms | **1.03** |
| shift | 1.1 ms | 0.1 ms | 0.05 |
| diff | 4.3 ms | 3.8 ms | 0.90 |
| cum_sum | 10.9 ms | 11.1 ms | **1.01** |
| rolling_mean(50) | 22.4 ms | 19.5 ms | 0.87 |
| rolling_max(50) | 6.2 ms | 20.9 ms | **3.35** |
| rank | 287.6 ms | 66.0 ms | 0.23 |
| sum over 1,000 groups | 25.1 ms | 16.3 ms | 0.65 |
| to_uppercase | 37.9 ms | 9.2 ms | 0.24 |
| len_chars | 4.2 ms | 6.2 ms | **1.48** |
| s + 'x' | 34.8 ms | 11.8 ms | 0.34 |
| starts_with | 11.3 ms | 7.9 ms | 0.69 |
| contains | 30.0 ms | 36.8 ms | **1.23** |
| slice | 15.1 ms | 13.0 ms | 0.86 |
| filter to half | 7.4 ms | 6.1 ms | 0.82 |
| filter to 1% | 2.5 ms | 2.0 ms | 0.82 |
| sort integers | 49.9 ms | 41.9 ms | 0.84 |
| sort floats | 59.7 ms | 41.3 ms | 0.69 |
| sort by 2 keys, 3 columns | 646.7 ms | 66.6 ms | 0.10 |
| sort, first 10 | 8.1 ms | 2.2 ms | 0.28 |
| sort, first 1,000 | 9.4 ms | 4.1 ms | 0.44 |
| newest 10 of a log | 60.2 ms | 2.7 ms | 0.05 |
| sort by 2 keys, first 10 | 17.4 ms | 7.3 ms | 0.42 |
| unique | 112.9 ms | 96.2 ms | 0.85 |
| all, geometric mean | | | 0.74 |

## Size and import

| | pandas | DuckDB | Polars | Platelet |
|---|--:|--:|--:|--:|
| Download | 17.1 MB | 18.0 MB | 46.6 MB | 2.1 MB |
| Installed | 65.1 MB | 52.1 MB | 155.1 MB | 4.5 MB |
| `import`, on top of starting Python | 216 ms | 51 ms | 78 ms | 3 ms |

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

This one runs the 22 analytics queries at the large size. It downloads them and generates the data the first time, which needs `tpchgen-cli`. Its numbers above are from
[bench/pdsh-sf1.json](../bench/pdsh-sf1.json) and [bench/pdsh-sf10.json](../bench/pdsh-sf10.json).

```
python bench/others.py --sf 10 --libraries duckdb --runs 6
python bench/others.py --sf 10 --libraries pandas --rounds 1 --runs 3
```

These run the same queries on DuckDB and pandas, and stop a process at 8 GB. The numbers above are from [bench/others-sf1.json](../bench/others-sf1.json) and
[bench/others-sf10.json](../bench/others-sf10.json).

```
python bench/readers.py --rounds 5 --runs 5
```

This one reads [New in 0.7.0](#new-in-070). It writes 1.5 GB of files the first time. The numbers above are from [bench/readers.json](../bench/readers.json).

```
python bench/tasks.py
```

This one does the three tasks of [New in 0.5.0](#new-in-050), with the tables that the one before has made.

```
python bench/sinks.py polars now --rounds 3 --dir DIR
```

This one writes files into `DIR`, and uses the tables that the one before has made.

```
python bench/operators.py
python bench/ceiling.py --sf 10
```

The first times single operators, and its numbers above are from [bench/operators.json](../bench/operators.json). The second says how far Platelet is from what the machine can do at all: from the
bandwidth of its memory, and from the time that libzstd needs just to unpack a query's columns.
