# Platelet

A small, fast DataFrame library for Python. It has the core of the Polars API, and its engine is written in [Blood](https://github.com/anomalyco/blood).

```
uv add platelet        # or: pip install platelet
```

**Alpha.** Python 3.10 or later, on:

- macOS 15 or later on Apple silicon.
- Linux with glibc 2.28 or later, on x86-64 (x86-64-v3: Intel Haswell, AMD Excavator or newer) and arm64 (ARMv8.2 with dot product). On an older
  processor the import says what is missing. There is no build for musl, as in Alpine.
- Windows 10 or later on x86-64 (x86-64-v3, as on Linux).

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

## How fast

| | | | |
|---|---|--:|--:|
| **15x less memory** | group a 50M-row Parquet file | pandas 3,125 MiB | **Platelet 197 MiB** |
| **10x less memory** | join a 60M-row Parquet file with a small one | Polars 844 MiB | **Platelet 78 MiB** |
| **3x faster** | group 3M rows of an NDJSON file | Polars 162.2 ms | **Platelet 46.6 ms** |
| **36x faster** | sort 10M rows | pandas 1,046.4 ms | **Platelet 28.7 ms** |
| **5x faster** | filter a sorted column in a 10M-row Parquet file | Polars 6.4 ms | **Platelet 1.3 ms** |
| **22x smaller** | download | Polars 46.6 MB | **Platelet 2.1 MB** |

Measured on an Apple M4, where Platelet beats Polars' streaming engine in all 25 queries of the main benchmark, and pandas in all 18 that have a pandas version. The large memory savings are for queries on files: on data
that is in memory already, Platelet takes about as much as Polars, and often more than pandas. [All results, the method and the caveats](https://github.com/treyorr/platelet/blob/main/docs/benchmarks.md)

The 25 queries are scans, filters, group-bys, single joins and sorts on generated data, one or two tables at a time. On 22 analytics queries that join up to
eight tables, with 60 million sales rows in 2.6 GB of Parquet, Platelet takes 0.60 times as long as Polars in the geometric mean, and 0.29 times the memory.
With 6 million rows it takes 0.67 times as long. DuckDB takes 6.5 s for all 22, Polars 5.3 and Platelet 3.2, and pandas runs out of memory in 9 of them with 8 GB. These are the queries of PDS-H, the benchmark that Polars publishes. Taken one at a time on data in memory,
Polars is still faster in 37 of 84 operators, in 17 of them by 10% at most. [Every result is
listed](https://github.com/treyorr/platelet/blob/main/docs/benchmarks.md#22-analytics-queries-on-60-million-sales-rows), losses included.

**On Linux** the lead is smaller. On rented machines with four processors, Platelet takes 0.58 times (arm64) and 0.61 times (x86-64) as long as Polars in those 25 queries, and 0.60 and 0.78 times in the 22 with 60 million rows. Polars is
faster in 2 and 3 of the 25, and on x86-64 also in 1 of the 22, or 10 of them with 6 million rows. [The Linux numbers](https://github.com/treyorr/platelet/blob/main/docs/benchmarks-linux.md)

## What you get

- **Lazy by default.** Files are read in pieces, and only the columns and row groups that a query needs.
- **Parquet, CSV, NDJSON and JSON.** Files whose columns differ are one table with `union_by_name=True`, and `schema_diff` shows what differs. A JSON key that turns up late is an error that says so, not a column that is silently missing. [More](https://github.com/treyorr/platelet/blob/main/docs/start.md#read-files)
- **Errors where you made them.** Types are checked at the line that builds the query, and the message says how to fix it.
- **The same answer every time.** Row order and float sums don't depend on the number of threads.
- **Data contracts.** Say what a table should be, and `split` sends the rows that aren't to a file of their own, with the reasons, in one pass over the data. Call it right on `scan_csv`: `N/A` in a declared price column rejects its row, not the job, and columns the contract doesn't name are read as text. Stop CI with `counts["rejected"]`. [How it works](https://github.com/treyorr/platelet/blob/main/docs/contracts.md)
- **Inspect.** `shape` and `to_dicts()`, and `DataFrame([{"city": "Oslo"}])` from row dicts. pandas 3 and scikit-learn are in the docs.
- **Arrow in and out.** Tables from pyarrow and Polars come in, and any library that reads Arrow streams takes a frame. Narwhals can wrap a frame if Narwhals is installed.
- **Larger than memory.** Queries use the memory that is free. Joins read the larger table in pieces, and sorts, joins, group-bys and windows that don't fit go to disk, with the same result, bit for bit. There is nothing to set up. [More](https://github.com/treyorr/platelet/blob/main/docs/start.md#larger-than-memory)
- **NumPy out.** `to_numpy()` turns 10 million rows of four floats into one Fortran-order array in 7 ms.
- **No dependencies.**

## Not yet

Nested types, `Decimal` and cloud storage.

## More

[Docs](https://platelet.dev/docs/) · [For coding agents](https://platelet.dev/llms.txt) · [API, differences from Polars and limits](https://github.com/treyorr/platelet/blob/main/docs/api.md) · [pandas and scikit-learn](https://github.com/treyorr/platelet/blob/main/docs/interop.md) · [Databases and Narwhals](https://github.com/treyorr/platelet/blob/main/docs/databases.md) · [Benchmarks](https://github.com/treyorr/platelet/blob/main/docs/benchmarks.md) · [Design](https://github.com/treyorr/platelet/blob/main/DESIGN.md) · [Contributing](https://github.com/treyorr/platelet/blob/main/CONTRIBUTING.md) · MIT license
