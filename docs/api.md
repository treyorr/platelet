# API at a glance

It is the parts of the Polars API that analytical queries are made of, under the same names. `help(pl.scan_parquet)` and the like describe each function.

**Frames** `select` `with_columns` `filter` `group_by().agg` `group_by().len` `join` `sort` `unique` `head` `tail` `slice` `drop` `rename` `collect` `explain` `schema` `columns` `height` `shape` `unpivot` `describe`
`to_dict` `to_dicts` `rows` `item` `to_numpy` `write_parquet` `write_csv` `sink_parquet` `sink_csv`

**[Data contracts](contracts.md)** `Contract` `check` `split` `DataType.nullable`

**Input** `DataFrame(dict)` `DataFrame([row dicts])` `scan_parquet` `scan_csv` `scan_ndjson` `scan_json` `read_parquet` `read_csv` `read_ndjson` `read_json` `schema_diff` `from_arrow` (a table of any library that hands out Arrow streams, such as
pyarrow, Polars and DuckDB). A missing key in a row dict is null. Keys become columns in the order they first appear. `[{}, {}]` is two rows and no columns, unless `schema=` names columns. `schema=` gives types that aren't to be inferred; extra columns stay, and a name that isn't among the data is an error.

The `scan_` functions take a path, a path with wildcards (`"logs/**/*.parquet"`), for Parquet a folder, the bytes of a file, an open file, or a list of these. Many files are
read one after another as if they were one, a piece at a time. They need the same columns, unless [`union_by_name=True`](start.md#files-whose-columns-differ) is given: then a column that a file lacks is null
there, and numbers of several types get one that holds them. `schema_diff` lists what differs between files. JSON files are always read that way.

`scan_csv` infers the types from samples of the files. `schema_overrides={"zip": pl.String, "price": pl.Float64}` gives some columns their types instead, and then a value that
isn't of the type is a `ParseError` with its file, row and column. `separator`, `quote_char`, `skip_rows`, `decimal_comma`, `truncate_ragged_lines` and `encoding` read [files that are written differently](start.md#messy-csv-files). A contract right on that scan re-reads declared columns by the contract and undeclared columns as text, whatever `schema_overrides` says. Every type but `Duration` can be read. A date is `2024-01-02`; a time is `2024-01-02 03:04:05.000000`, with a space
or a `T`, and may stop after the minutes or be the date alone. In a `Datetime` in UTC it ends in `Z` or an offset such as `+00:00`, and in one without a zone it doesn't.

`scan_ndjson` reads files with a JSON object on each line, and `scan_json` files with one array of objects, or one object. Both infer the columns from samples: 100 rows at least, or `infer_schema_length` rows, and all rows
for `None`. A key that no sample showed is a `ParseError`, not a column that is silently missing, and `schema_overrides={"key": pl.Int64}` adds it. An object or a list within a row is a `String` with its JSON text, and so is a
column that mixes types. [More](start.md#json)

Folders such as `sales/year=2026/month=1` become the columns `year` and `month` of `scan_parquet("sales")`, and a filter on them leaves files out without opening them. `explain()` shows it: `4 of 84 files`. `hive_schema={"month": pl.String}` sets types that would be inferred, and `hive_partitioning=True` does the
same for a path with wildcards, a file or a list. There is no function that writes such folders: write a file for each key, as [here](start.md#folders-that-name-columns).

**Expressions** `col` (also `col.name`) `lit` `when` `len` `concat` `coalesce`, `sum` `mean` `min` `max` of one column name, operators, and `not_` `alias` `cast` `sum` `mean` `min` `max` `count` `n_unique` `unique` `filter` (inside an aggregate) `std` `var` `median` `quantile` `first`
`last` `is_null` `is_not_null` `is_nan` `is_in` `is_between` `fill_null` `fill_nan` `abs` `round` `clip` `over` `shift` `diff` `pct_change` `forward_fill` `backward_fill` `cum_sum` `cum_min` `cum_max` `cum_count` `rolling_sum` `rolling_mean` `rolling_min` `rolling_max` `rank`

**Text** `str.` `contains` `starts_with` `ends_with` `replace` `replace_all` `slice` `to_lowercase` `to_uppercase` `strip_chars` `len_chars` `to_date` `to_datetime`

**Time** `dt.` `year` `month` `day` `hour` `weekday` `truncate`

## Frames are plans

There is one kind of frame. It is a plan until its data is needed: by `collect()`, by `rows()`, `to_dict()` or `to_dicts()`, by `height`, `shape` or `len()`, by writing a file, or by any library that
reads Arrow streams, such as `pyarrow.table(frame)`, `polars.DataFrame(frame)` and `duckdb.sql("select * from frame")`. They share the memory of the frame, and
none of them needs pyarrow for it. Files are read in pieces, and only the columns and row groups that a query needs. `schema` and `columns` read no data.
Narwhals can wrap a frame if it is installed; see [Narwhals](databases.md#narwhals). Importing Platelet does not import Narwhals.

```python
import platelet as pl

trips = pl.DataFrame({"city": ["Oslo", "Lima"], "km": [3.5, 12.0], "riders": [1, 2]})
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

`explain(analyze=True)` runs the plan and measures it. Each step comes with the time that it took, the rows that it left, and the most memory that the engine had in
use meanwhile, frames that you hold included. Filters and expressions run together with the step after them that needs their rows, so they have no time of their own, and
the rows of a filter are those that this step got: a join may have told the scan to leave out more. A frame inside a join is indented, and its steps aren't part of the join's
time. The result is thrown away.

```
  ms       rows   MiB
      6,001,215        scan_parquet lineitem.parquet: 7 of 16 columns (...)
      5,916,591        filter ("l_shipdate" <= 1998-09-02)
22.9          4  54.5  group_by "l_returnflag", "l_linestatus", -> "l_quantity".sum() as sum_qty, ...
 0.0          4   9.0  sort "l_returnflag", "l_linestatus"  [holds all rows]
 0.1          4   9.0  collect
23.0                   in all
```

## Errors

Mistakes show up at the line that makes them, not when the query runs:

```python
trips.filter(pl.col("riders") > "2")
```

```
platelet.TypeMismatchError: cannot compare Int64 column "riders" with String "2"
  cast one side: pl.col("riders").cast(pl.String)
```

## Memory

A query may need more memory than there is. Files are read in pieces, and what a sort, a join, a group-by or a window has to hold goes to disk when it doesn't fit. The result is the same, and only takes longer. By default a query takes the memory that the machine
or its container has free, and disk only when that runs out. There is nothing to set up. To leave more for others, set a limit:

```python
pl.set_memory_limit(2_000_000_000)  # bytes; None for no limit
try:
    result = trips.sort("km").collect()
except pl.MemoryLimitError:
    ...
```

Queries then begin to write to disk at three quarters of the limit. `MemoryLimitError` means that this wasn't enough: the disk is full, or a single step needs more at one moment. The process goes on after it. With `spill=False` nothing
is ever written, and a query that needs more than the limit always stops with that error.

The files are where temporary files are, or in the folder that you name with `spill="/data/tmp"`. That should be a disk, and a fast one: on many Linux machines `/tmp` is memory, and Platelet then uses `/var/tmp`. They have no names, are gone when
the process ends in any way, and aren't encrypted. They may need several times the size of the input, since that is compressed.

On Windows, data that is in memory already goes to the page file of the system, and only new large blocks go to that folder. So a query can grow as far as memory and page file together allow.
Windows also doesn't let anybody replace a file that another program has open: `write_csv` and the others then raise `PermissionError`, and the old file stays.

A result from `collect()` is in memory too. If it may be large, end with `write_parquet`.

The limit counts what queries work on and every frame that is alive, but not data that a frame shares with NumPy or Arrow. The environment variables
`PLATELET_MEMORY_LIMIT` and `PLATELET_SPILL`, a folder or `off`, set the two too. Memory that a query has freed stays with the process for the next one, and goes back to the system after a second
without a query.

A table held between steps can have at most 4,294,967,294 rows; a query that would need more stops with `UnsupportedError`.

## Differences from Polars

Where Platelet gives another answer than Polars 2.2.0, it is on purpose:

- Integer overflow raises an error, in sums too. Counts are `Int64`.
- Rows come out in the same order whatever the number of threads. Groups are in the order in which they first appear.
- NaN is the largest float everywhere. In Polars `max` skips it.
- Nothing converts to or from text, Booleans or dates without `cast()`.
- A plain string is a column only where columns are selected. In `then("big")` it is text.
- CSV values with leading zeros, such as postcodes, stay text.
- In CSV, a carriage return after a closing quote must be followed by a newline. Polars reads `"x"\r,y`; Platelet refuses it.
- With `skip_rows`, a quote in the middle of a skipped line, as in `Size 12" report`, hides nothing. Polars skips up to the next quote, header and rows included.
- A compressed CSV file, UTF-16 without `encoding=`, a header that isn't UTF-8 and lines that end in a carriage return alone are errors that say what to do.
  Polars decompresses gzip and zstd, and reads the others as garbled tables.
- With `decimal_comma=True`, a number with a dot is never read, whatever its type is said to be.

[tests/divergences.py](../tests/divergences.py) has the whole list with the reasons.

Data contracts (`Contract`, `check`, `split` and `nullable`) are Platelet's own. Polars has nothing like them. Called right on `scan_csv`, they read the declared columns by their types, a value that doesn't fit [rejects its row](contracts.md#csv-files), and columns that the contract doesn't name are read as text.

## Not there yet

- Windows on ARM, Intel Macs and Linux with musl.
- Lists, structs, `Decimal` and `Categorical`. A Parquet file may have such columns as long as the query doesn't touch them. In JSON, lists and objects are read as text.
- Writing JSON, and reading compressed JSON or CSV files by their path. Pass an open file instead, such as `gzip.open(path)`.
- `filter` of an expression outside an aggregate, and `first()` or `last()` of one.
- `over()` inside `over()`, and joins on conditions other than equality.
- Files in cloud storage (fetch the bytes and pass those), and Parquet files with brotli compression (reading works, writing doesn't).
- `Series`, SQL and Python functions on rows aren't planned.
