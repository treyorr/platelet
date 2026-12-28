# platelet

A small, fast DataFrame library for Python. It has the core of the Polars API, and its engine is written in [Blood](https://github.com/anomalyco/blood).

```
uv add platelet        # or: pip install platelet
```

**Alpha.** Python 3.10 or later, on:

- macOS 15 or later on Apple silicon.
- Linux with glibc 2.28 or later, on x86-64 (x86-64-v3: Intel Haswell, AMD Excavator or newer) and arm64 (ARMv8.2 with dot product). On an older
  processor the import says what is missing. There is no build for musl, as in Alpine.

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
| **15x less memory** | group a 50M-row Parquet file | pandas 3,125 MiB | **platelet 197 MiB** |
| **36x faster** | sort 10M rows | pandas 1,046.4 ms | **platelet 28.7 ms** |
| **5x faster** | filter a sorted column in a 10M-row Parquet file | Polars 6.4 ms | **platelet 1.3 ms** |
| **22x smaller** | download | Polars 46.6 MB | **platelet 2.1 MB** |

It beats Polars' streaming engine in all 25 queries, and pandas in all 18 that have a pandas version. The large memory savings are for queries on files: on data
that is in memory already, platelet takes about as much as Polars, and often more than pandas. Measured on an Apple M4. [All results, the method and the caveats](https://github.com/treyorr/platelet/blob/main/docs/benchmarks.md)

The 25 queries are scans, filters, group-bys, single joins and sorts on generated data, one or two tables at a time, on one Apple M4. In the 22 queries
of PDS-H, which join up to eight tables, platelet takes 0.60 times as long as Polars on 2.6 GB of Parquet, in the geometric mean, and 0.29 times the memory. On
0.25 GB it takes 0.67 times as long. Taken one at a time on data in memory, Polars is still faster in 38 of 84 operators, in 17 of them by 10% at most. [Every result is
listed](https://github.com/treyorr/platelet/blob/main/docs/benchmarks.md#pds-h-queries-that-join-many-tables), losses included.

## What you get

- **Lazy by default.** Files are read in pieces, and only the columns and row groups that a query needs.
- **Errors where you made them.** Types are checked at the line that builds the query, and the message says how to fix it.
- **The same answer every time.** Row order and float sums don't depend on the number of threads.
- **Data contracts.** Say what a table should be, and `split` sends the rows that aren't to a file of their own, with the reasons, in one pass over the data. [How it works](https://github.com/treyorr/platelet/blob/main/docs/contracts.md)
- **Arrow in and out.** Tables from pyarrow and Polars come in, and any library that reads Arrow streams takes a frame.
- **Larger than memory.** Sorts, joins, group-bys and windows that don't fit go to disk, and give the same result, bit for bit.
- **No dependencies.**

## Not yet

Microsoft Windows, nested types and cloud storage.

## More

[Docs](https://platelet.dev/docs/) · [For coding agents](https://platelet.dev/llms.txt) · [API, differences from Polars and limits](https://github.com/treyorr/platelet/blob/main/docs/api.md) · [Benchmarks](https://github.com/treyorr/platelet/blob/main/docs/benchmarks.md) · [Design](https://github.com/treyorr/platelet/blob/main/DESIGN.md) · [Contributing](https://github.com/treyorr/platelet/blob/main/CONTRIBUTING.md) · MIT license
