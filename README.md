# platelet

A small, fast DataFrame library for Python. It has the parts of the Polars API that analytical queries are made of, and its engine is written in
[Blood](https://github.com/anomalyco/blood).

**Status: alpha.** It runs on macOS 15 or later with Apple silicon, and on Python 3.10 or later. What it can't do yet is [listed below](#not-there-yet).

```
pip install --pre platelet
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

## Compared with Polars

Against Polars 2.2.0 with its streaming engine, on an Apple M4 with 10 cores and 16 GB, macOS 27, Python 3.13, 10 threads each. A time is the median of 15 warm
runs, five in each of three fresh processes that took turns, one process at a time. Memory is the most that the process ever held, its input included.

| 10 million rows | Polars | platelet | | Polars, peak | platelet, peak |
|---|--:|--:|--:|--:|--:|
| Parquet: filter, group by 1,000 integers | 13.9 ms | 6.8 ms | 2.03x | 458 MiB | 132 MiB |
| … by 100 strings | 15.4 ms | 6.3 ms | 2.43x | 454 MiB | 131 MiB |
| … by nearly unique integers | 56.2 ms | 34.0 ms | 1.65x | 681 MiB | 404 MiB |
| … on a file that Polars wrote | 17.3 ms | 13.9 ms | 1.24x | 433 MiB | 125 MiB |
| … with 10% nulls | 15.0 ms | 10.1 ms | 1.47x | 436 MiB | 144 MiB |
| Parquet: filter on a sorted column | 6.3 ms | 1.5 ms | 4.25x | 185 MiB | 100 MiB |
| Parquet: 50M rows, all columns, group by | 157.9 ms | 96.9 ms | 1.63x | 1,656 MiB | 198 MiB |
| CSV: group by 1,000 integers | 98.7 ms | 59.8 ms | 1.65x | 811 MiB | 155 MiB |
| Group by, q1: sum by 100 strings | 8.9 ms | 6.2 ms | 1.44x | 2,361 MiB | 2,598 MiB |
| q2: sum by two strings | 26.0 ms | 16.4 ms | 1.59x | 2,492 MiB | 2,648 MiB |
| q3: sum, mean by 100,000 strings | 72.2 ms | 44.9 ms | 1.61x | 2,677 MiB | 3,131 MiB |
| q4: three means by 100 integers | 8.8 ms | 8.0 ms | 1.11x | 2,359 MiB | 2,608 MiB |
| q5: three sums by 100,000 integers | 49.1 ms | 41.2 ms | 1.19x | 2,573 MiB | 3,111 MiB |
| q6: median, sd by two integers | 76.7 ms | 56.4 ms | 1.36x | 2,908 MiB | 3,095 MiB |
| q7: max - min by 100,000 strings | 72.8 ms | 45.6 ms | 1.60x | 2,662 MiB | 3,131 MiB |
| q8: two largest per group | 98.0 ms | 87.1 ms | 1.12x | 2,753 MiB | 3,083 MiB |
| q9: r squared by two strings | 28.7 ms | 30.8 ms | **0.93x** | 2,523 MiB | 2,737 MiB |
| q10: sum, count by all six keys | 252.3 ms | 301.2 ms | **0.84x** | 4,763 MiB | 4,596 MiB |
| Join, j1: small table | 31.5 ms | 30.3 ms | 1.04x | 3,881 MiB | 3,201 MiB |
| j2: medium table | 38.2 ms | 31.0 ms | 1.23x | 4,299 MiB | 3,406 MiB |
| j3: medium table, left join | 33.9 ms | 13.8 ms | 2.45x | 3,754 MiB | 2,640 MiB |
| j4: medium table, on strings | 48.7 ms | 37.5 ms | 1.30x | 4,146 MiB | 3,337 MiB |
| j5: table of the same size | 316.9 ms | 155.3 ms | 2.04x | 4,896 MiB | 4,663 MiB |
| Sort by a float | 52.9 ms | 42.7 ms | 1.24x | 1,931 MiB | 2,238 MiB |
| Filter half the rows, compute a column | 6.3 ms | 5.2 ms | 1.20x | 1,543 MiB | 1,547 MiB |

What to know about these numbers:

- **Polars is faster in q9 and q10.** q9 is the square of a correlation. Polars has `corr`, and platelet computes it from sums. In q10 nearly every row is a group of its own.
- Polars is also ahead in the first run of a new process in five queries: q8, q9, q10, j1 and j2.
- Queries on files take platelet 12% to 59% of the memory. Grouping and sorting data that is in memory already takes it a little more than Polars, up to 21% here.
- The joins and q10 need several gigabytes. When another process held gigabytes too, and this machine began to swap, joins that write most of their
  rows took platelet about twice as long as Polars.
- Polars computes the median in q6 outside its streaming engine.
- It is one machine and one kind of data. The queries q1 to q10 and the joins are modelled on [db-benchmark](https://github.com/duckdblabs/db-benchmark).

| | Polars | platelet |
|---|--:|--:|
| Download | 46.6 MB | 2.0 MB |
| Installed | 155.1 MB | 4.1 MB |
| `import`, on top of starting Python | 78 ms | 3 ms |

To run it yourself: `python bench/run.py`. No time is printed until both results have been compared.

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
