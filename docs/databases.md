# Databases

Platelet has no SQL and no database connectors. Data moves through [the Arrow PyCapsule interface](https://arrow.apache.org/docs/format/CDataInterface/PyCapsuleInterface.html),
or as Python values from an ordinary driver.

## DuckDB

DuckDB can read a Platelet frame like a table. A frame in a local variable is found by its name. Neither side needs pyarrow.

```python
import duckdb
import platelet as pl

sales = pl.DataFrame({
    "store": ["north", "south", "north"],
    "units": [3, 5, 4],
})

duckdb.sql("""
    select store, sum(units)::bigint as units
    from sales
    group by store
    order by store
""").fetchall()
```

```
[('north', 7), ('south', 5)]
```

`register` gives a frame a name on a connection:

```python
con = duckdb.connect()
con.register("big_sales", sales.filter(pl.col("units") > 3))

con.sql("select store, units from big_sales order by units").fetchall()
```

```
[('north', 4), ('south', 5)]
```

A lazy frame runs when DuckDB reads it. The data passes as Arrow: Platelet hands over its memory without a copy.

`pl.from_arrow` takes a DuckDB relation:

```python
totals = pl.from_arrow(con.sql("""
    select store, sum(units)::bigint as units
    from sales
    group by store
    order by store
"""))

totals.filter(pl.col("units") > 5).collect()
```

```
platelet.DataFrame: 1 row x 2 columns
store   units
String  Int64
------  -----
north       7
```

The `::bigint` cast matters. DuckDB's `sum` of integers is a `HUGEINT`, which arrives as a `Decimal`, and Platelet has no `Decimal` yet. Cast other decimal
columns to `double` or `bigint` in the query too.

## sqlite3 and other DB-API drivers

A DB-API cursor gives column names in `description` and rows from `fetchall()`. Turn the rows into columns.

```python
import sqlite3

db = sqlite3.connect(":memory:")
db.execute("create table items (name text, price real)")
db.executemany(
    "insert into items values (?, ?)",
    [("tea", 4.5), ("coffee", 7.0)],
)

cursor = db.execute("select name, price from items order by name")
names = [column[0] for column in cursor.description]
rows = cursor.fetchall()

columns = {name: [row[i] for row in rows] for i, name in enumerate(names)}
pl.DataFrame(columns)
```

```
platelet.DataFrame: 2 rows x 2 columns
name      price
String  Float64
------  -------
coffee      7.0
tea         4.5
```

Platelet infers each type from the values. A column with no values has nothing to infer from, so a query that can return no rows, or only nulls,
needs a `schema`:

```python
cursor = db.execute("select name, price from items where price > 100")
rows = cursor.fetchall()

pl.DataFrame(
    {name: [row[i] for row in rows] for i, name in enumerate(names)},
    schema={"name": pl.String, "price": pl.Float64},
)
```

```
platelet.DataFrame: 0 rows x 2 columns
name      price
String  Float64
------  -------
```

To write a frame, pass its rows to `executemany`:

```python
cheap = pl.DataFrame({"name": ["water"], "price": [1.0]})
db.executemany("insert into items values (?, ?)", cheap.rows())

db.execute("select count(*) from items").fetchone()
```

```
(3,)
```

## ADBC

[ADBC](https://arrow.apache.org/adbc/) drivers move Arrow data, so no Python object is made for each value. A cursor's `fetch_arrow()` hands
a result to `pl.from_arrow`, and `adbc_ingest` takes a frame.

This example needs `adbc-driver-sqlite` and `adbc-driver-manager`. It was checked with version 1.13.0 and without pyarrow. It is not part of Platelet's tests.

<!-- not run: needs adbc-driver-sqlite and adbc-driver-manager -->
```python
import adbc_driver_sqlite.dbapi
import platelet as pl

items = pl.DataFrame({"name": ["tea", "coffee"], "price": [4.5, 7.0]})

with adbc_driver_sqlite.dbapi.connect() as connection:
    with connection.cursor() as cursor:
        cursor.adbc_ingest("items", items, mode="create")
        cursor.execute("select * from items where price > 5")
        dear = pl.from_arrow(cursor.fetch_arrow())
```

For other databases, see the list of drivers in the ADBC documentation.

## Other Arrow libraries

`pl.from_arrow` takes anything with the method `__arrow_c_stream__`, such as a table of pyarrow or a Polars frame. A pandas 2.2 or later
frame has it too, and needs pyarrow for it.

The other way round, `pyarrow.table(frame)` and `polars.DataFrame(frame)` read a Platelet frame. pandas 3 and scikit-learn are in [pandas and scikit-learn](interop.md).

## Narwhals

Narwhals can wrap a Platelet frame. Platelet does not depend on Narwhals, and importing Platelet does not import it. `uv add "platelet[narwhals]"` installs Narwhals 2.28 or later and PyArrow, which `collect()` needs since it returns a PyArrow table. `collect(backend="pandas")` needs pandas and PyArrow, and `collect(backend="polars")` only Polars. Then:

```python
import narwhals as nw
import platelet as pl

sales = pl.DataFrame({"store": ["north", "south", "north"], "units": [3, 5, 4]})
print(
    nw.from_native(sales)
    .group_by("store")
    .agg(nw.col("units").sum())
    .sort("store")
    .collect()
    .to_dict(as_series=False)
)
```

```
{'store': ['north', 'south'], 'units': [7, 5]}
```

The wrapper is lazy, as a Platelet frame is. `collect()` runs the query and returns a Narwhals DataFrame of Arrow. `nw.to_native` of the lazy wrapper is the Platelet frame again. `nw.scan_parquet(path, backend="narwhals-platelet")` uses the plugin by name.

The plugin has the common part of Narwhals: `select`, `filter`, `with_columns`, `sort`, `unique`, `join`, `group_by`, `unpivot`, `concat`, and most arithmetic, text, date and window expressions. Among what it lacks are selectors, `with_row_index`, `top_k`, `join_asof`, `concat_str` and `**`. Those raise an error when the query is built.
