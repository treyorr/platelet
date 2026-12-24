# platelet

A small, fast DataFrame library for Python. It has the core of the Polars API, and its engine is written in [Blood](https://github.com/anomalyco/blood).

```
uv add platelet        # or: pip install platelet
```

**Alpha.** macOS 15 or later on Apple silicon, Python 3.10 or later.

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
| **15x less memory** | group a 50M-row Parquet file | pandas 3,132 MiB | **platelet 197 MiB** |
| **25x faster** | sort 10M rows | pandas 1,067.5 ms | **platelet 41.9 ms** |
| **4x faster** | filter a sorted column in a 10M-row Parquet file | Polars 6.4 ms | **platelet 1.5 ms** |
| **23x smaller** | download | Polars 46.6 MB | **platelet 2.0 MB** |

It beats Polars' streaming engine in 23 of 25 queries, and pandas in all 18 that have a pandas version. The memory savings are for queries on files: on data
that is in memory already, platelet often takes more than the others. Measured on an Apple M4. [All results, the method and the caveats](https://github.com/treyorr/platelet/blob/main/docs/benchmarks.md)

## What you get

- **Lazy by default.** Files are read in pieces, and only the columns and row groups that a query needs.
- **Errors where you made them.** Types are checked at the line that builds the query, and the message says how to fix it.
- **The same answer every time.** Row order and float sums don't depend on the number of threads.
- **Arrow in and out.** Tables from pyarrow and Polars come in, and any library that reads Arrow streams takes a frame.
- **No dependencies.**

## Not yet

Linux, Windows, nested types, cloud storage and spilling to disk. Joins, sorts and large group-bys must fit in memory; use Polars when they don't.

## More

[API, differences from Polars and limits](https://github.com/treyorr/platelet/blob/main/docs/api.md) · [Benchmarks](https://github.com/treyorr/platelet/blob/main/docs/benchmarks.md) · [Design](https://github.com/treyorr/platelet/blob/main/DESIGN.md) · [Contributing](https://github.com/treyorr/platelet/blob/main/CONTRIBUTING.md) · MIT license
