# Data contracts

A contract says what a table should be: its columns, their types, and rules that every row should follow. `check` marks the rows that break it, and `split` sends them somewhere else.

```python
import platelet as pl

raw = pl.DataFrame({
    "id": [1, 2, 3, None],
    "price": [9.5, -1.0, 20.0, 4.0],
    "discount": [None, None, 25.0, 1.0],
    "units": [1, 2, 5000, 3],
})

orders = pl.Contract(
    {
        "id": pl.Int64,
        "price": pl.Float64,
        "discount": pl.Float64.nullable(),
        "units": pl.Int64,
    },
    errors={
        "price must be positive": pl.col("price") > 0,
        "discount must be below price": pl.col("discount") < pl.col("price"),
    },
    warnings={"units should be under 1000": pl.col("units") < 1000},
)

raw.check(orders).select("id", "_errors", "_warnings").collect()
```

```
platelet.DataFrame: 4 rows x 3 columns
   id  _errors                       _warnings
Int64  String                        String
-----  ----------------------------  --------------------------
    1  null                          null
    2  price must be positive        null
    3  discount must be below price  units should be under 1000
 null  id must not be null           null
```

`check` keeps all rows and adds two columns of text, `_errors` and `_warnings`. A row without problems has null in both. What comes back is a frame like any other: it is lazy, and more steps can follow.

A rule is a condition that good rows meet, written as for `filter`. Its key in the dict is its name, which is what you read in the results, so say what must hold. A row that breaks several rules has their names in one text, with `"; "` in between.

## Good rows here, rejected rows there

```python
good, rejected, counts = raw.split(orders)
rejected
```

```
platelet.DataFrame: 3 rows x 6 columns
   id    price  discount  units  _errors                       _warnings
Int64  Float64   Float64  Int64  String                        String
-----  -------  --------  -----  ----------------------------  --------------------------
    2     -1.0      null      2  price must be positive        null
    3     20.0      25.0   5000  discount must be below price  units should be under 1000
 null      4.0       1.0      3  id must not be null           null
```

Rows with an error are rejected and keep their reasons. All others are good, and have the columns that they came with and no more. Warnings reject nothing.

```python
counts
```

```
{'rows': 4, 'good': 1, 'rejected': 3, 'errors': {'id must not be null': 1, 'price must not be null': 0, 'units must not be null': 0, 'price must be positive': 1, 'discount must be below price': 1}, 'warnings': {'units should be under 1000': 1}}
```

`good` and `rejected` add up to `rows`. A row that breaks two rules counts for both, but is rejected once. Rules that no row breaks are in there with 0.

## Files of any size

Give `split` two paths, and it writes the rows there while it reads, without holding them in memory:

```python
raw.write_parquet("orders.parquet")

good, rejected, counts = pl.scan_parquet("orders.parquet").split(
    orders, good="good.parquet", rejected="rejected.parquet"
)
print(counts["rejected"], "of", counts["rows"])
print(rejected.select("id", "_errors").rows())
```

```
3 of 4
[(2, 'price must be positive'), (3, 'discount must be below price'), (None, 'id must not be null')]
```

The data is read once. The paths end in `.parquet` or `.csv`, both the same, and the two frames that come back read the new files. Both files are always written, even if one has no rows. They replace older files with these names, which stay as they were if the query fails.

A CSV file doesn't hold types. The two frames that `split` returns have the types that were written all the same, but whoever reads the files later guesses them again, so write Parquet for the next job if you can.

## Columns, types and nulls

A column holds no nulls unless its type says `.nullable()`. Any null elsewhere is an error of its own, such as `id must not be null` above, so you don't write rules for that.

If a column is missing or has another type, no row can be right. Then `check` and `split` raise before any data is read, and list everything that is wrong:

```python
raw.drop("units").with_columns(id=pl.col("id").cast(pl.String)).check(orders)
```

```
platelet.ColumnNotFoundError: the frame breaks the contract
  column "units" (Int64) is missing
  column "id" is String, not Int64
```

Columns that the contract doesn't name go through. Nothing is converted: cast first, then check. CSV files are the exception, as their values are text to begin with.

Mistakes in the contract itself, such as a rule about a column that isn't declared, raise on the line that makes it and not in tonight's job.

**A null breaks one rule, not five.** The declaration has already said whether a column may be null. So a rule leaves a row alone where one of the rule's own columns is null, as `discount must be below price` does above for orders without a discount. If a rule is null for any other reason, such as a text that `str.to_date(strict=False)` can't read, the row breaks it. This differs from `filter`, which drops all rows for which a condition is null.

NaN isn't null. It is larger than any other number, so it passes `price > 0`. Add a rule with `~pl.col("price").is_nan()` if there may be any.

## CSV files

A CSV file holds text, and `scan_csv` guesses the types from samples of it. A contract knows better. Call `check` or `split` right on `scan_csv`, and the declared columns are read by their declared types:

```python
with open("prices.csv", "w") as f:
    f.write("id,price\n1,9.5\n2,N/A\n3,-1\n")

prices = pl.Contract(
    {"id": pl.Int64, "price": pl.Float64},
    errors={"price must be positive": pl.col("price") > 0},
)
kept, bad, found = pl.scan_csv("prices.csv").split(prices)
bad.rows()
```

```
[('2', 'N/A', 'price must be Float64', None), ('3', '-1', 'price must be positive', None)]
```

A value that isn't of its column's type rejects its row, under a rule of its own such as `price must be Float64`, which `counts` lists with the others. The row breaks no other rule on account of that value. An empty field and the `null_values` are nulls, as ever.

- The good rows have the declared types, however the sample looked: a price column of whole numbers is still `Float64`.
- The rejected rows have the declared columns as text, exactly as in the file, so the rejected file has the same types for them every day.
- `check` returns all rows in one frame, so there the columns have the declared types, and are null where a value didn't fit.
- A column declared as `pl.String` is read as text: `007` stays `007`.
- Columns that the contract doesn't name are read as text, so a later value that the sample didn't show cannot stop the job. That is so even if `schema_overrides` gives such a column a type: declare it in the contract instead. Before 0.6.0 these columns kept their inferred types. A torn row, a broken quote or text that isn't UTF-8 still stops the file.

The types are read as by [`schema_overrides`](api.md). This works only if nothing stands between `scan_csv` and the contract. Transform the good rows after `split`. After a `filter` or `with_columns`, `check` and `split` judge the types the frame already has: wrong types raise at once, and a later CSV value that doesn't fit those types is a `ParseError`. `schema_overrides` is for a scan that will be transformed before a contract, or that has no contract.

## Recipes

**Stop a job when too much is wrong:**

<!-- not run: the example above has rejected rows -->
```python
if counts["rejected"] > 0: raise SystemExit(f"{counts['rejected']} of {counts['rows']} rejected")
```

```python
if counts["rejected"] > 0.8 * counts["rows"]:
    raise SystemExit("too many bad orders")
```

**Only count, and keep no rows.** This is quick, since it reads only what the rules need:

```python
raw.check(orders).group_by("_errors", "_warnings").len().rows()
```

```
[(None, None, 1), ('price must be positive', None, 1), ('discount must be below price', 'units should be under 1000', 1), ('id must not be null', None, 1)]
```

Group by a day or a source as well, and you see where the trouble began.

**Fix rejected rows and run them again.** Drop the reasons first:

```python
fixed = rejected.drop("_errors", "_warnings").with_columns(price=pl.col("price").abs())
fixed.split(orders).good.rows()
```

```
[(2, 1.0, None, 2)]
```

**Unique keys.** Window functions and aggregates work in rules:

```python
payments = pl.DataFrame({"id": [1, 1, 2], "paid": [5.0, 5.0, 7.0]})
once = pl.Contract({"id": pl.Int64}, errors={"id must be unique": pl.len().over("id") == 1})
payments.split(once).rejected.rows()
```

```
[(1, 5.0, 'id must be unique', None), (1, 5.0, 'id must be unique', None)]
```

Such rules hold all rows in memory. Rules about single rows don't.

**Build on another contract.** `columns`, `errors` and `warnings` are dicts that can only be read:

```python
paid_orders = pl.Contract(
    {**orders.columns, "paid": pl.Boolean},
    errors={**orders.errors, "must be paid": pl.col("paid")},
    warnings=orders.warnings,
)
```

**Other names for the two columns:** `pl.Contract(..., reasons=("why", "beware"))`. You need this to check a frame that already has `_errors`.

## What it costs

A contract runs in the same pass over the data as the rest of the query. It is measured here against `filter` with the same four rules, which only keeps the good rows. The table has 6 million rows of generated sales data (`lineitem` of the PDS-H benchmark), of which 240,000 break a rule. The contract declares all 16 columns, and none of them may be null.

| | `filter` | with the contract | ratio |
|---|--:|--:|--:|
| `check`, then `collect` | 79 ms | 91 ms | 1.15 |
| `split` in memory | 79 ms | 105 ms | 1.33 |
| `split` into two Parquet files | 267 ms | 302 ms | 1.13 |
| `split` into two CSV files, 5 columns | 59 ms | 77 ms | 1.31 |
| Count the rows for each set of reasons | 9 ms | 28 ms | 3.0 |

The last line reads no more than the columns of the rules. `filter` is quicker there mainly because it tests text once per distinct value, and a contract once per row.

A column that may not be null costs next to nothing if a Parquet file's statistics say that it has no nulls: if nothing else needs the column, it isn't even read.

Measured on an Apple M4 with 10 threads, writing files to memory instead of a disk (`bench/check.py`).
