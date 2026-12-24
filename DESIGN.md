# platelet design

platelet is a DataFrame library for Python with its engine written in Blood. It targets the analytical
core of Polars (scan, filter, project, group, join, sort) with one kind of frame, no silent wrong
numbers, and a wheel small enough that importing it costs nothing.

This file records decisions and the reasons for them. Numbers were measured on an Apple M4 against
Polars 2.2.0 unless stated otherwise.

## 1. What we claim, and what we don't

Polars 2.x fixed most of what people disliked in 1.x: lazy `collect()` streams by default, large sorts,
group-bys and joins spill to disk, and misspelt columns get a suggestion. We don't claim any of those as
wins, and every speed comparison is against `collect(engine="streaming")` with all threads.

What is still open in Polars 2.2.0, and what we do instead:

| Polars 2.2.0 | platelet |
|---|---|
| Eager and lazy frames are two APIs on two engines. The eager one used 11x the memory on the same Parquet query | One `DataFrame`. It is always a plan, and there is one engine |
| `Int32`, `UInt32` and `Int64` sums wrap; `pl.len() - 1` on an empty frame is 4294967295 | Integer sums are 64-bit; integer overflow raises; counts are `Int64` |
| Join and group-by order changes with the engine, and group-by order between runs | Same input, same output order, for any thread count |
| `.dt.year()` on a String passes `collect_schema()`; errors surface at `collect()` with the wrong step marked | Every method type-checks when it is called, so the traceback points at the user's line |
| `then("big")` looks for a column called `big` | A bare string is a column only where columns are selected; elsewhere it is a value |
| `max` skips NaN although NaN compares greater than infinity | NaN is the largest float, everywhere |
| `median()` and `quantile(0.5)` disagree | Both interpolate linearly |
| Some aggregations silently leave the streaming engine | `explain()` prints the plan that runs, and marks steps that hold all rows |
| 46.6 MB download, 163 MB installed, about 81 ms to import | Targets: under 5 MB, under 15 ms |

## 2. The Python surface

About 60 names. One spelling each, using the Polars name where Polars has one.

**Frames.** `pl.DataFrame` is the only frame class. Methods return a new frame and check names and types
at once. Work happens on `collect()`, and when data leaves the library: `to_dict`, `rows`, `item`,
`to_numpy`, `len()`, `__arrow_c_stream__`, `write_*`. `collect()` returns a `DataFrame` that holds its
data. `repr` never runs a query: it shows data for a collected frame, and the schema and plan otherwise.

```
select  with_columns  filter  group_by(...).agg  join  sort  unique  head  tail  slice
drop  rename  collect  explain  schema  columns  to_dict  rows  item  to_numpy
write_parquet  write_csv
```

**Input.** `read_parquet`, `read_csv`, `from_arrow` (any object with an Arrow PyCapsule method) and
`DataFrame(dict)`. `read_*` is lazy: it reads the footer or a CSV sample for the schema, and pushes
projections, filters and limits into the scan. `scan_parquet` and `scan_csv` are the same functions
under their Polars names, so Polars lazy code runs unchanged. `lazy()` returns the frame itself.

**Expressions.** `col lit when len concat coalesce`, operators `+ - * / // % == != < <= > >= & | ~`, and:

```
alias cast  sum mean min max count len n_unique std var median quantile first last
is_null is_not_null is_nan is_in is_between fill_null fill_nan abs round clip
over shift cum_sum rank
str: contains starts_with ends_with replace slice to_lowercase to_uppercase strip_chars len_chars to_date
dt:  year month day hour weekday truncate
```

**Types.** `Boolean Int8-64 UInt8-64 Float32 Float64 String Date Datetime(us) Duration(us)`. Nested types,
Decimal and Categorical come later, and a Parquet file may contain them as long as the query doesn't
touch them.

**Left out on purpose:** a public `Series`, `map_elements`, SQL, `engine=`, optimizer flags,
`maintain_order`, and method forms of operators.

## 3. Semantics

Where a rule isn't listed here, Polars 2.2.0 decides, and `tests/test_parity.py` checks it. The deliberate
differences are listed once in `tests/divergences.py`; a difference that isn't in that list is a bug.

**Missing values.** Null is the only missing value. NaN is an ordinary float: equal to itself, greater
than every other float, and never skipped. So `max` agrees with the last row of a sort. `fill_nan(None)`
turns NaN into null.

**Types are strict.**
- Integers of different widths widen to the smallest type that holds both. `UInt64` with a signed type
  raises, because no type here holds both.
- An integer with a float gives `Float64`, or `Float32` when both sides fit it exactly. Comparing an
  integer with a float is exact, not rounded.
- Nothing converts to or from String, Boolean or temporal types without `cast()`. That covers `when/then`,
  `fill_null`, `concat` and join keys.
- A literal takes the type of the column beside it. A literal that doesn't fit raises.

**Overflow raises.** `+ - *`, `//`, negation and `abs` on integers are checked, and so are `sum` and `cum_sum`. A sum
of any signed type is `Int64` and of any unsigned type `UInt64`. A sum raises only if its total doesn't fit, whatever
the partial sums did, so the answer can't depend on how the work was split. A value that `when/then` doesn't select
can't raise. Integer `//` and `%` by zero give null, and `cast` raises on a value that doesn't fit; both match Polars.

**Counts are `Int64`.** That covers `len`, `count`, `n_unique`, `len_chars`, integer ranks and the sum of a Boolean. A Python
integer on its own (`lit(1)`) is `Int64` too, as it is in `DataFrame({...})`.

**Strings as arguments.** `select`, `with_columns`, `group_by`, `sort`, `unique` and `on=` select columns, so a bare string there
is a column name, keyword arguments included: `select(total="revenue")` renames. Everywhere else it is a value. When
`select` or `with_columns` gets a string that names no column, the error suggests `pl.lit("...")`.

**Edges.**
- `concat` widens types by the rules above. Different names or a different order raise.
- `head`, `tail` and `slice` lengths can't be negative.
- A bare column in `agg` raises: there is no list type to return.
- Timestamps in milliseconds are read as microseconds. Nanoseconds are too if nothing is lost, and raise `CastError` otherwise.
- CSV integers beyond `Int64` are inferred as `UInt64` if they fit, else String.
- `str.contains` and `str.replace` take a regular expression, or plain text with `literal=True`.
- The mean and median of a Date, Datetime or Duration are exact, rounded down to a microsecond.

**Order is part of the result.** Filters and projections keep row order. A join keeps the left frame's order,
then the right's within a match. `group_by` and `unique` keep first-seen order. `sort` is stable. The
planner may drop an order that a later step hides.

**Float sums** may differ in the last bits from Polars' (which aren't stable between its own runs), but
not between runs or thread counts of platelet: morsel boundaries are fixed by the input and partial
sums are combined in input order.

## 4. Errors

An error names the column, the types involved, and a fix:

```
platelet.ColumnNotFoundError: no column "revenu"
  did you mean "revenue"?
  columns: store, date, revenue, units

platelet.TypeMismatchError: cannot compare Int64 column "units" with String "7"
  cast one side: pl.col("units").cast(pl.String)
```

Classes: `PlateletError`, with `ColumnNotFoundError`, `TypeMismatchError`, `DuplicateColumnError`,
`OverflowError`, `CastError`, `ParseError` (file, row and column for CSV; file and column chunk for
Parquet), `UnsupportedError` (something platelet can't do yet, also a `NotImplementedError`) and `EngineError`. The
last one means a bug in platelet and says so. A file that can't be opened raises Python's own `OSError`.

## 5. Layers

```
src/platelet/     Python: DataFrame, Expr, errors. Builds plans as bytes; holds no query logic
csrc/_engine.c    CPython stable ABI: capsules, exceptions, GIL release
csrc/shim.c       the few things Blood can't express: slice addresses, the Arrow structs and their release calls
engine/ffi        Blood package: exports, handles, the places of a frame's buffers. The only code that may use std.Unsafe
engine/core       Blood package: columns, kernels, Parquet, CSV, planner, executor. No FFI, no unsafe
```

Blood builds to a static library, and clang links it with the two C files into one
`_engine.abi3.so`. There is one wheel per platform (`cp310-abi3`) and it links nothing but libc. We don't
use ctypes, because it is about seven times slower per call and has to import a module to start.

`engine/core` declares no `ffi`, so the compiler refuses unsafe code there. Foreign memory becomes
an ordinary slice in `engine/ffi` before core sees it.

## 6. Memory and ownership

**Layout is Arrow's**, so export hands over pointers: fixed-width values in typed vectors, validity as
least-significant-bit-first `u64` words (absent when there are no nulls), Boolean as bits, strings as 16-byte
Utf8View structs over data buffers. `pkg/arrow` isn't used: it has no C Data Interface and its slices copy.

**Shared at rest, slices in flight.** A frame that Python can see is `Shared<Frame>` over chunks of
`Shared<Column>`, so select, rename and slice of a collected frame copy nothing. Operators never touch
`Shared`: a query borrows its sources as slices for as long as it runs, and works in buffers owned by its
workers.

**Handles.** Python holds `u64` handles with a generation number, so a stale handle is refused rather than
followed. The table has 65,535 slots, so we use one per frame and one per exported batch, never one per column.

**Blood frees an owner after its last use, not at the end of the scope.** An address taken from a buffer is
only valid while something later still uses the buffer.

## 7. Execution

**Plans.** Each Python method appends one step and asks the engine to check it against the input schema.
The answer is the new schema or an error, so checking keeps no state and leaks no handles. `collect()`
sends the whole plan. The optimizer pushes down projections, filters and limits, folds constants, shares
repeated expressions, and drops order that nothing observes.

**Two sizes.** Work is handed out in *morsels* of 65,536 rows from an atomic cursor, which keeps the slower
efficiency cores busy without making the fast ones wait. Inside a morsel, expressions run on *batches* of
4,096 rows into buffers each worker reuses. A Parquet group-by hands out units (below) instead, in batches of up to
16,384 rows that never cross a page, so a batch is either all dictionary codes or all plain values. Reuse matters:
writing 10M fresh rows costs two to three times as much as writing the same rows through a reused buffer.

**Filters** produce bitmaps that combine with `&`. Columns are compacted once, after the last predicate.

**Group-by.** The input is cut into fixed *units* of at most 262,144 rows: large row groups are cut and small ones
joined, so that ten workers finish close together. A unit aggregates into its own small table. If its keys turn out
mostly distinct, judged by how often the first rows repeat a key, the table is given up and the unit's remaining rows
are partitioned by hash. Each partition is then merged into a table sized from its row count. Units are combined in
input order. The choice depends only on the data, so results, float sums included, don't depend on threads.

**First-seen order** needs no sort. Every group remembers its first row. Marking those rows in a bitmap makes
the output position of a group the number of marks before it, and groups inside a partition are already in
ascending order, so the output is filled in parallel, one chunk at a time.

**Join.** Small builds use one shared read-only table, large ones partition both sides. Output is assembled in
probe order. **Sort** normalizes keys to `u64`, splits them into ranges of equal count, and radix-sorts each.

**Out of core.** Scans, filters, projections and low-cardinality aggregates run in memory that doesn't grow with
the input. High-cardinality group-by, join builds and sort hold their data, and `explain()` says so. We
don't spill to disk yet; Polars does.

## 8. Files

**Parquet.** Our own page decoder and footer parser. `pkg/parquet` rejects files with nested columns and drops logical
types, so we don't use it. Snappy, zstd and gzip come from Blood. Dictionary-encoded columns stay codes: a filter is
evaluated once per dictionary entry, and a key is hashed once per entry. The largest code of a batch is checked against
the dictionary before any lookup, so a corrupt code is an error, not a trap. A dictionary is read only when a page needs it, because
writers also leave one in front of columns that turned out plain. Page checksums aren't verified.

**CSV.** `pkg/csv` tokenizes; we own chunking, inference and typed parsing. Values with leading zeros, such as
`01234`, stay String. Inference samples several places in the file.

**Reading.** Files are read into worker buffers rather than mapped. Mapping saved less than 10% of the time in the group-by
benchmarks and added 100 to 190 MiB of peak memory. A mapped file that another process truncates also kills the
Python process.

## 9. Failure

A trap in Blood skips cleanup and leaks whatever is live, and a stack overflow ends the process. So anything a user or
a file can cause is a typed failure (`fails`), never a trap: indexes, types and lengths are checked at the boundary,
and expression depth is limited. A trap that does happen reaches Python as `EngineError`, and is our bug.
