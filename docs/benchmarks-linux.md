# Benchmarks on Linux

The [benchmarks from the Mac](benchmarks.md), run again on two kinds of rented Linux machines with four processors: the same scripts, data and versions. Anyone can [repeat them](#run-it-yourself).

| Platelet's time, as a share of Polars' | Apple M4, 10 cores | arm64, 4 | x86-64, 4 |
|---|--:|--:|--:|
| 25 queries on one or two tables | 0.50 | 0.58 | 0.61 |
| 22 analytics queries, 6 million rows | 0.67 | 0.68 | 0.89 |
| 22 analytics queries, 60 million rows | 0.60 | 0.60 | 0.78 |
| 84 single operators in memory | 0.72 | 0.77 | 0.69 |

**On the Mac Platelet is faster than Polars in every query of the first three rows. On Linux it isn't.** Polars is faster in these:

- **x86-64:** 3 of the 25 (filtering half the rows, and the joins j1 and j4), 10 of the 22 with 6 million rows (by up to 15%), and one of the 22 with 60 million (q15, by 2%).
- **arm64:** 2 of the 25 (filtering half the rows, and grouping by nearly unique integers) and none of the 22 at either size.
- **Single operators:** 30 of 84 on x86-64, and 38 on arm64.

Platelet is faster than DuckDB in all 22 on both, and than pandas in every query that pandas can run. It takes less memory than Polars in all of the 22 but one: q13 with 60 million rows on x86-64, 1.12 times as much.

## Machines and method

These are the standard runners of GitHub Actions, `ubuntu-24.04` and `ubuntu-24.04-arm`: virtual machines with 4 processors and 16 GB. On x86-64 those are two cores with two threads each. Which processor one gets is chance, so each part of the
benchmark had a machine for itself, and the libraries took turns on it. **Compare the columns of a table, and not one table with another.**

| | x86-64 | arm64 |
|---|---|---|
| 25 queries, JSON and files that differ | Intel Xeon 6975P-C | Arm Neoverse-N2 |
| 22 analytics queries, 6 million rows | AMD EPYC 7763 | Arm Neoverse-N2 |
| 22 analytics queries, 60 million rows | Intel Xeon 6973P-C | Arm Neoverse-N2 |
| Single operators | AMD EPYC 9V45 | Arm Neoverse-N2 |

- Python 3.13, Polars 2.2.0 with its streaming engine, DuckDB 2.0.1 and pandas 3.1.2. Platelet is the wheel that a release would have, built in the manylinux container and not for the processor at hand.
- Medians of warm runs in fresh processes, as [on the Mac](benchmarks.md). Before a time is printed, Platelet's result is compared with that of Polars. For JSON and files that differ DuckDB's is too, and for the 22 queries those of DuckDB and pandas are compared with the published answers at the small size.
- The tables are from one run, the last one before this page was written. Two earlier runs, on other processors in part, gave 0.61 and 0.54 for the 25 queries on x86-64, 0.89 and 0.87 for the 22 with 6 million rows, and 0.80 and 0.84 for those with 60 million.
  Polars was faster in 3 and 7 of those last 22.

## x86-64

### 25 queries on 10 million rows

| 10 million rows | pandas | Polars | Platelet | vs. pandas | vs. Polars | pandas, peak | Polars, peak | Platelet, peak |
|---|--:|--:|--:|--:|--:|--:|--:|--:|
| Parquet: filter, group by 1,000 integers | 119.5 ms | 35.2 ms | 19.0 ms | 6.3x | 1.85x | 667 MiB | 362 MiB | 185 MiB |
| … by 100 strings | 102.2 ms | 37.2 ms | 17.5 ms | 5.8x | 2.13x | 568 MiB | 339 MiB | 183 MiB |
| … by nearly unique integers | 613.0 ms | 130.2 ms | 120.2 ms | 5.1x | 1.08x | 947 MiB | 711 MiB | 462 MiB |
| … on a file that Polars wrote |  | 52.0 ms | 44.6 ms |  | 1.17x |  | 257 MiB | 179 MiB |
| … with 10% nulls |  | 46.1 ms | 31.9 ms |  | 1.44x |  | 336 MiB | 188 MiB |
| Parquet: filter on a sorted column | 22.9 ms | 14.7 ms | 4.2 ms | 5.5x | 3.54x | 332 MiB | 252 MiB | 180 MiB |
| Group by, q1: sum by 100 strings | 134.2 ms | 47.0 ms | 15.5 ms | 8.6x | 3.03x | 2,104 MiB | 2,597 MiB | 2,574 MiB |
| q2: sum by two strings | 314.6 ms | 92.1 ms | 33.2 ms | 9.5x | 2.78x | 2,109 MiB | 2,651 MiB | 2,574 MiB |
| q3: sum, mean by 100,000 strings | 621.9 ms | 191.3 ms | 132.4 ms | 4.7x | 1.44x | 2,109 MiB | 2,835 MiB | 2,711 MiB |
| q4: three means by 100 integers |  | 38.7 ms | 18.6 ms |  | 2.09x |  | 2,597 MiB | 2,570 MiB |
| q5: three sums by 100,000 integers | 345.2 ms | 144.1 ms | 70.6 ms | 4.9x | 2.04x | 2,169 MiB | 2,745 MiB | 2,709 MiB |
| q6: median, sd by two integers |  | 218.0 ms | 174.7 ms |  | 1.25x |  | 3,263 MiB | 3,027 MiB |
| q7: max - min by 100,000 strings | 469.0 ms | 201.6 ms | 137.6 ms | 3.4x | 1.47x | 2,105 MiB | 2,792 MiB | 2,747 MiB |
| q8: two largest per group |  | 291.7 ms | 160.0 ms |  | 1.82x |  | 2,911 MiB | 2,996 MiB |
| q9: r squared by a string and an integer |  | 97.1 ms | 62.7 ms |  | 1.55x |  | 2,668 MiB | 2,587 MiB |
| q10: sum, count by all six keys |  | 659.9 ms | 363.5 ms |  | 1.82x |  | 5,841 MiB | 3,708 MiB |
| Join, j1: small table | 442.5 ms | 95.3 ms | 102.7 ms | 4.3x | 0.93x | 2,023 MiB | 4,209 MiB | 3,204 MiB |
| j2: medium table | 507.3 ms | 118.4 ms | 117.4 ms | 4.3x | 1.01x | 2,220 MiB | 4,666 MiB | 3,429 MiB |
| j3: medium table, left join | 365.6 ms | 116.3 ms | 62.8 ms | 5.8x | 1.85x | 1,829 MiB | 4,070 MiB | 2,684 MiB |
| j4: medium table, on strings | 1,174.8 ms | 137.8 ms | 138.5 ms | 8.5x | 0.99x | 2,140 MiB | 4,507 MiB | 3,354 MiB |
| j5: table of the same size | 2,568.2 ms | 874.9 ms | 413.2 ms | 6.2x | 2.12x | 3,195 MiB | 5,927 MiB | 4,755 MiB |
| Sort by a float | 654.5 ms | 247.4 ms | 112.3 ms | 5.8x | 2.20x | 1,467 MiB | 2,143 MiB | 2,024 MiB |
| Filter half the rows, compute a column | 92.1 ms | 17.1 ms | 21.0 ms | 4.4x | 0.81x | 1,404 MiB | 1,693 MiB | 1,644 MiB |
| CSV: group by 1,000 integers | 510.2 ms | 343.5 ms | 208.4 ms | 2.4x | 1.65x | 1,865 MiB | 659 MiB | 197 MiB |
| Parquet: 50M rows, all columns, group by | 1,659.5 ms | 528.5 ms | 276.5 ms | 6.0x | 1.91x | 2,985 MiB | 849 MiB | 206 MiB |

### 22 analytics queries

A ratio is Platelet's time or memory divided by Polars'. The peaks are those with 60 million rows, and in the last row their geometric mean.

| | Polars, 6M rows | Platelet | ratio | Polars, 60M rows | Platelet | ratio | Polars, peak | Platelet, peak | ratio |
|---|--:|--:|--:|--:|--:|--:|--:|--:|--:|
| q1 | 170.6 ms | 124.7 ms | 0.73 | 1,306 ms | 809 ms | 0.62 | 442 MiB | 174 MiB | 0.39 |
| q2 | 19.0 ms | 16.5 ms | 0.87 | 100 ms | 96 ms | 0.96 | 277 MiB | 172 MiB | 0.62 |
| q3 | 104.2 ms | 108.0 ms | 1.04 | 824 ms | 791 ms | 0.96 | 335 MiB | 259 MiB | 0.77 |
| q4 | 51.6 ms | 42.3 ms | 0.82 | 539 ms | 312 ms | 0.58 | 371 MiB | 208 MiB | 0.56 |
| q5 | 102.2 ms | 117.4 ms | 1.15 | 969 ms | 915 ms | 0.94 | 404 MiB | 309 MiB | 0.76 |
| q6 | 67.6 ms | 62.6 ms | 0.93 | 499 ms | 448 ms | 0.90 | 201 MiB | 161 MiB | 0.80 |
| q7 | 110.8 ms | 114.2 ms | 1.03 | 1,012 ms | 867 ms | 0.86 | 428 MiB | 342 MiB | 0.80 |
| q8 | 131.3 ms | 137.0 ms | 1.04 | 1,128 ms | 1,053 ms | 0.93 | 388 MiB | 203 MiB | 0.52 |
| q9 | 159.5 ms | 175.2 ms | 1.10 | 1,453 ms | 1,316 ms | 0.91 | 755 MiB | 624 MiB | 0.83 |
| q10 | 133.2 ms | 152.1 ms | 1.14 | 1,143 ms | 997 ms | 0.87 | 847 MiB | 728 MiB | 0.86 |
| q11 | 21.8 ms | 12.2 ms | 0.56 | 172 ms | 87 ms | 0.51 | 512 MiB | 173 MiB | 0.34 |
| q12 | 51.8 ms | 44.7 ms | 0.86 | 380 ms | 288 ms | 0.76 | 245 MiB | 198 MiB | 0.81 |
| q13 | 124.9 ms | 93.7 ms | 0.75 | 1,107 ms | 640 ms | 0.58 | 709 MiB | 793 MiB | 1.12 |
| q14 | 90.9 ms | 94.9 ms | 1.04 | 672 ms | 631 ms | 0.94 | 293 MiB | 255 MiB | 0.87 |
| q15 | 70.1 ms | 74.1 ms | 1.06 | 636 ms | 646 ms | 1.02 | 287 MiB | 250 MiB | 0.87 |
| q16 | 24.2 ms | 19.7 ms | 0.81 | 136 ms | 108 ms | 0.80 | 328 MiB | 244 MiB | 0.74 |
| q17 | 67.0 ms | 67.7 ms | 1.01 | 468 ms | 446 ms | 0.95 | 219 MiB | 163 MiB | 0.74 |
| q18 | 128.2 ms | 91.8 ms | 0.72 | 1,278 ms | 609 ms | 0.48 | 1,356 MiB | 642 MiB | 0.47 |
| q19 | 96.3 ms | 99.1 ms | 1.03 | 665 ms | 627 ms | 0.94 | 214 MiB | 179 MiB | 0.84 |
| q20 | 85.8 ms | 65.0 ms | 0.76 | 879 ms | 539 ms | 0.61 | 822 MiB | 190 MiB | 0.23 |
| q21 | 142.9 ms | 101.1 ms | 0.71 | 1,641 ms | 954 ms | 0.58 | 663 MiB | 485 MiB | 0.73 |
| q22 | 28.4 ms | 23.3 ms | 0.82 | 162 ms | 131 ms | 0.80 | 345 MiB | 224 MiB | 0.65 |
| all | 1,982 ms | 1,837 ms | 0.89 | 17,167 ms | 13,311 ms | 0.78 | 414 MiB | 274 MiB | 0.66 |

With DuckDB and pandas, on 60 million rows. Each process was stopped where it needed more than 8 GB.

| | pandas | DuckDB | Polars | Platelet |
|---|--:|--:|--:|--:|
| q1 | out of memory | 1,257 ms | 1,306 ms | 809 ms |
| q2 | 1,943 ms | 241 ms | 100 ms | 96 ms |
| q3 | 6,723 ms | 1,238 ms | 824 ms | 791 ms |
| q4 | 3,254 ms | 466 ms | 539 ms | 312 ms |
| q5 | out of memory | 1,189 ms | 969 ms | 915 ms |
| q6 | 1,429 ms | 635 ms | 499 ms | 448 ms |
| q7 | 10,087 ms | 1,231 ms | 1,012 ms | 867 ms |
| q8 | out of memory | 1,415 ms | 1,128 ms | 1,053 ms |
| q9 | out of memory | 2,378 ms | 1,453 ms | 1,316 ms |
| q10 | out of memory | 1,289 ms | 1,143 ms | 997 ms |
| q11 | 910 ms | 200 ms | 172 ms | 87 ms |
| q12 | 5,247 ms | 481 ms | 380 ms | 288 ms |
| q13 | 6,025 ms | 1,397 ms | 1,107 ms | 640 ms |
| q14 | 10,157 ms | 954 ms | 672 ms | 631 ms |
| q15 | 1,410 ms | 886 ms | 636 ms | 646 ms |
| q16 | 1,532 ms | 206 ms | 136 ms | 108 ms |
| q17 | 4,552 ms | 1,019 ms | 468 ms | 446 ms |
| q18 | 5,419 ms | 1,299 ms | 1,278 ms | 609 ms |
| q19 | out of memory | 957 ms | 665 ms | 627 ms |
| q20 | 5,876 ms | 802 ms | 879 ms | 539 ms |
| q21 | 11,017 ms | 1,782 ms | 1,641 ms | 954 ms |
| q22 | 712 ms | 236 ms | 162 ms | 131 ms |
| all | failed 6 | 21.6 s | 17.2 s | 13.3 s |

### JSON and files that differ

| | Polars | DuckDB | Platelet | vs. Polars | vs. DuckDB | Polars, peak | DuckDB, peak | Platelet, peak |
|---|--:|--:|--:|--:|--:|--:|--:|--:|
| NDJSON: filter, group by a string | 484.7 ms | 321.5 ms | 152.8 ms | 3.17x | 2.10x | 574 MiB | 329 MiB | 40 MiB |
| … all columns, collected | 568.8 ms | 457.9 ms | 226.5 ms | 2.51x | 2.02x | 1,208 MiB | 634 MiB | 430 MiB |
| … filter for few rows | 490.3 ms | 316.9 ms | 121.5 ms | 4.04x | 2.61x | 581 MiB | 299 MiB | 40 MiB |
| … group by, beside nested columns that it doesn't read | 268.8 ms | 165.4 ms | 73.4 ms | 3.66x | 2.25x | 370 MiB | 312 MiB | 39 MiB |
| JSON array: filter, group by a string | 1,202.2 ms | 409.6 ms | 57.6 ms | 20.86x | 7.11x | 1,985 MiB | 285 MiB | 40 MiB |
| … all columns, collected | 1,192.4 ms | 541.5 ms | 82.0 ms | 14.54x | 6.60x | 1,947 MiB | 383 MiB | 172 MiB |
| 200 NDJSON files that differ, group by | 521.1 ms | 317.7 ms | 189.9 ms | 2.74x | 1.67x | 952 MiB | 179 MiB | 44 MiB |
| 200 Parquet files that differ, group by | 60.6 ms | 47.5 ms | 28.8 ms | 2.10x | 1.65x | 220 MiB | 167 MiB | 30 MiB |
| 200 CSV files that differ, group by | 182.8 ms | 3,647.1 ms | 109.0 ms | 1.68x | 33.45x | 556 MiB | 550 MiB | 38 MiB |
| 200 Parquet files that are alike, group by | 47.3 ms | 46.1 ms | 33.3 ms | 1.42x | 1.38x | 126 MiB | 167 MiB | 29 MiB |

### Single operators

| 20 million rows | Polars | Platelet | ratio |
|---|--:|--:|--:|
| sum of integers | 3.6 ms | 4.2 ms | **1.16** |
| sum of integers with nulls | 11.6 ms | 3.8 ms | 0.33 |
| sum of floats | 3.6 ms | 3.6 ms | 0.99 |
| mean of integers | 3.8 ms | 3.8 ms | 1.00 |
| mean of integers with nulls | 4.3 ms | 4.0 ms | 0.95 |
| mean of floats | 3.6 ms | 4.0 ms | **1.10** |
| min of integers | 3.6 ms | 3.9 ms | **1.06** |
| min of integers with nulls | 3.9 ms | 4.0 ms | **1.01** |
| min of floats | 3.7 ms | 7.4 ms | **1.99** |
| max of integers | 4.1 ms | 3.8 ms | 0.91 |
| max of integers with nulls | 4.1 ms | 3.9 ms | 0.94 |
| max of floats | 3.8 ms | 7.7 ms | **2.05** |
| std of integers | 9.4 ms | 15.7 ms | **1.66** |
| std of integers with nulls | 10.0 ms | 21.7 ms | **2.16** |
| std of floats | 8.9 ms | 10.9 ms | **1.22** |
| first of integers | 0.1 ms | 0.3 ms | **2.06** |
| first of integers with nulls | 0.1 ms | 0.6 ms | **4.47** |
| first of floats | 0.1 ms | 0.3 ms | **2.35** |
| last of integers | 0.1 ms | 0.3 ms | **2.37** |
| last of integers with nulls | 0.1 ms | 0.6 ms | **5.08** |
| last of floats | 0.1 ms | 0.3 ms | **2.37** |
| median of integers | 8.5 ms | 14.8 ms | **1.75** |
| median of integers with nulls | 13.5 ms | 21.8 ms | **1.61** |
| median of floats | 10.0 ms | 14.9 ms | **1.48** |
| n_unique of integers | 321.9 ms | 107.5 ms | 0.33 |
| n_unique of integers with nulls | 384.6 ms | 112.2 ms | 0.29 |
| n_unique of floats | 373.0 ms | 104.6 ms | 0.28 |
| min of texts | 28.0 ms | 21.5 ms | 0.76 |
| first of texts | 0.1 ms | 0.3 ms | **2.19** |
| n_unique of texts | 67.2 ms | 17.5 ms | 0.26 |
| sum of floats, 5 groups | 43.8 ms | 9.0 ms | 0.20 |
| max of floats, 5 groups | 44.4 ms | 17.5 ms | 0.39 |
| std of floats, 5 groups | 49.8 ms | 22.7 ms | 0.46 |
| median of floats, 5 groups | 199.0 ms | 152.8 ms | 0.77 |
| n_unique of floats, 5 groups | 625.2 ms | 124.9 ms | 0.20 |
| sum of floats, 1,000 groups | 49.0 ms | 12.4 ms | 0.25 |
| max of floats, 1,000 groups | 56.2 ms | 20.0 ms | 0.36 |
| std of floats, 1,000 groups | 52.2 ms | 25.7 ms | 0.49 |
| median of floats, 1,000 groups | 141.0 ms | 156.6 ms | **1.11** |
| n_unique of floats, 1,000 groups | 527.1 ms | 120.3 ms | 0.23 |
| sum of floats, n / 20 groups | 437.9 ms | 117.4 ms | 0.27 |
| max of floats, n / 20 groups | 487.4 ms | 138.9 ms | 0.28 |
| std of floats, n / 20 groups | 568.3 ms | 134.2 ms | 0.24 |
| median of floats, n / 20 groups | 767.2 ms | 489.6 ms | 0.64 |
| n_unique of floats, n / 20 groups | 1,898.6 ms | 395.9 ms | 0.21 |
| i + 1 | 8.6 ms | 7.9 ms | 0.92 |
| i * 2 | 8.2 ms | 7.9 ms | 0.96 |
| i // 7 | 9.6 ms | 8.9 ms | 0.92 |
| i % 7 | 38.7 ms | 9.7 ms | 0.25 |
| i / 3 | 9.1 ms | 13.5 ms | **1.49** |
| f * f | 8.7 ms | 7.6 ms | 0.87 |
| f > 0.5 | 3.9 ms | 4.1 ms | **1.03** |
| i == 3 | 4.2 ms | 3.7 ms | 0.89 |
| is_null | 0.7 ms | 1.4 ms | **2.02** |
| fill_null | 10.0 ms | 10.8 ms | **1.08** |
| abs | 8.6 ms | 10.7 ms | **1.25** |
| cast to Float64 | 9.2 ms | 8.6 ms | 0.93 |
| round(2) | 11.8 ms | 12.9 ms | **1.09** |
| when | 13.3 ms | 12.7 ms | 0.96 |
| is_in 3 values | 4.3 ms | 4.0 ms | 0.93 |
| is_between | 5.3 ms | 5.2 ms | 0.97 |
| shift | 0.9 ms | 0.1 ms | 0.07 |
| diff | 9.3 ms | 7.8 ms | 0.84 |
| cum_sum | 27.5 ms | 22.0 ms | 0.80 |
| rolling_mean(50) | 54.5 ms | 35.6 ms | 0.65 |
| rolling_max(50) | 11.5 ms | 34.6 ms | **3.01** |
| rank | 470.7 ms | 144.6 ms | 0.31 |
| sum over 1,000 groups | 74.1 ms | 36.9 ms | 0.50 |
| to_uppercase | 117.2 ms | 28.1 ms | 0.24 |
| len_chars | 15.3 ms | 17.7 ms | **1.16** |
| s + 'x' | 122.7 ms | 36.8 ms | 0.30 |
| starts_with | 33.2 ms | 21.8 ms | 0.66 |
| contains | 114.1 ms | 70.7 ms | 0.62 |
| slice | 42.8 ms | 36.7 ms | 0.86 |
| filter to half | 11.6 ms | 12.9 ms | **1.11** |
| filter to 1% | 8.4 ms | 5.3 ms | 0.63 |
| sort integers | 139.1 ms | 83.8 ms | 0.60 |
| sort floats | 230.3 ms | 81.6 ms | 0.35 |
| sort by 2 keys, 3 columns | 3,053.8 ms | 152.7 ms | 0.05 |
| sort, first 10 | 22.0 ms | 4.6 ms | 0.21 |
| sort, first 1,000 | 27.7 ms | 9.5 ms | 0.34 |
| newest 10 of a log | 184.8 ms | 5.4 ms | 0.03 |
| sort by 2 keys, first 10 | 45.6 ms | 16.3 ms | 0.36 |
| unique | 194.7 ms | 240.6 ms | **1.24** |
| all, geometric mean | | | 0.69 |

## arm64

### 25 queries on 10 million rows, arm64

| 10 million rows | pandas | Polars | Platelet | vs. pandas | vs. Polars | pandas, peak | Polars, peak | Platelet, peak |
|---|--:|--:|--:|--:|--:|--:|--:|--:|
| Parquet: filter, group by 1,000 integers | 108.8 ms | 23.6 ms | 16.5 ms | 6.6x | 1.43x | 633 MiB | 340 MiB | 152 MiB |
| … by 100 strings | 71.5 ms | 28.7 ms | 14.9 ms | 4.8x | 1.93x | 564 MiB | 330 MiB | 151 MiB |
| … by nearly unique integers | 675.4 ms | 72.5 ms | 90.2 ms | 7.5x | 0.80x | 929 MiB | 678 MiB | 428 MiB |
| … on a file that Polars wrote |  | 39.0 ms | 30.9 ms |  | 1.26x |  | 241 MiB | 146 MiB |
| … with 10% nulls |  | 33.8 ms | 26.7 ms |  | 1.27x |  | 333 MiB | 156 MiB |
| Parquet: filter on a sorted column | 21.8 ms | 14.8 ms | 3.6 ms | 6.1x | 4.14x | 305 MiB | 236 MiB | 149 MiB |
| Group by, q1: sum by 100 strings | 147.3 ms | 27.6 ms | 9.6 ms | 15.3x | 2.87x | 2,080 MiB | 2,587 MiB | 2,551 MiB |
| q2: sum by two strings | 386.1 ms | 67.6 ms | 20.6 ms | 18.7x | 3.28x | 2,091 MiB | 2,649 MiB | 2,551 MiB |
| q3: sum, mean by 100,000 strings | 812.8 ms | 184.8 ms | 105.8 ms | 7.7x | 1.75x | 2,084 MiB | 2,821 MiB | 2,691 MiB |
| q4: three means by 100 integers |  | 27.0 ms | 13.3 ms |  | 2.03x |  | 2,572 MiB | 2,538 MiB |
| q5: three sums by 100,000 integers | 381.0 ms | 107.3 ms | 44.7 ms | 8.5x | 2.40x | 2,151 MiB | 2,755 MiB | 2,665 MiB |
| q6: median, sd by two integers |  | 178.9 ms | 115.7 ms |  | 1.55x |  | 3,198 MiB | 3,004 MiB |
| q7: max - min by 100,000 strings | 757.2 ms | 187.7 ms | 108.1 ms | 7.0x | 1.74x | 2,083 MiB | 2,805 MiB | 2,715 MiB |
| q8: two largest per group |  | 243.3 ms | 96.5 ms |  | 2.52x |  | 2,914 MiB | 2,967 MiB |
| q9: r squared by a string and an integer |  | 74.7 ms | 47.0 ms |  | 1.59x |  | 2,643 MiB | 2,545 MiB |
| q10: sum, count by all six keys |  | 418.9 ms | 261.0 ms |  | 1.61x |  | 5,292 MiB | 3,683 MiB |
| Join, j1: small table | 359.3 ms | 47.0 ms | 41.7 ms | 8.6x | 1.13x | 1,994 MiB | 4,093 MiB | 3,184 MiB |
| j2: medium table | 486.6 ms | 71.6 ms | 50.9 ms | 9.6x | 1.41x | 2,199 MiB | 4,580 MiB | 3,392 MiB |
| j3: medium table, left join | 368.9 ms | 78.6 ms | 35.6 ms | 10.4x | 2.21x | 1,766 MiB | 3,987 MiB | 2,645 MiB |
| j4: medium table, on strings | 1,154.8 ms | 89.3 ms | 70.4 ms | 16.4x | 1.27x | 2,107 MiB | 4,390 MiB | 3,326 MiB |
| j5: table of the same size | 3,482.1 ms | 563.4 ms | 254.4 ms | 13.7x | 2.21x | 3,176 MiB | 5,672 MiB | 4,725 MiB |
| Sort by a float | 1,532.8 ms | 163.8 ms | 63.9 ms | 24.0x | 2.56x | 1,413 MiB | 2,072 MiB | 1,988 MiB |
| Filter half the rows, compute a column | 57.1 ms | 10.8 ms | 14.4 ms | 4.0x | 0.75x | 1,402 MiB | 1,695 MiB | 1,610 MiB |
| CSV: group by 1,000 integers | 403.1 ms | 266.4 ms | 179.2 ms | 2.2x | 1.49x | 1,851 MiB | 642 MiB | 164 MiB |
| Parquet: 50M rows, all columns, group by | 1,150.1 ms | 398.3 ms | 231.8 ms | 5.0x | 1.72x | 2,940 MiB | 789 MiB | 174 MiB |

### 22 analytics queries, arm64

| | Polars, 6M rows | Platelet | ratio | Polars, 60M rows | Platelet | ratio | Polars, peak | Platelet, peak | ratio |
|---|--:|--:|--:|--:|--:|--:|--:|--:|--:|
| q1 | 117.0 ms | 59.2 ms | 0.51 | 1,120 ms | 517 ms | 0.46 | 435 MiB | 152 MiB | 0.35 |
| q2 | 16.5 ms | 10.3 ms | 0.62 | 86 ms | 63 ms | 0.73 | 272 MiB | 145 MiB | 0.53 |
| q3 | 67.6 ms | 52.2 ms | 0.77 | 787 ms | 486 ms | 0.62 | 338 MiB | 233 MiB | 0.69 |
| q4 | 34.5 ms | 23.1 ms | 0.67 | 347 ms | 209 ms | 0.60 | 419 MiB | 184 MiB | 0.44 |
| q5 | 66.8 ms | 57.9 ms | 0.87 | 786 ms | 568 ms | 0.72 | 370 MiB | 296 MiB | 0.80 |
| q6 | 45.9 ms | 28.2 ms | 0.61 | 421 ms | 260 ms | 0.62 | 184 MiB | 134 MiB | 0.73 |
| q7 | 72.9 ms | 56.3 ms | 0.77 | 893 ms | 533 ms | 0.60 | 445 MiB | 321 MiB | 0.72 |
| q8 | 85.3 ms | 62.0 ms | 0.73 | 869 ms | 611 ms | 0.70 | 381 MiB | 182 MiB | 0.48 |
| q9 | 105.8 ms | 86.6 ms | 0.82 | 1,192 ms | 795 ms | 0.67 | 728 MiB | 605 MiB | 0.83 |
| q10 | 87.5 ms | 78.1 ms | 0.89 | 970 ms | 621 ms | 0.64 | 851 MiB | 699 MiB | 0.82 |
| q11 | 16.3 ms | 7.1 ms | 0.44 | 123 ms | 57 ms | 0.46 | 433 MiB | 146 MiB | 0.34 |
| q12 | 37.2 ms | 25.4 ms | 0.68 | 328 ms | 190 ms | 0.58 | 233 MiB | 173 MiB | 0.74 |
| q13 | 77.6 ms | 47.4 ms | 0.61 | 863 ms | 380 ms | 0.44 | 773 MiB | 763 MiB | 0.99 |
| q14 | 59.3 ms | 41.9 ms | 0.71 | 544 ms | 380 ms | 0.70 | 283 MiB | 230 MiB | 0.81 |
| q15 | 46.3 ms | 36.4 ms | 0.79 | 525 ms | 434 ms | 0.83 | 297 MiB | 223 MiB | 0.75 |
| q16 | 19.2 ms | 13.1 ms | 0.68 | 106 ms | 73 ms | 0.69 | 337 MiB | 219 MiB | 0.65 |
| q17 | 44.7 ms | 30.3 ms | 0.68 | 396 ms | 270 ms | 0.68 | 213 MiB | 137 MiB | 0.64 |
| q18 | 77.8 ms | 49.6 ms | 0.64 | 919 ms | 365 ms | 0.40 | 1,320 MiB | 616 MiB | 0.47 |
| q19 | 64.3 ms | 46.5 ms | 0.72 | 564 ms | 389 ms | 0.69 | 197 MiB | 154 MiB | 0.78 |
| q20 | 57.3 ms | 35.2 ms | 0.61 | 669 ms | 337 ms | 0.50 | 858 MiB | 170 MiB | 0.20 |
| q21 | 92.2 ms | 58.4 ms | 0.63 | 1,304 ms | 617 ms | 0.47 | 726 MiB | 458 MiB | 0.63 |
| q22 | 22.0 ms | 13.9 ms | 0.63 | 135 ms | 89 ms | 0.66 | 336 MiB | 195 MiB | 0.58 |
| all | 1,314 ms | 919 ms | 0.68 | 13,949 ms | 8,241 ms | 0.60 | 410 MiB | 246 MiB | 0.60 |

With DuckDB and pandas, on 60 million rows. Each process was stopped where it needed more than 8 GB.

| | pandas | DuckDB | Polars | Platelet |
|---|--:|--:|--:|--:|
| q1 | out of memory | 842 ms | 1,120 ms | 517 ms |
| q2 | 1,412 ms | 154 ms | 86 ms | 63 ms |
| q3 | 6,408 ms | 805 ms | 787 ms | 486 ms |
| q4 | 2,285 ms | 378 ms | 347 ms | 209 ms |
| q5 | out of memory | 748 ms | 786 ms | 568 ms |
| q6 | 953 ms | 385 ms | 421 ms | 260 ms |
| q7 | 9,616 ms | 801 ms | 893 ms | 533 ms |
| q8 | out of memory | 905 ms | 869 ms | 611 ms |
| q9 | out of memory | 1,712 ms | 1,192 ms | 795 ms |
| q10 | out of memory | 834 ms | 970 ms | 621 ms |
| q11 | 640 ms | 128 ms | 123 ms | 57 ms |
| q12 | 3,776 ms | 421 ms | 328 ms | 190 ms |
| q13 | 6,462 ms | 1,151 ms | 863 ms | 380 ms |
| q14 | 11,185 ms | 616 ms | 544 ms | 380 ms |
| q15 | 934 ms | 531 ms | 525 ms | 434 ms |
| q16 | 1,188 ms | 183 ms | 106 ms | 73 ms |
| q17 | 4,762 ms | 730 ms | 396 ms | 270 ms |
| q18 | 4,306 ms | 1,086 ms | 919 ms | 365 ms |
| q19 | out of memory | 613 ms | 564 ms | 389 ms |
| q20 | 5,257 ms | 585 ms | 669 ms | 337 ms |
| q21 | 8,991 ms | 1,428 ms | 1,304 ms | 617 ms |
| q22 | 932 ms | 189 ms | 135 ms | 89 ms |
| all | failed 6 | 15.2 s | 13.9 s | 8.2 s |

### JSON and files that differ, arm64

| | Polars | DuckDB | Platelet | vs. Polars | vs. DuckDB | Polars, peak | DuckDB, peak | Platelet, peak |
|---|--:|--:|--:|--:|--:|--:|--:|--:|
| NDJSON: filter, group by a string | 422.7 ms | 234.2 ms | 130.2 ms | 3.25x | 1.80x | 577 MiB | 281 MiB | 38 MiB |
| … all columns, collected | 458.9 ms | 345.6 ms | 187.0 ms | 2.45x | 1.85x | 1,168 MiB | 627 MiB | 429 MiB |
| … filter for few rows | 421.3 ms | 237.3 ms | 105.3 ms | 4.00x | 2.25x | 605 MiB | 262 MiB | 38 MiB |
| … group by, beside nested columns that it doesn't read | 241.5 ms | 122.5 ms | 63.8 ms | 3.78x | 1.92x | 373 MiB | 286 MiB | 37 MiB |
| JSON array: filter, group by a string | 1,023.5 ms | 404.8 ms | 55.2 ms | 18.53x | 7.33x | 1,990 MiB | 261 MiB | 38 MiB |
| … all columns, collected | 1,030.4 ms | 535.3 ms | 73.6 ms | 13.99x | 7.27x | 1,961 MiB | 402 MiB | 171 MiB |
| 200 NDJSON files that differ, group by | 459.7 ms | 253.9 ms | 167.8 ms | 2.74x | 1.51x | 960 MiB | 157 MiB | 42 MiB |
| 200 Parquet files that differ, group by | 76.7 ms | 51.4 ms | 22.6 ms | 3.40x | 2.28x | 220 MiB | 156 MiB | 28 MiB |
| 200 CSV files that differ, group by | 172.9 ms | 3,399.3 ms | 83.9 ms | 2.06x | 40.52x | 682 MiB | 527 MiB | 36 MiB |
| 200 Parquet files that are alike, group by | 53.3 ms | 46.1 ms | 24.6 ms | 2.17x | 1.88x | 125 MiB | 151 MiB | 28 MiB |

### Single operators, arm64

| 20 million rows | Polars | Platelet | ratio |
|---|--:|--:|--:|
| sum of integers | 3.2 ms | 3.1 ms | 0.96 |
| sum of integers with nulls | 8.4 ms | 5.4 ms | 0.64 |
| sum of floats | 2.5 ms | 2.5 ms | **1.02** |
| mean of integers | 2.5 ms | 3.0 ms | **1.18** |
| mean of integers with nulls | 5.2 ms | 5.5 ms | **1.06** |
| mean of floats | 2.5 ms | 2.5 ms | **1.02** |
| min of integers | 2.5 ms | 2.6 ms | **1.04** |
| min of integers with nulls | 5.5 ms | 3.8 ms | 0.70 |
| min of floats | 2.6 ms | 4.9 ms | **1.90** |
| max of integers | 2.5 ms | 2.7 ms | **1.07** |
| max of integers with nulls | 5.4 ms | 3.9 ms | 0.72 |
| max of floats | 2.5 ms | 6.0 ms | **2.36** |
| std of integers | 5.7 ms | 10.5 ms | **1.83** |
| std of integers with nulls | 7.5 ms | 13.6 ms | **1.82** |
| std of floats | 5.0 ms | 6.6 ms | **1.33** |
| first of integers | 0.3 ms | 0.4 ms | **1.33** |
| first of integers with nulls | 0.3 ms | 0.6 ms | **2.12** |
| first of floats | 0.3 ms | 0.4 ms | **1.25** |
| last of integers | 0.3 ms | 0.4 ms | **1.29** |
| last of integers with nulls | 0.3 ms | 0.6 ms | **2.15** |
| last of floats | 0.3 ms | 0.4 ms | **1.25** |
| median of integers | 7.9 ms | 17.2 ms | **2.17** |
| median of integers with nulls | 10.1 ms | 23.7 ms | **2.34** |
| median of floats | 10.0 ms | 19.2 ms | **1.92** |
| n_unique of integers | 245.9 ms | 66.5 ms | 0.27 |
| n_unique of integers with nulls | 275.2 ms | 75.2 ms | 0.27 |
| n_unique of floats | 251.6 ms | 67.8 ms | 0.27 |
| min of texts | 18.9 ms | 17.5 ms | 0.93 |
| first of texts | 0.3 ms | 0.4 ms | **1.29** |
| n_unique of texts | 53.8 ms | 17.4 ms | 0.32 |
| sum of floats, 5 groups | 38.5 ms | 9.3 ms | 0.24 |
| max of floats, 5 groups | 39.1 ms | 16.3 ms | 0.42 |
| std of floats, 5 groups | 44.6 ms | 21.8 ms | 0.49 |
| median of floats, 5 groups | 196.8 ms | 146.5 ms | 0.74 |
| n_unique of floats, 5 groups | 548.2 ms | 85.4 ms | 0.16 |
| sum of floats, 1,000 groups | 42.3 ms | 13.9 ms | 0.33 |
| max of floats, 1,000 groups | 45.9 ms | 19.6 ms | 0.43 |
| std of floats, 1,000 groups | 47.6 ms | 26.2 ms | 0.55 |
| median of floats, 1,000 groups | 153.1 ms | 151.5 ms | 0.99 |
| n_unique of floats, 1,000 groups | 447.3 ms | 82.1 ms | 0.18 |
| sum of floats, n / 20 groups | 302.5 ms | 120.2 ms | 0.40 |
| max of floats, n / 20 groups | 339.3 ms | 145.4 ms | 0.43 |
| std of floats, n / 20 groups | 424.1 ms | 145.5 ms | 0.34 |
| median of floats, n / 20 groups | 889.9 ms | 426.5 ms | 0.48 |
| n_unique of floats, n / 20 groups | 1,556.7 ms | 329.6 ms | 0.21 |
| i + 1 | 4.0 ms | 6.5 ms | **1.62** |
| i * 2 | 4.0 ms | 8.0 ms | **2.00** |
| i // 7 | 10.5 ms | 8.9 ms | 0.85 |
| i % 7 | 25.7 ms | 9.0 ms | 0.35 |
| i / 3 | 7.1 ms | 21.2 ms | **2.97** |
| f * f | 4.3 ms | 6.2 ms | **1.43** |
| f > 0.5 | 3.4 ms | 5.0 ms | **1.48** |
| i == 3 | 2.9 ms | 4.1 ms | **1.44** |
| is_null | 0.9 ms | 1.3 ms | **1.51** |
| fill_null | 4.6 ms | 11.9 ms | **2.56** |
| abs | 4.6 ms | 9.9 ms | **2.16** |
| cast to Float64 | 3.8 ms | 8.4 ms | **2.20** |
| round(2) | 9.8 ms | 35.8 ms | **3.67** |
| when | 6.7 ms | 15.6 ms | **2.33** |
| is_in 3 values | 4.2 ms | 7.0 ms | **1.67** |
| is_between | 6.6 ms | 8.5 ms | **1.29** |
| shift | 3.2 ms | 0.1 ms | 0.04 |
| diff | 7.0 ms | 6.6 ms | 0.95 |
| cum_sum | 29.7 ms | 13.5 ms | 0.45 |
| rolling_mean(50) | 46.3 ms | 41.0 ms | 0.89 |
| rolling_max(50) | 10.2 ms | 33.2 ms | **3.25** |
| rank | 485.7 ms | 134.5 ms | 0.28 |
| sum over 1,000 groups | 61.4 ms | 37.8 ms | 0.61 |
| to_uppercase | 99.4 ms | 22.7 ms | 0.23 |
| len_chars | 14.3 ms | 17.1 ms | **1.19** |
| s + 'x' | 90.7 ms | 27.4 ms | 0.30 |
| starts_with | 17.3 ms | 17.2 ms | 1.00 |
| contains | 89.2 ms | 54.9 ms | 0.62 |
| slice | 34.1 ms | 31.1 ms | 0.91 |
| filter to half | 11.3 ms | 13.7 ms | **1.20** |
| filter to 1% | 6.7 ms | 6.0 ms | 0.89 |
| sort integers | 117.6 ms | 96.6 ms | 0.82 |
| sort floats | 150.8 ms | 98.8 ms | 0.66 |
| sort by 2 keys, 3 columns | 2,143.9 ms | 149.8 ms | 0.07 |
| sort, first 10 | 22.2 ms | 6.2 ms | 0.28 |
| sort, first 1,000 | 24.4 ms | 13.8 ms | 0.57 |
| newest 10 of a log | 184.5 ms | 7.4 ms | 0.04 |
| sort by 2 keys, first 10 | 35.9 ms | 23.9 ms | 0.66 |
| unique | 610.3 ms | 207.9 ms | 0.34 |
| all, geometric mean | | | 0.77 |

## Run it yourself

Fork the repository, and start the workflow [bench](../.github/workflows/bench.yml) by hand or push a branch whose name begins with `bench/`. It builds the wheels, and each part uploads its results as JSON, with what `lscpu` and `free` say about its machine.
It takes about half an hour. `python bench/tables.py DIR` prints the tables from the JSON files. Those above are from [bench/linux](../bench/linux).

On a Linux machine of your own the commands are [the same as on the Mac](benchmarks.md#run-it-yourself).
