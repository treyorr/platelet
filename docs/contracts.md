# Data contracts

`check` takes the rules that rows should follow. It can mark the rows that break them, put those rows in a file of their own, or only count them. It reads the data once,
and `sink_parquet` and `sink_csv` divide files that are larger than memory.

```python
import platelet as pl

orders = pl.DataFrame({
    "id": [1, 2, 3, None],
    "price": [9.5, -1.0, 20.0, 4.0],
    "units": [1, 2, 5000, 3],
})

checked = orders.check(
    errors={
        "has an id": pl.col("id").is_not_null(),
        "price is positive": pl.col("price") > 0,
    },
    warnings={"units look right": pl.col("units") < 1000},
)
checked.annotate().collect()
```

```
platelet.DataFrame: 4 rows x 5 columns
   id    price  units  _errors            _warnings
Int64  Float64  Int64  String             String
-----  -------  -----  -----------------  ----------------
    1      9.5      1  null               null
    2     -1.0      2  price is positive  null
    3     20.0   5000  null               units look right
 null      4.0      3  has an id          null
```

A rule is a condition that good rows meet, written like one for `filter`. Nothing has run until a method of the result needs the data:

| | |
|---|---|
| `annotate()` | all rows, with the reasons in `_errors` and `_warnings`. A frame like any other, so more steps can follow |
| `split()` | the good rows, the rejected ones, and the summary |
| `sink_parquet(good, rejected)`, `sink_csv(good, rejected)` | the same into two files. Returns the summary |
| `summary()` | only counts |

`split`, `summary` and the sinks run the query once per call.

## Errors and warnings

A row that breaks a rule in `errors` is rejected. One that only breaks rules in `warnings` stays with the good rows, and is counted.

```python
good, rejected, summary = checked.split()
rejected
```

```
platelet.DataFrame: 2 rows x 5 columns
   id    price  units  _errors            _warnings
Int64  Float64  Int64  String             String
-----  -------  -----  -----------------  ---------
    2     -1.0      2  price is positive  null
 null      4.0      3  has an id          null
```

Good rows have the columns that they came with and no others. If you want to keep the reasons for warnings, use `annotate()`.

```python
summary
```

```
{'rows': 4, 'passed': 1, 'warned': 1, 'failed': 2, 'errors': {'has an id': 1, 'price is positive': 1}, 'warnings': {'units look right': 1}}
```

`passed`, `warned` and `failed` add up to `rows`. A row that breaks two rules counts for both of them, but only once in `failed`.

## Files

```python
orders.write_parquet("orders.parquet")

summary = (
    pl.scan_parquet("orders*.parquet")
    .check([pl.col("price") > 0, pl.col("id").is_not_null()])
    .sink_parquet("good.parquet", "rejected.parquet")
)
print(summary["failed"], "of", summary["rows"])
print(pl.scan_parquet("rejected.parquet").select("price", "_errors").rows())
```

```
2 of 4
[(-1.0, "col('price') > 0"), (4.0, "col('id').is_not_null()")]
```

Both files are always written, even if one has no rows. If the query fails, neither is, and older files under these names stay as they were.

To stop a job when too much is wrong, look at the summary:

```python
if summary["failed"] > 0.6 * summary["rows"]:
    raise SystemExit("too many bad rows")
```

## Nulls

A rule that is null for a row isn't broken, as with `CHECK` in SQL: a price that is missing isn't known to be negative. Where a value has to be there, say so in a rule of its own, with
`is_not_null()`. This is the other way round from `filter`, which drops such rows.

## Names

The keys of a dict name the rules. In a list, a rule is called what `alias()` says, or else as it is written, such as `col('price') > 0`. No two rules can have the same name.
A row that breaks several rules has their names in one text, with `"; "` in between, in the order of the rules.

`errors_column` and `warnings_column` give the two columns other names.

## Rules about many rows

Aggregates and windows work as they do in `with_columns`, for example to find keys that occur twice:

```python
payments = pl.DataFrame({"id": [1, 1, 2], "paid": [5.0, 5.0, 7.0]})
payments.check({"id is unique": pl.len().over("id") == 1}).annotate().rows()
```

```
[(1, 5.0, 'id is unique', None), (1, 5.0, 'id is unique', None), (2, 7.0, None, None)]
```

They need all rows in memory, so a file that is larger than memory can only have rules about single rows. `annotate().explain()` says which steps hold all rows.

## Types, and rules to use again

`schema` lists columns that have to be there, with their types. It is compared when `check` is called, before any data is read, and the error lists everything that is wrong. Other columns may be there too.

```python
orders.check(schema={"id": pl.Int64, "price": pl.Int64, "day": pl.Date})
```

```
platelet.ColumnNotFoundError: the frame doesn't have the schema that it should have
  column "day" (Date) is missing
  column "price" is Float64, not Int64
```

There is no class for a contract, because arguments in a dict are enough:

```python
ORDERS = {
    "schema": {"id": pl.Int64, "price": pl.Float64},
    "errors": {"has an id": pl.col("id").is_not_null(), "price is positive": pl.col("price") > 0},
}
orders.check(**ORDERS).summary()["failed"]
```

```
2
```

## What it costs

Four rules on the 6 million rows of `lineitem` (PDS-H, scale factor 1, one Parquet file), with 4% of the rows rejected, against a plain `filter` by the same conditions, which only keeps the good rows.
Medians of five runs on an Apple M4:

| | filter | check | |
|---|--:|--:|--:|
| into frames, `split()` | 77.6 ms | 104.2 ms | 1.34x |
| marked, `annotate().collect()` | 77.6 ms | 91.7 ms | 1.18x |
| into Parquet files | 275.6 ms | 301.6 ms | 1.09x |
| into CSV files, five columns | 136.3 ms | 150.4 ms | 1.10x |
| only counted, `summary()` | 8.7 ms | 24.9 ms | 2.85x |

A filter stops looking at a row as soon as one condition fails, and at whole row groups if their statistics rule them out. A check has to try every rule on every row, and that is nearly all of what `summary()` does.

With 60 million rows (1.8 GB of Parquet), `sink_parquet` took 1.0 GB of memory for two files, against 0.8 GB for the filter and its one file, and `summary()` took 0.23 seconds and 74 MB.
[bench/check.py](../bench/check.py) measures the times.
