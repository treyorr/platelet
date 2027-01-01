# Coding agents

Platelet has the core of the Polars API, but not all of it, so an agent that writes Polars from memory gets some calls wrong. This page is what it needs to know.

Point your agent at [llms.txt](https://platelet.dev/llms.txt), which holds the rules below and links to every page. [llms-full.txt](https://platelet.dev/llms-full.txt) has all the docs in one file. Each page of these docs is also there as Markdown, at its address with `.md`, such as [docs/api.md](https://platelet.dev/docs/api.md).

## Install

```sh
uv add platelet        # or: pip install platelet
```

It needs Python 3.10 or later, on macOS 15 or later with Apple silicon, on Linux with glibc 2.28 or later (x86-64-v3 or arm64), or on Windows 10 or later (x86-64-v3). There is no build for Windows on ARM, Intel Macs or Alpine. Platelet has no dependencies, and needs neither pyarrow nor NumPy.

## A typical query

Build one chain, and end it with `collect()` or with a write. Name results with keywords or `alias()`.

```python
import platelet as pl

pl.DataFrame({
    "store": ["north", "south", "north", "south"],
    "units": [3, 5, None, 2],
    "price": [4.0, 2.5, 9.0, 10.0],
}).write_parquet("sales.parquet")

(
    pl.scan_parquet("sales.parquet")
    .filter(pl.col("units").is_not_null(), pl.col("price") < 20)
    .with_columns(
        revenue=pl.col("units") * pl.col("price"),
        size=pl.when(pl.col("units") >= 3).then("big").otherwise("small"),
    )
    .group_by("store")
    .agg(
        pl.len().alias("sales"),
        pl.col("revenue").sum(),
        big=pl.col("units").filter(pl.col("size") == "big").sum(),
    )
    .sort("revenue", descending=True)
    .collect()
)
```

```
platelet.DataFrame: 2 rows x 4 columns
store   sales  revenue    big
String  Int64  Float64  Int64
------  -----  -------  -----
south       2     32.5      5
north       1     12.0      3
```

A window function gives every row the result of its group:

```python
sales = pl.scan_parquet("sales.parquet")

share = pl.col("price") / pl.col("price").sum().over("store")
sales.select("store", "price", share=share.round(2)).rows()
```

```
[('north', 4.0, 0.31), ('south', 2.5, 0.2), ('north', 9.0, 0.69), ('south', 10.0, 0.8)]
```

Data validation is built in. A contract declares columns and rules, and `split` divides the rows by it:

```python
contract = pl.Contract(
    {"store": pl.String, "units": pl.Int64, "price": pl.Float64},
    errors={"price must be positive": pl.col("price") > 0},
    warnings={"price should be under 9.5": pl.col("price") < 9.5},
)
good, rejected, counts = sales.split(contract)
print(rejected.rows(named=True))
print(counts["rejected"], counts["errors"], counts["warnings"])
```

```
[{'store': 'north', 'units': None, 'price': 9.0, '_errors': 'units must not be null', '_warnings': None}]
1 {'store must not be null': 0, 'units must not be null': 1, 'price must not be null': 0, 'price must be positive': 0} {'price should be under 9.5': 1}
```

## Rules

- There is one frame class, `pl.DataFrame`, and it is always lazy. `read_parquet` and `scan_parquet` are the same function, and `lazy()` does nothing.
- Names and types are checked when a method is called. The work happens in `collect()`, `rows()`, `to_dict()`, `to_dicts()`, `item()`, `height`, `shape` and the `write_` methods.
- Call `collect()` once and keep the result if you use it more than once. A frame that isn't collected runs its query each time.
- For files, start with `scan_parquet`, `scan_csv`, `scan_ndjson` (an object on each line) or `scan_json` (one array) and filter early. Only the columns and row groups that are needed get read. On a CSV that a contract will judge, `split` first, then filter the good rows.
- For folders such as `sales/year=2026/month=1`, scan the outermost one: `pl.scan_parquet("sales")`. `year` and `month` are columns, and a filter on them leaves files out unopened. `explain()` shows how many are read. With wildcards or a list of files, add `hive_partitioning=True`. A key that should stay text, such as `zip=01234`, needs `hive_schema={"zip": pl.String}`.
- Files that are read together need the same columns. If they don't have them, add `union_by_name=True` to `scan_parquet` or `scan_csv`: missing columns are null, and numbers get a type that holds all. There is no `missing_columns` or `extra_columns`. `pl.schema_diff("logs/*.parquet")` shows which files differ, and in what. JSON files need no switch.
- In JSON, lists and objects within a row are `String` columns with JSON text. A `ParseError` about a key that is not among the columns, or a value that isn't of the column's type, means that the samples didn't show it: name it in `schema_overrides`, or pass `infer_schema_length=None`.
- `write_parquet` has no `partition_by`. For each key, filter, drop the key's column, and write `sales/year=2026/part.parquet` yourself, after `os.makedirs`.
- For a result larger than memory, end with `write_parquet` or `write_csv`, without `collect()`. Queries use the memory that is free, and sorts, joins, group-bys and windows that don't fit go to disk by themselves. Don't split a job into chunks by hand. No setting is needed; `pl.set_memory_limit(bytes)` keeps a process below a limit.
- Combine conditions with `&`, `|` and `~`, and put each comparison in parentheses. Or pass several conditions to `filter`.
- Test for nulls with `is_null()` and `is_not_null()`, not with `== None`.
- Text in `select`, `group_by`, `sort` and `pl.coalesce` names a column. In `then`, `otherwise`, `fill_null` and comparisons it is a value.
- Types don't convert by themselves. Write `cast(pl.Float64)` and the like, with a type of Platelet, not with `str` or `int`.
- For NumPy, use `frame.to_numpy()`. It gives a Fortran-order array with a column for each column, so select the numeric ones first. Nulls in numbers become NaN.
- Integers that overflow raise `pl.OverflowError`. Cast to a wider type first.
- Rows keep their order, and groups come out in the order in which they first appear. Sort only if you need another one.
- To validate data, make a `pl.Contract(columns, errors={...}, warnings={...})` once and use it with two methods. `frame.check(contract)` returns all rows, still lazy, with the reasons in `_errors` and `_warnings`. `frame.split(contract)` runs the query and returns `(good, rejected, counts)`. With `good="a.parquet", rejected="b.parquet"` it writes files of any size instead of holding the rows.
- In a contract, columns hold no nulls unless declared so, as in `pl.Float64.nullable()`. Don't write `is_not_null()` rules. Rules are dicts from a name to a condition that good rows meet, and lists of rules don't work. All columns that rules use must be declared.
- To validate a CSV file, call `split` or `check` right on `pl.scan_csv(path)`, with no step in between. The declared columns are then read by the declared types, and a value that doesn't fit rejects its row. The rejected rows have those columns as text. Columns that the contract doesn't name are read as text. Transform the good rows after `split`. Don't cast with `strict=False` first.
- `check` doesn't raise for bad rows. To stop a job: `if counts["rejected"] > 0: raise SystemExit(...)`. A missing column or a wrong type raises at once.
- Python functions can't run on rows. Use expressions.
- There is no network access. Fetch the file, and pass its bytes to `scan_parquet`.
- An error says how to fix the query. Read the whole message. All errors about data or a query are a `pl.PlateletError`.
- Narwhals can wrap a frame if it is installed; see [Databases](databases.md#narwhals). pandas 3 and scikit-learn are on [pandas and scikit-learn](interop.md).

## What to write instead

These are in Polars but not in Platelet:

| Polars | Platelet |
|---|---|
| `df["a"]`, `pl.Series` | `df.select("a").to_dict()["a"]` |
| `df.iter_rows()` | `df.rows()` |
| `df.width` | `len(df.columns)` |
| `df.collect_schema()`, `df.dtypes` | `df.schema` |
| `df.limit(n)` | `df.head(n)` |
| `df.drop_nulls("a")` | `df.filter(pl.col("a").is_not_null())` |
| `df.collect(engine="streaming")` | `df.collect()` |
| `pl.lit("24.12.2026").str.strptime(pl.Date, "%d.%m.%Y")` | `pl.lit("24.12.2026").str.to_date("%d.%m.%Y")` |
| `pl.col("a", "b")`, `pl.all()` | each column by its name |
| `pl.count()` | `pl.len()` |
| `pl.Utf8` | `pl.String` |
| `df.group_by("a").sum()` | `df.group_by("a").agg(pl.col("b").sum())` |
| `expr.value_counts()` | `df.group_by("a").len()` |
| `expr.pow(2)`, `expr ** 2` | `pl.col("a") * pl.col("a")` |
| `expr.map_elements(f)` | expressions |
| `pl.from_pandas(df)` | `pl.from_arrow(df)` |
| `df.to_pandas()`, `df.to_arrow()` | `pyarrow.table(df).to_pandas()`, `pyarrow.table(df)` |
| `pl.from_dicts(rows)` | `pl.DataFrame(rows)` |

There are also no lists, structs, `Decimal` or `Categorical`, no `pivot` or `explode`, no SQL, and no writing of JSON. If a query needs one of these, use Polars or DuckDB for that step. Both read a Platelet frame as Arrow, as [Databases](databases.md) shows.

If a name isn't in the [API reference](reference.md), it doesn't exist.
