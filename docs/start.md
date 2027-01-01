# Getting started

Platelet is a DataFrame library for Python with the core of the Polars API, under the same names. It is alpha.

## Install

```sh
uv add platelet        # or: pip install platelet
```

It needs Python 3.10 or later, on:

- macOS 15 or later on Apple silicon.
- Linux with glibc 2.28 or later, on x86-64 (x86-64-v3: Intel Haswell, AMD Excavator or newer) and arm64 (ARMv8.2 with dot product). There is no build for musl, as in Alpine.
- Windows 10 or later on x86-64 (x86-64-v3, as on Linux).

It has no dependencies.

## A first query

```python
import platelet as pl

trips = pl.DataFrame({
    "city": ["Oslo", "Lima", "Oslo", "Rome"],
    "km": [3.5, 12.0, 8.1, None],
})

(
    trips.filter(pl.col("km") > 3)
    .group_by("city")
    .agg(pl.len().alias("trips"), pl.col("km").sum())
    .sort("km", descending=True)
    .collect()
)
```

```
platelet.DataFrame: 2 rows x 3 columns
city    trips       km
String  Int64  Float64
------  -----  -------
Lima        1     12.0
Oslo        2     11.6
```

## Frames are plans

There is one kind of frame. A method such as `filter` or `select` checks names and types at once, and returns a new frame. It does no work yet.

```python
long = trips.filter(pl.col("km") > 5).select("city", "km")
long
```

```
platelet.DataFrame, not collected
  city: String
  km: Float64
plan:
  frame: all 2 columns
  filter ("km" > 5)
  select "city", "km"
```

The query runs when the data is needed: by `collect()`, by `rows()`, `to_dict()` or `to_dicts()`, by `height` or `shape`, by writing a file, or by a library that reads Arrow streams.
`collect()` returns a frame that holds its data.

## Read files

`scan_parquet`, `scan_csv`, [`scan_ndjson` and `scan_json`](#json) take:

- a path,
- a path with wildcards, such as `"logs/**/*.parquet"`,
- a folder of Parquet files,
- the bytes of a file (`bytes`, `bytearray` or `memoryview`),
- an open file,
- or a list of these.

`read_parquet`, `read_csv`, `read_ndjson` and `read_json` are the same functions. All are lazy: they read the Parquet footers or samples of a text file for the schema, and then only the columns and row groups that the query needs.

If `scan_csv` would guess a type wrong, give it: `pl.scan_csv("a.csv", schema_overrides={"zip": pl.String})`. For files that aren't written as expected, see [messy CSV files](#messy-csv-files).

Many files are read one after another as one table. Their columns must be the same, unless you [say otherwise](#files-whose-columns-differ). Paths that a wildcard matches are sorted by name.

```python
trips.filter(pl.col("city") == "Oslo").write_parquet("day-01.parquet")
trips.filter(pl.col("city") != "Oslo").write_parquet("day-02.parquet")

pl.scan_parquet("day-*.parquet").select("city", "km").collect()
```

```
platelet.DataFrame: 4 rows x 2 columns
city         km
String  Float64
------  -------
Oslo        3.5
Oslo        8.1
Lima       12.0
Rome       null
```

Bytes are read where they are, without a copy. Use this for data that you fetched yourself. Platelet has no network access, so `s3://` and `https://` paths don't work:

```python
pl.scan_parquet("s3://bucket/day-01.parquet")
```

```
platelet.UnsupportedError: scan_parquet reads files of this machine, not 's3://bucket/day-01.parquet'
  fetch the file first, and pass its bytes
```

```python
with open("day-01.parquet", "rb") as file:
    data = file.read()

pl.scan_parquet(data).select(pl.len()).collect().item()
```

```
2
```

### Messy CSV files

`scan_csv` has Polars' options for the files that people and programs write:

<!-- the files that the next block reads -->
```python
import gzip

open("export.csv", "wb").write("name,price\nCafé,3.5\n".encode("cp1252"))
open("preise.csv", "wb").write("Stück;Preis\n3;1,50\n".encode("cp1252"))
open("report.csv", "w").write("Sales 2026\nprinted on Monday\n\ncity,total\nOslo,4\n")
open("pipes.csv", "w").write('part,size\nA,5" long\n')
gzip.open("log.csv.gz", "wt").write("id\n1\n")
```

```python
pl.scan_csv("export.csv", encoding="cp1252")                              # from Excel on Windows
pl.scan_csv("preise.csv", separator=";", decimal_comma=True, encoding="cp1252")  # a European file: 1,50
pl.scan_csv("report.csv", skip_rows=3)                                    # a title above the header
pl.scan_csv("pipes.csv", quote_char=None)                                 # quotes are text, as in inch marks
pl.scan_csv(gzip.open("log.csv.gz"))                                      # compressed
```

`truncate_ragged_lines=True` drops the extra fields of rows that have too many. An `encoding` other than `"utf8"` decodes the whole file into memory when it is scanned.

### Files whose columns differ

Files that are written over months gain a column, or a count becomes a decimal number. By default that is an error, and it names the files. `schema_diff` lists everything that differs:

```python
pl.DataFrame({"city": ["Oslo"], "km": [7]}).write_parquet("log-1.parquet")
pl.DataFrame({"city": ["Lima"], "km": [2.5], "driver": ["Ana"]}).write_parquet("log-2.parquet")

pl.schema_diff("log-*.parquet")
```

```
platelet.DataFrame: 4 rows x 5 columns
column  type     union_type  count  files
String  String   String      Int64  String
------  -------  ----------  -----  -------------
km      Int64    Float64         1  log-1.parquet
km      Float64  Float64         1  log-2.parquet
driver  null     String          1  log-1.parquet
driver  String   String          1  log-2.parquet
```

`union_by_name=True` reads such files as one table. A column that a file lacks is null there, and numbers of several types get one that holds them all:

```python
pl.scan_parquet("log-*.parquet", union_by_name=True).collect()
```

```
platelet.DataFrame: 2 rows x 3 columns
city         km  driver
String  Float64  String
------  -------  ------
Oslo        7.0  null
Lima        2.5  Ana
```

`scan_csv` has it too. In Parquet files, types that nothing holds stay an error, such as text in one file and numbers in another. CSV columns become text then.

### JSON

`scan_ndjson` reads files with an object on each line, such as logs and exports. `scan_json` reads a file that is one array of objects, as APIs return it, or a single object.

```python
with open("events.ndjson", "w") as f:
    f.write('{"id": 1, "city": "Oslo", "km": 7, "tags": ["night", "rain"]}\n')
    f.write('{"id": 2, "city": "Lima", "km": 2.5, "driver": {"name": "Ana"}}\n')

pl.scan_ndjson("events.ndjson").collect()
```

```
platelet.DataFrame: 2 rows x 5 columns
   id  city         km  tags               driver
Int64  String  Float64  String             String
-----  ------  -------  -----------------  ---------------
    1  Oslo        7.0  ["night", "rain"]  null
    2  Lima        2.5  null               {"name": "Ana"}
```

Each key is a column. A row without the key is null there, so files with different keys can be read together. There are no nested types yet: an object or a list is text, as it is in the file, and so is a column that mixes types.

The columns come from samples of each file. If a later row has a key or a type that they didn't show, the query stops and says so, instead of leaving data out:

```python
with open("late.ndjson", "w") as f:
    f.write('{"id": 1}\n' * 50_000 + '{"id": 2, "coupon": "MAY"}\n' + '{"id": 3}\n' * 50_000)

pl.scan_ndjson("late.ndjson").collect()
```

```
platelet.ParseError: late.ndjson, line 50001: the key "coupon" is not among the columns, which samples of the file gave
  schema_overrides={"coupon": ..} adds it, and infer_schema_length=None looks at every row
```

`schema_overrides={"coupon": pl.String}` adds the column, and `infer_schema_length=None` looks at every row first. The bytes of a response work as well: `pl.scan_json(response.read())`.

### Folders that name columns

Large tables often come as folders such as `year=2026/month=1`. Pass the outermost folder, and `year` and `month` are columns. A filter on them leaves out
whole files, which are never opened. `explain()` says how many are left:

```python
import os

for (city,) in trips.select("city").unique().rows():
    os.makedirs(f"trips/city={city}")
    trips.filter(pl.col("city") == city).drop("city").write_parquet(f"trips/city={city}/part.parquet")

oslo = pl.scan_parquet("trips").filter(pl.col("city") == "Oslo")
print(oslo.explain())
```

```
scan_parquet trips/city=Lima/part.parquet and 2 more: all 2 columns, 1 of 3 files
filter ("city" == "Oslo")
```

The types come from the names of all folders: `month=01` is a number. `hive_schema` gives others, as in `pl.scan_parquet("stores", hive_schema={"zip": pl.String})`.
For a path with wildcards or a list of files, add `hive_partitioning=True`. Files and folders whose names begin with `_` or `.` are skipped. Other names in the folder have to be Parquet files.

## Write files

`write_parquet` and `write_csv` run the query and write to a path, a piece at a time, so the result can be larger than memory. `sink_parquet` and `sink_csv` are
the same functions.

```python
pl.scan_parquet("day-*.parquet").filter(pl.col("km") > 4).write_csv("long.csv")
pl.read_csv("long.csv").collect()
```

```
platelet.DataFrame: 2 rows x 2 columns
city         km
String  Float64
------  -------
Oslo        8.1
Lima       12.0
```

## Larger than memory

Nothing needs to be set. A query uses the memory that the machine or its container has free. When that runs out, sorts, joins, group-bys and windows write what they hold to a temporary file and go on. The result is the same, bit for bit, and it takes longer, as a disk is slower than memory.

- Files are read in pieces, so filters, new columns and group-bys with few groups never need the whole table.
- A join reads the larger table in pieces, and holds only the smaller one. That works if a key appears once in the smaller table, as an id does in a table of customers.
- End with `write_parquet` or `write_csv` if the result is large too. `collect()` holds all of it.

On a machine that other programs share, [set a limit](reference.md#set_memory_limit) and Platelet stays below it.

## Check data

A contract says what the columns are and which rules rows should follow. `split` reads the data once, and divides good rows and rejected ones into two frames, or into two files.

```python
contract = pl.Contract(
    {"city": pl.String, "km": pl.Float64},
    errors={"km must be positive": pl.col("km") > 0},
)
good, rejected, counts = pl.scan_parquet("day-*.parquet").split(
    contract, good="good.parquet", rejected="rejected.parquet"
)
print(counts)
rejected.select("city", "km", "_errors").collect()
```

```
{'rows': 4, 'good': 3, 'rejected': 1, 'errors': {'city must not be null': 0, 'km must not be null': 1, 'km must be positive': 0}, 'warnings': {}}
platelet.DataFrame: 1 row x 3 columns
city         km  _errors
String  Float64  String
------  -------  -------------------
Rome       null  km must not be null
```

On a CSV file, call `split` right on `scan_csv`. A value that doesn't parse, such as `N/A` in a declared price column, rejects its row. Columns that the contract doesn't name are read as text, so they cannot stop the job. Transform the good rows after `split`.

```python
with open("orders.csv", "w") as f:
    f.write("id,item,price\n1,lamp,9.5\n2,kite,N/A\n")
good, rejected, counts = pl.scan_csv("orders.csv").split(pl.Contract({"id": pl.Int64, "price": pl.Float64}))
print(counts["rejected"], rejected.select("id", "price", "_errors").rows())
print(good.rows())
```

```
1 [('2', 'N/A', 'price must be Float64')]
[(1, 'lamp', 9.5)]
```

<!-- not run: a CI job stops here when any row is rejected -->
```python
if counts["rejected"] > 0: raise SystemExit(f"{counts['rejected']} of {counts['rows']} rejected")
```

[Data contracts](contracts.md) has the rest: warnings, nulls, types, CSV files and counts.

## Get data out

```python
result = trips.group_by("city").len().collect()

print(result.rows())
print(result.to_dict())
print(result.to_dicts()[0])
print(result.shape)
```

```
[('Oslo', 2), ('Lima', 1), ('Rome', 1)]
{'city': ['Oslo', 'Lima', 'Rome'], 'len': [2, 1, 1]}
{'city': 'Oslo', 'len': 2}
(3, 2)
```

`item()` gives a single value, and `to_numpy()` gives a Fortran-order array if NumPy is installed, with a column for each column and NaN for nulls. A frame also speaks the Arrow PyCapsule interface, so pyarrow,
Polars and DuckDB can read it. See [databases](databases.md) and [pandas and scikit-learn](interop.md).

## Errors

Mistakes show up at the line that makes them, not when the query runs.

```python
trips.select("town")
```

```
platelet.ColumnNotFoundError: no column "town"
  columns: city, km
  if the text itself is meant: pl.lit("town")
```

```python
trips.filter(pl.col("city") > 2)
```

```
platelet.TypeMismatchError: cannot compare String column "city" with Int64 2
  cast one side: pl.col("city").cast(pl.Int64)
```

All errors about data or a query are a `pl.PlateletError`. The [API reference](reference.md#errors) lists them.

To get an error in place of a killed process when memory runs out, [set a limit](reference.md#set_memory_limit).

## Where it differs from Polars

- Integer overflow raises an error, in sums too. Counts are `Int64`.
- Rows come out in the same order whatever the number of threads. Groups are in the order in which they first appear.
- NaN is the largest float everywhere.
- Nothing converts to or from text, Booleans or dates without `cast()`.

[API, differences and limits](api.md#differences-from-polars) has more.

## Not there yet

Lists and structs, `Decimal` and cloud storage.
The [full list](api.md#not-there-yet) has the rest.

## Next

- [API reference](reference.md): every function and method.
- [Coding agents](agents.md): what an agent needs to write Platelet code.
- [AWS Lambda](lambda.md): query objects in S3.
- [Data contracts](contracts.md): rules for rows, and what becomes of the rows that break them.
- [Databases](databases.md): DuckDB, `sqlite3`, ADBC and Narwhals.
- [pandas and scikit-learn](interop.md): Arrow in and out, without adding dependencies to Platelet.
