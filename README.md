# platelet

A small, fast DataFrame library for Python. It has the parts of the Polars API that analytical queries are made of, and its engine is written in
[Blood](https://github.com/anomalyco/blood).

**Status: alpha.** It runs on macOS 15 or later with Apple silicon, and on Python 3.10 or later. What it can't do yet is [listed below](#not-there-yet).

```
uv add platelet        # or: pip install platelet
```

## What it looks like

```python
import platelet as pl

trips = pl.DataFrame({
    "city": ["Oslo", "Lima", "Oslo", "Rome", "Lima", "Oslo"],
    "km": [3.5, 12.0, 8.1, None, 4.4, 1.0],
    "riders": [1, 2, 4, 1, 3, 1],
})

(
    trips.filter(pl.col("km") > 1)
    .with_columns((pl.col("km") * pl.col("riders")).alias("rider_km"))
    .group_by("city")
    .agg(pl.len().alias("trips"), pl.col("rider_km").sum())
    .sort("rider_km", descending=True)
    .collect()
)
```

```
platelet.DataFrame: 2 rows x 3 columns
city    trips  rider_km
String  Int64   Float64
------  -----  --------
Lima        2      37.2
Oslo        2      35.9
```

There is one kind of frame. It is a plan until its data is needed: by `collect()`, by `rows()` or `to_dict()`, by writing a file, or by any library that
reads Arrow streams, such as `pyarrow.table(frame)`. Files are read in pieces, and only the columns and row groups that a query needs.

```python
trips.write_parquet("trips.parquet")

far = pl.scan_parquet("trips.parquet").filter(pl.col("km") > 4).select("city", "km")
far.write_csv("far.csv")
print(far.explain())
```

```
scan_parquet trips.parquet: 2 of 3 columns (city, km)
filter ("km" > 4)
select "city", "km"
```

Mistakes show up at the line that makes them, not when the query runs:

```python
trips.filter(pl.col("riders") > "2")
```

```
platelet.TypeMismatchError: cannot compare Int64 column "riders" with String "2"
  cast one side: pl.col("riders").cast(pl.String)
```

## Compared with pandas and Polars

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

What to know about these numbers:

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

| | pandas | Polars | platelet |
|---|--:|--:|--:|
| Download | 17.1 MB | 46.6 MB | 2.0 MB |
| Installed | 65.1 MB | 155.1 MB | 4.1 MB |
| `import`, on top of starting Python | 210 ms | 76 ms | 2 ms |

pandas is counted with NumPy and its other requirements, but without pyarrow, which it needs for Parquet: another 38.8 MB to download.
Its import time includes pyarrow, which pandas loads where it is installed.

To run it yourself: `python bench/run.py`. No time is printed until the results have been compared. The numbers above are from
[bench/results.json](https://github.com/treyorr/platelet/blob/main/bench/results.json).

Where platelet gives another answer than Polars 2.2.0, it is on purpose:

- Integer overflow raises an error, in sums too. Counts are `Int64`.
- Rows come out in the same order whatever the number of threads. Groups are in the order in which they first appear.
- NaN is the largest float everywhere. In Polars `max` skips it.
- Nothing converts to or from text, Booleans or dates without `cast()`.
- A plain string is a column only where columns are selected. In `then("big")` it is text.
- CSV values with leading zeros, such as postcodes, stay text.

[tests/divergences.py](https://github.com/treyorr/platelet/blob/main/tests/divergences.py) has the whole list with the reasons.

## Not there yet

- Linux and Windows.
- Spilling to disk. Joins, sorts, `unique`, windows, medians and group-bys with very many groups hold their rows in memory. `explain()` says which steps do. Polars
  spills, so use it for those when the data is larger than memory.
- Lists, structs, `Decimal` and `Categorical`. A Parquet file may have such columns as long as the query doesn't touch them.
- Right joins (swap the frames), `over()` inside `over()`, and joins on conditions other than equality.
- Files in cloud storage, several files at once, JSON, and Parquet files with brotli compression (reading works, writing doesn't).
- `Series`, SQL and Python functions on rows aren't planned.

## API

**Frames** `select` `with_columns` `filter` `group_by().agg` `join` `sort` `unique` `head` `tail` `slice` `drop` `rename` `collect` `explain` `schema` `columns` `height`
`to_dict` `rows` `item` `to_numpy` `write_parquet` `write_csv`

**Input** `DataFrame(dict)` `scan_parquet` `scan_csv` `read_parquet` `read_csv` `from_arrow` (a table of any library that hands out Arrow streams, such as
pyarrow and Polars)

**Expressions** `col` `lit` `when` `len` `concat` `coalesce`, operators, and `alias` `cast` `sum` `mean` `min` `max` `count` `n_unique` `std` `var` `median` `quantile` `first`
`last` `is_null` `is_not_null` `is_nan` `is_in` `is_between` `fill_null` `fill_nan` `abs` `round` `clip` `over` `shift` `cum_sum` `rank`

**Text** `str.` `contains` `starts_with` `ends_with` `replace` `replace_all` `slice` `to_lowercase` `to_uppercase` `strip_chars` `len_chars` `to_date`

**Time** `dt.` `year` `month` `day` `hour` `weekday` `truncate`

## Building it

It takes Clang 16 or later and [Blood](https://github.com/anomalyco/blood) 0.0.22.

```
python build_engine.py     # the engine, into src/platelet
python tests/run.py        # the tests, which compare every result with Polars
```

[DESIGN.md](https://github.com/treyorr/platelet/blob/main/DESIGN.md) says how it works and why.

## License

MIT
