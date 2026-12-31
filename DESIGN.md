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
| 46.6 MB download, 155 MB installed, about 80 ms to import | 2.1 MB, 4.5 MB, 2 to 3 ms |

## 2. The Python surface

About 60 names. One spelling each, using the Polars name where Polars has one. `height`, `shape`, `to_dict`, `to_dicts` and `rows` are the inspect names: `shape` is `(height, columns)`, `to_dicts` is `rows(named=True)`, and the older names stay because they already shipped.

**Frames.** `pl.DataFrame` is the only frame class. `pl.LazyFrame` is another name for it, since code written for Polars has it in annotations. Methods return a new frame and check names and types
at once. Work happens on `collect()`, and when data leaves the library: `to_dict`, `to_dicts`, `rows`, `item`,
`to_numpy` (Fortran order, one memcpy per numeric column), `len()`, `height`, `shape`, `__arrow_c_stream__`, `write_*`. `collect()` returns a `DataFrame` that holds its
data. `repr` never runs a query: it shows data for a collected frame, and the schema and plan otherwise. So does a notebook,
as a table. `schema` and `columns` read no data. `shape` reads the column count from the schema and the row count as `len()` does.

**Narwhals.** A plugin in `platelet._narwhals` lets Narwhals wrap a frame. Narwhals is not a dependency, and `import platelet` does not import it: the plugin loads when Narwhals calls `__narwhals_lazyframe__` or the `narwhals.plugins` entry point. Every Platelet frame is a lazy Narwhals frame, because there is one class and it is a plan until `collect()`. `collect()` through Narwhals hands the result over as Arrow, which needs PyArrow in that environment, or as Polars or pandas. The plugin uses Narwhals' public modules only; Narwhals before 2.28 can't find it by name. Platelet itself still does not depend on Narwhals or PyArrow.

**Arrow.** Frames speak the PyCapsule interface, so any library that does too can read them, and nobody needs pyarrow for it.
`__arrow_c_schema__` answers without running the query. `__arrow_c_stream__` hands over the frame's memory in the types it has: a
`requested_schema` is a wish, which consumers must be able to live without, and only one of another width is an error.

```
select  with_columns  filter  group_by(...).agg  group_by(...).len  join  sort  unique  head  tail  slice
drop  rename  collect  explain  schema  columns  height  shape  to_dict  to_dicts  rows  item  to_numpy
unpivot  describe
write_parquet  write_csv  sink_parquet  sink_csv
check(contract)  split(contract)
```

**Data contracts.** `Contract`, `check` and `split` are ours, as Polars has nothing like them. A contract is a declared type for a table, as in Zod, and rules with names that are errors or
warnings, as in the first release of Databricks' DQX. It is made once and used on any frame. Configuration files, profiles, dashboards and a catalog of ready-made checks stay out,
because expressions say the same. The decisions:

- There is one way to do each thing. `check` returns a frame like any other, all rows and two columns of reasons, so counting, sorting and filtering by reason need no methods of their own. `split` runs the query
  and divides the rows. An earlier version had an object between the two, with five methods, of which `summary()` ran the query a second time unnoticed.
- A column holds no nulls unless its type says `.nullable()`. Schemas that allow nulls by default are where nulls get in.
- Only the declaration judges the nulls of a column. A rule that is null passes if one of its own columns is null in that row, and otherwise it is broken. So a missing price is one error and not one for every rule about prices, and
  a text that doesn't parse isn't let through, as `CHECK` in SQL would. `filter` drops a row in both cases. That is the one place where a rule and a filter by it differ.
- Every rule has a name, which is what people read in the results. Names that are made from the code change with it, and then nothing in last month's file matches.
- A wrong contract fails where it is made: rules may use declared columns only, and are checked against the declared types. A frame without a column, or with one of another type, fails when it is checked, before
  any data is read, with everything that is wrong. More columns than declared are fine, and nothing is cast.
- The exception is a frame that is a `scan_csv` and nothing else. A CSV file holds text, so the types that the frame has are a guess from samples, and one `N/A` in a price would stop the job or make the
  column text. There the contract is the truth: its columns are read by its types, and a value that doesn't fit rejects its row, under a rule `<column> must be <Type>`. That row breaks no other rule on
  account of the value. The rejected rows keep these columns as text, as in the file, so their types are the same every day. Columns that the contract doesn't name are read as text as well: a later value
  that the sample didn't show must not stop the job, and turning it into a silent null would hide it. Declare a column to give it a type. A frame with other steps is judged by the types that it has, since
  an earlier step may already have used the guessed ones. The ingest order is `scan_csv`, then `check` or `split`, then transform the good rows.
- `counts` lists the type rules only where a value can break them, on CSV: a rule in there means that rows were judged by it. Their names are taken in every contract, so that it is the same contract on both.
- Every row is on one side. DQX gives rows with warnings to both, so nobody can add the parts up again. Good rows are exactly the input's columns, ready for the next table, and warnings are counted.
- The reasons are one text with the names of the rules, or null. We have no lists, and text can be searched and written to CSV.
- `split` returns both halves and the counts from one run. Two lazy frames would read the data twice, since each is a plan of its own. Paths take the place of memory in the same method, and their ending says the format.
- Nothing raises because of bad rows. When to stop a job is a comparison of two counts, and it differs from job to job. A torn CSV, a row with more fields than the header, a broken quote or text that isn't UTF-8 still stops the file. A short row is nulls.

**Input.** `read_parquet`, `read_csv`, `read_ndjson`, `read_json`, `from_arrow` (any object with an Arrow PyCapsule method),
`DataFrame(dict)` and `DataFrame([row dicts])`. A constructed frame holds its data. Row dicts become columns in the order the keys first appear; a missing key is null. `schema=` still names types that aren't to be inferred, and a schema name that isn't among the data is an error, as for `DataFrame(dict)`. Empty row dicts with no keys make a frame of that many rows and no columns, unless `schema=` gives the columns. `read_*` is lazy: it reads the footer or a CSV or JSON sample for the schema, and pushes
projections, filters and limits into the scan. `scan_parquet`, `scan_csv`, `scan_ndjson` and `scan_json` are the same functions
under their Polars names, so Polars lazy code runs unchanged. `lazy()` returns the frame itself.

A source is a path, a path with wildcards, a folder of Parquet files, the bytes of a file, an open file, or a list of these. Many files are one table: they must have
the same columns, though not in the same order, and a column of CSV files gets the type that holds what any of them shows. Files that
don't fit are a `ParseError` that names both, and that says how to go on. Paths with wildcards are sorted as text. There is no network: `boto3` and the like fetch
bytes, and we read them where they are.

**Files whose columns differ** are read with `union_by_name=True`, DuckDB's name for it, on `scan_parquet` and `scan_csv`. A file without a column gives nulls, and numbers of several types get the one that `concat`
gives them. The decisions:

- It has to be asked for. Every engine we looked at differs here: DuckDB drops the columns that only later files have, unless asked; Polars has one switch for columns that are missing and another for those that
  are too many, and neither finds a type for both files; Spark merges only if asked. A new or a missing column is as often a mistake as a new version, so the default stays an error, whose text names both files,
  the switch and `schema_diff`.
- The set of columns and their types don't depend on the order of the files, only the order of the columns does: those of the first file, then what each further one adds. Types widen as a set, since pairs
  taken in the order of the files don't always give the same: `UInt64` and `Int64` have no common type, and with a float beside them they do. Types that platelet can't read keep the first file's, since nobody
  reads them.
- Numbers widen, and nothing else does. Text beside a number is a `ParseError` that names every such column, up to five, with two files for each. Turning numbers into text would let one bad file change the type
  of a column for all. In CSV, where every value is text to begin with, a column has the type that holds what all files show, as without a union. A Parquet column of the type Null has no say.
- `schema_diff` answers the question that comes before and after: which files differ, and in what. It is a frame, with a row for each column and type that isn't the same everywhere, so it can be filtered, written
  and checked for `height == 0` in a test. Files are grouped by type, since a thousand files usually have two or three versions.
- Below folders, a union reads all footers for the schema, not only the first. The query still opens only the files that filters leave.

**JSON.** `scan_ndjson` reads an object on each line, and `scan_json` one array of objects, or one object. They are two functions, as in Polars, and not one that guesses: the first can be cut anywhere and sampled
all over, the second can't. Both are lazy, take what `scan_csv` takes, and have `schema_overrides` and `infer_schema_length`. The decisions:

- A key is a column, and an object without the key is null there. So files whose keys differ are one table without `union_by_name`: a line without a key and a file without it are the same thing.
- Types come from samples, and a later row never changes them, nor is it dropped. A key that no sample showed is a `ParseError`, and so is a value of another type in a column that the query reads. Both say what to
  add to `schema_overrides`. Polars drops such a key without a word, which is the complaint that we read most often about it. `infer_schema_length=None` looks at every row, in parallel.
- We have no nested types, so an object or a list is a `String` with its JSON text, as it is in the file. So is a mixture, such as a number beside a text. Nothing is lost that way, and nothing fails for a column
  that nobody reads. Lists and structs would change what a few of these columns are, which is one reason to call this alpha.
- `1` beside `1.5` is a float, but `1.0` doesn't fit an integer column and `"1"` doesn't fit any number: JSON says which it is.
- Integers beyond 64 bits are text, since a float would round them. Beside a float they become one, as in CSV.

**Folders that name columns**, as in `sales/year=2026/month=1/a.parquet`, which Hive began and most tools write. `scan_parquet("sales")` has the columns `year`
and `month`, and a filter on them leaves files out before they are opened. Names in the folder that aren't `_` or `.` and aren't `.parquet` files are a
`ParseError`. The two parameters are those of Polars, `hive_partitioning` and `hive_schema`, and so is
the default: the folders count if the source is one folder, and only those below it. For a pattern, a file or a list one asks for them, and then all folders of
a path count. `try_parse_hive_dates` isn't there, since `hive_schema={"day": pl.String}` says the same about one column. Nor is writing into such folders. It
would need a sink that keeps a file open for each key and bounds what all of them hold, which is a lot of code, while a loop over the keys with
`filter(..).drop(..).write_parquet(..)` does it in four lines. The loop reads the source once per key, so many keys are the reason to add it one day.

**Expressions.** `col lit when len concat coalesce`, `sum mean min max` of a column's name, operators `+ - * / // % == != < <= > >= & | ~`
(`not_` is `~`), and:

```
alias cast  filter unique  sum mean min max count len n_unique std var median quantile first last
is_null is_not_null is_nan is_in is_between fill_null fill_nan abs round clip
over shift diff pct_change forward_fill backward_fill cum_sum cum_min cum_max cum_count rank
rolling_sum rolling_mean rolling_min rolling_max
str: contains starts_with ends_with replace replace_all slice to_lowercase to_uppercase strip_chars len_chars to_date to_datetime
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
A test that stops at a missing feature fails unless its id is listed in `tests/not_yet.txt`, where it is skipped instead; that list only shrinks.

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
- An inner or left join drops each right key that is a plain column. Polars does so only if all keys of both sides are.
- Join keys of two float widths raise: 0.1 as `Float32` never equals 0.1 as `Float64`.
- `unpivot` needs a column, since there is no type for no values, and refuses numbers beside text.
- A broken `validate` raises at `collect()` and names the keys. Null keys count only with `nulls_equal`.
- Timestamps in milliseconds are read as microseconds. Nanoseconds are too if nothing is lost, and raise `CastError` otherwise.
- CSV values with leading zeros are text.
- CSV integers beyond `Int64` are inferred as `UInt64` if they fit, else String.
- `str.to_date` and `str.to_datetime` take `strict=False`, which makes a value that they can't read null. Without a format, `to_datetime` reads the ISO forms of
  `schema_overrides` (section 8) and no zone. Its format letters are chrono's: `%f` is nanoseconds, `%.f` a fraction with its point; microseconds are kept.
- `str.contains` and `str.replace` take a regular expression, or plain text with `literal=True`.
- The mean and median of a Date, Datetime or Duration are exact, rounded down to a microsecond.

**Folders that name columns.**
- Such a column comes after those of the files. If the files have it too, or some of them, it stays in its place and has the file's type, and the folder's value counts.
- Its type is the first that has all its values: Int64 (`month=01` is 1), UInt64, Float64, Boolean, Date, Datetime, else String. It comes from all paths, whatever a
  filter leaves of them. `hive_schema` gives other types, for all of these columns or some.
- `__HIVE_DEFAULT_PARTITION__` is null, and so is an empty value unless the column is text. `%2F` and the like in a value are decoded.
- All files need the same names, in any order. A file that lacks one is a `ParseError` that names it, and so is a value that isn't of the type given.
- Files whose names begin with `_` or `.` are left out of a folder, and such folders too, unless they have a `=`. Paths are sorted as text, so `day=10` comes before `day=2`.

**Order is part of the result.** Filters and projections keep row order. A join keeps the left frame's order,
then the right's within a match; `how="full"` ends with the right rows that matched nothing. `group_by` and `unique` keep first-seen order. `sort` is stable. The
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
last one means a bug in platelet and says so. A file that can't be opened or read raises Python's own `OSError`, with its
number and file name. An argument of a wrong Python type is a `TypeError`, unless Polars takes it, and then an
`UnsupportedError`. Text with half a surrogate pair is a `ValueError`.

`collect()` compares the columns of the files it reads with those `scan_parquet` saw, and raises `ParseError` if they changed.

## 5. Layers

```
src/platelet/     Python: DataFrame, Expr, errors. Composes steps into plans as bytes; the engine decides names, types and results
csrc/_engine.c    CPython stable ABI: capsules, exceptions, GIL release
csrc/values.c     Python values in and out of frames
csrc/shim.c       the few things Blood can't express: slice addresses, the Arrow structs and their release calls
csrc/memory.c     malloc for large buffers
engine/ffi        exports, handles, the places of a frame's buffers. The only package that may use std.Unsafe
engine/exec       plans, type rules, optimizer, expression programs, pipelines, explain
engine/rows       operators that need many rows at once: group tables, join, sort, unique, windows
engine/scalar     functions from values to values: arithmetic, comparison, logic, cast, text, time
engine/parquet    Parquet reader and writer
engine/csv        CSV reader and writer
engine/zstd       a decoder for the zstd frames of Parquet pages, and an encoder for pages of numbers
engine/lz         an encoder for LZ4 blocks
engine/base       types, columns, batches, bitmaps, text views, errors, files, workers, the scan of tables in memory
```

`base`, `zstd` and `lz` depend on nothing, `ffi` on `exec`, `exec` on the rest; the four in the middle know only `base`, and `parquet` also `zstd` and `lz`. Each is a
Blood package, so a type error in one doesn't stop work on another, and none but `ffi` declares foreign functions,
so the compiler refuses unsafe code everywhere else. `engine/CONTRACT.md` lists what a package may use of another. The CSV
package is called `platelet.csv`, because `csv` is Blood's own.

Python composes the steps it has to: right joins, `unpivot`, `describe`, data contracts and Hive folders are built into plans there.
The engine still decides column names, types and results for every step.

Blood builds to a static library, and clang links it with the C files into one
`_engine.abi3.so`. There is one wheel per platform (`cp310-abi3`) and it links nothing but what the system has. We don't
use ctypes, because it is about seven times slower per call and has to import a module to start.

**Platforms.** macOS 15 on arm64, Linux with glibc 2.28 on x86-64 and arm64, and Windows on x86-64. CI builds each wheel and runs the whole suite on it. The Linux
wheels are built in `manylinux_2_28` containers, since that sets the oldest glibc, and linked with LLD, which makes them smaller than GNU ld does.

**Windows.** Blood builds no static library there, so its linker makes the extension itself, as `_engine.pyd`. `build_engine.py` compiles the C files
with clang and passes the objects, and the folder of `python3.lib`, in `_LINK_`, which lld-link puts before its arguments: nothing stands between
Blood and its linker. The C files need the header that this link writes, so a first link lets them be missing. Blood caches nothing that it has
linked on Windows, so a change of a C file alone is linked too. Besides Windows' own libraries the result needs `python3.dll` and
`VCRUNTIME140.dll`, which every CPython for Windows ships. CI installs the wheel on a second machine, with `uv` and with `pip`, and runs a query.

**Size.** Blood has one level of optimization for a library, and the kernels need `-O3`. The C files are built with `-O3` too. Speed is preferred
over squeezing the wheel: once-per-query functions are not marked `minsize`. `small_cc.py` still stands between Blood and Clang so that all checks of a
function share one record of where they are. Blood makes one for each of 20,000, with file and line. So the message of a trap names the function and the
values, but no line, and a wheel is 72 KB smaller. A build with `PLATELET_SYMBOLS=1` has the lines. Windows does without `small_cc.py`.

`tests/guard.py` holds what a release must keep: a wheel that isn't bloated (8 MB is a tripwire, not a target), an import that adds little to starting Python (2 to 3 ms on a
laptop; the limit is 10 ms on Linux, 20 ms on Windows and 25 ms on macOS, whose CI runners vary), and no library but the system's, and on Windows `python3.dll`. Speed on Linux is measured by hand, with the workflow `bench`.

**Old processors.** Blood compiles for x86-64-v3, and on Linux arm64 for ARMv8.2 with dot product. An older processor would end Python with
"Illegal instruction", so the import asks first and raises `ImportError`. The C files are built for the baseline of the architecture and the engine
has no constructors, so nothing runs a newer instruction before that. CI tries it with QEMU on processors that lack the features. Rosetta, which
runs x86-64 containers on a Mac, has AVX2 and BMI2 but leaves them out of CPUID, so it is recognised by name. Windows asks the same way; no
test there runs an old processor.

**Sanitizers.** `PLATELET_SANITIZE=1` builds the engine and the C files with AddressSanitizer, and the C files with UndefinedBehaviorSanitizer.
It leaves out all of `memory.c` but three stubs, since the sanitizer has to see every block. So `memory.c` is the one file no sanitizer looks at.
There is no such build on Windows.

**Plans travel as calls.** A plan is a list of nodes: a source, then steps. A node is a column, a literal, or a call: a
name, a list of argument nodes and a list of literal options. Functions, aggregates and steps all look like this
(`add`, `str.contains`, `sum`, `filter`, `join`), so a new function is one row in the table of names, types and
kernels in `exec`, and one Python method. Python never decides whether a call is valid. The bytes are specified in
`engine/exec/decode.blood`.

## 6. Memory and ownership

**At rest, the layout is Arrow's**, so export hands over pointers: each type at its own width, validity as
least-significant-bit-first `u64` words (absent when there are no nulls), Boolean as bits, strings as 16-byte
Utf8View structs over one data buffer. `pkg/arrow` isn't used: it has no C Data Interface and its slices copy.
All of it is held as bytes, so a scan can't tell our memory from anyone else's: it takes a `ColumnView`, which is byte
slices and the bit where the first row is. `ffi` makes those slices from addresses, and holds the owner until the query is
done. Numbers from Arrow are scanned where they lie. Text is too when it comes as views over one data buffer; text behind
offsets or in many buffers is gathered into one on the way in, and only what doesn't fit its view takes room there. A text that fits its view is
changed, joined and cut there, as two words, if all of its bytes are ASCII.

**In flight, there are only four kinds of values.** A batch holds signed integers, dates, times and Booleans as `i64`, unsigned
integers as `u64`, floats as `f64`, and text as views. Loading widens and storing narrows. So a kernel is written for
three number kinds instead of ten types, and an integer overflow is a range check on the exact 64-bit result. `Float32`
arithmetic rounds after every operation, which gives the same result as computing in `Float32`. A column that is only
passed along is moved at its own width. Null flags are bitmaps in flight as well.

**A lane is a column of a batch that isn't decoded yet:** bytes at rest, dictionary codes, or values in flight, with
bitmaps of the nulls and of the rows that count. Whoever takes it decides how much to decode. A filter looks at the
dictionary, a group key stays a code, a sum widens, a frame moves the bytes. Numbers of 8 bytes and views that lie aligned in
memory from Arrow are in flight as they lie: if all rows of the batch count, keys, sums and expressions read them there, and no register is filled.

**Shared at rest, slices in flight.** What Python can see is a frame in `ffi`: a list of places, and `Shared` owners of the memory
that they point to. Each column of a table that we made is an owner, and so is what an Arrow stream brought. Operators never touch
`Shared`: a query borrows its sources as slices for as long as it runs, and works in buffers owned by its workers.

A column that a query only passes along isn't copied. The result names the pieces of its sources that it is made of, and holds their
owners. So adding a column to a collected frame writes that column, and a left join writes the right side. Another frame's rows may
end elsewhere, so a result has a block wherever one of its columns has an edge. There are three cases in which a copy is better: the result has less
than half of the rows that the owner keeps in memory, its blocks would be small, or a block of text would be cut so often that
whoever writes the blocks out gets the text behind them more than twice.

Text from Arrow is copied unless it lies as ours does, and then Arrow gets its own back at once. For that, the columns that stay are
moved out of their parents, as the C data interface allows, since a parent can only be released as a whole.

**Handles.** Python holds `u64` handles with a generation number, so a stale handle is refused rather than
followed. The table has 65,535 slots, so we use one per frame and one per exported batch, never one per column.

**Blood frees an owner after its last use, not at the end of the scope.** An address taken from a buffer is
only valid while something later still uses the buffer.

## 7. Execution

**Plans.** Each Python method appends one step and asks the engine to check it against the input schema.
The answer is the new schema or an error, so checking keeps no state and leaks no handles. `collect()`
sends the whole plan.

**Filters move first.** Before a plan runs, each part of a filter goes to where its rows come from: above a sort, above a `group_by` if it
reads only keys, and to the side of a join that it is about, into the other frame too. Of an `|` that reads both sides, what each branch says
about one side goes there as well, and the whole stays. Only conditions that can't fail and look at one row alone move, and only over steps
that look at one row alone or whose answer they can't change. A join with `validate` stops those that would hide rows from the check. So a step
that would have failed on a row that a later filter leaves out may not fail (`exec/early.blood`).

**What a plan has twice runs once.** `f.join(f.group_by(..).agg(..), on=..)` has `f` in it twice, as a plan holds the steps and not their
result. After the filters have moved, every beginning of every frame in the plan gets a number, the same only for the same steps. Where one
comes up again that has a join, a `group_by`, a sort, a `unique` or a `concat` in it, its rows are kept the first time with all columns that anyone reads
(`exec/shared.blood`). So are the rows of a file after a filter, but only if a guess says that they come to 4 million values or fewer. If there are
more, the file is read again, because holding them might take more memory than the rest of the query. `explain()` prints the plan after both, with `share 1` and `shared 1` where that happened.

**Flows.** Then the steps are applied one after the other to a *flow*: a source, a
program of expressions, the tests a row must pass, and which expression each column of the frame is. A filter adds a test, a
projection changes which expressions the columns are, and nothing runs. So filters and projections are pushed into the scan by
construction, repeated expressions are one operation, and constants fold as they are added. A step that needs all rows runs the
flow so far as one pipeline: a source (Parquet, CSV or a frame), the program and tests batch by batch, and a sink (a frame, a group
table, sort keys, a file). What comes out is a table in the query's store, and the flow goes on from there.

An expression may need all rows in the middle, as in `x - x.mean()`. Such parts are computed first, become columns of the source,
and the rest of the expression goes on as if they had always been there. They are known by their words, `sum(x)`, for one step only: in
the next one, `x` or the rows may be others.

Expressions nest, up to 200 deep, and any thread may call us, with a stack of 512 KiB on macOS. So the functions that recurse over an
expression keep what needs room in functions of its own, and a level costs about 500 bytes. A test runs the deepest one on 256 KiB.

**Checking runs the same code.** `check` applies the step to a flow without rows, so an expression that passes is one that can run,
and the rules are written once. `collect()` too first applies the steps dry, then goes back over them to see which columns
each needs, and then runs them without the others. `explain()` prints what the dry run did.

**`explain(analyze=True)` is the same run with a log.** `evaluate` tells the store when a step begins and ends. One line runs at a time, and gets the time and the
memory peak since the last change, so a join's time is without its other side's, and all lines add up to the whole. Steps that only add to the program take no time, and
their rows aren't known until something runs it: the flow remembers their lines, and the workers count the rows that a unit reads and those that pass, once per unit and only
if there is a log. Nobody counts what passes the first of two filters, since tests run column by column, so that one has no number. A frame that ran early, to
test another one for a later join, is listed under the join that it ran in. Clock and peak come from `base.Caller`, so the engine still declares no FFI.

**`filter` and `unique` of an expression** change how many values there are, which no kernel does. So `filter` is allowed only inside an
aggregate, and becomes a `when` before anything runs: aggregates skip its nulls. `n_unique` counts null, so there the one null too many is
taken off. `unique` must be the whole `select`, and is then a step.

**Rows are picked, not moved.** A sort leaves a list of row numbers, and so does a join for each side. The columns stay where they are
and are gathered by whichever step reads them next, a batch at a time. Large sorts make an exception (below). A column that no one reads costs nothing, and a filter
after a sort gathers only the columns it tests.

A result that is only picked from tables is written column by column straight to its place, a unit at a time, and not through the
buffers of a batch. If it has fewer blocks than there are workers, each column of a block is a task of its own. That takes a third off the time of a wide join. If a table lies in blocks of 131,072 rows, as ours do, the number of a row tells its block. Arrow's blocks
have any length, so that has to hold for all of them, and the last may only be shorter.

**Picks from all over a long column** (`engine/base/regions.blood`) read a line of memory for each value, and have lost the line again when the next one needs it. From a million picks and 32 MB
of column on, they are sorted by regions of 65,536 rows first. One worker takes all values of a region while it is in its cache, and another puts those of 32,768 rows in their places.
Whether picks are far apart is seen from a sample of them.

**Rows that go two ways** (`base/fork.blood`, `exec/rules.blood`). `check` is `with_columns` with the function `broken(rule..; name..)`, which makes the reasons. To the engine a rule that is null isn't broken: Python wraps
those that can be null without a null in their columns in a `coalesce`. `broken` looks at 64 rows at a time, so
rows that break nothing cost a few operations on bitmaps for each rule, and it keeps the texts of up to 64 sets of broken rules, since rows tend to break the same ones. `split` ends
the plan with a step that gets the rules as Boolean columns, and hands every batch to a fork: a sink made of two of the same kind. It counts, and passes each half on as the same lanes with
another selection, so no value is copied to divide a batch, and a batch without bad rows goes on untouched. Each side has lanes of its own: for a contract on CSV, the good rows get the parsed columns and the bad ones their text, which the scan reads
beside them in the same pass, as views into the file. The sinks behind it are the ones that `collect`, `write_parquet` and `write_csv` use. Rules and reasons
are operations of the program like any others, so what a rule and a later column have in common is computed once.

A sink is a trait. A source can't be one, because Blood's traits are pure and a source reads files. So every source has
the same few functions, and `exec` holds a tag and picks the source once per batch and column, which costs nothing
measurable. If units fail, the error of the first one in input order is raised, whatever the timing.

**Units and batches.** The input is cut into fixed *units* of 262,144 rows or fewer: large row groups are cut and small
ones joined. Smaller inputs get smaller units, down to 32,768 rows, so
that they still have about eight. In a scan of files that only filters, joins or folds, small units cost next to nothing, and there it is about 32. A group-by has to combine the
groups of all units: with 32 of them it took up to twice as long for a million rows. Tables in memory can be cut anywhere, so a small one is cut into units of down to
8,192 rows to get its eight. Workers take units from an atomic cursor, which keeps the slower efficiency cores busy without making the
fast ones wait. Inside a unit, work runs on *batches* of up to 16,384 rows in buffers each worker reuses, because writing
10M fresh rows costs two to three times as much as writing the same rows through a reused buffer. A Parquet batch never
crosses a page, so it is either all dictionary codes or all plain values. What a unit produces is combined in input
order, so results, float sums included, don't depend on threads.

**Results come in blocks of 131,072 rows**, half a large unit, at the same rows in every column that is computed from the same table. Those of a `group_by` with
fewer than 4M groups are smaller, down to 16,384 rows, so that every worker has one to fill. Parquet
files get row groups of a whole unit.

**Freed memory stays for the next query.** The result of a join of 10M rows with ten columns is a gigabyte, and writing to that much new memory takes
57,000 page faults, which is as much time as the join. macOS keeps what a process has freed, but as memory in use: it stayed at 3.2 GB after the join's result
was gone, and when memory gets short the kernel compresses that garbage and unpacks it again. So `csrc/memory.c` keeps freed buffers of 128 KiB and more
itself, up to an eighth of the machine's memory. After a second without a query it tells the kernel that their content is garbage. They no longer count
as ours then, and the kernel may take them for nothing. On Linux, where the kernel takes them at once, a thread of our own does this and ends when nothing is left to do.
It then also has glibc give back what is left of small blocks; the allocator of macOS doesn't do so when asked. A server may never be idle for a
second, so a block that nobody wanted for ten goes back even while queries run.

After a fork, pages that existed before are the child's too, and macOS ignores the advice about them without saying so: one `subprocess.run` after a large
query, and its memory stayed ours for good. So a block from before a fork gets new pages in place of the advice.

What a query has freed may be of no use for the rest of it: small arrays when it wants large ones. Such leftovers once made a group-by with 5M groups
peak at 525 MiB instead of 390. So a request also gets a buffer one size larger, and when new memory is needed, leftovers are unmapped until all buffers
together are within an eighth of the most that was ever in use at once.

**Zstd has its own decoder.** Half of the CPU time of PDS-H at scale factor 10 went into the loop over zstd sequences. What limits that
loop is waiting, not work: which table entries describe the next sequence is only known after three lookups for this one. `engine/zstd` keeps
that chain short and does the rest beside it, without a branch on anything that the data makes unpredictable. It takes 15 to 30% less time
than Blood's decoder, and about half of libzstd's. It decodes a single frame without a dictionary and checks the checksum if there is one.
Anything else, damage included, goes to Blood's decoder, which then gives the result or the error. So an error has one source, and
the fast loop only has to notice that something is wrong. The tests hold the two against each other on whole and on damaged frames.

**Cuts follow pages.** A unit that starts inside a page decompresses the page again, which once cost a file with one large
page six times what Polars took. So the page headers of a row group that will be cut are read once, in parallel, and cuts go
where pages end. The pages of different columns need not end together, and in files that Polars writes they never do. A
strict rule would make such a row group one unit. So a cut may split pages that hold at most 64 KiB more than a quarter of
what the unit reads. Where there is no such place, the unit grows, up to 2^30 rows.

**Pages that several units need are opened first.** Following pages leaves a table of 150,000 rows in one or two row groups with one or two units, and most
cores with nothing to do. So if a scan would get fewer than eight units and its columns take at most 64 MiB, it is cut evenly, into units of 16,384 rows or more.
Its pages are decompressed before that, in parallel and the largest first, and all units read them. The columns that conditions test come first, and a page of another
column is opened only if a row in it passed. A page that can't be opened is left to the unit that reads it, which reports the error as usual. Larger scans don't
do this: a page that a worker has just decompressed is still in its cache, and one that was opened early isn't.

**Hashes are seeded.** Every hash of user data mixes in a random number drawn once per process, and maps by name use
SipHash with the same seed. Otherwise a file could be made whose keys all collide: 200,000 of them took 10 seconds. Results,
down to the bytes, don't depend on the seed. `PLATELET_HASH_SEED` fixes it, so that tests can show that.

**Ctrl-C stops a query.** Workers ask between batches whether to go on. On Python's main thread, asking also takes the GIL
every 50 ms and lets Python run its signal handlers; when a worker there runs out of units it keeps asking until the
others are done. If a handler raises, the query unwinds like any failure, so nothing leaks. A single page is
decompressed without asking. Queries on other threads can't be interrupted, as Python runs no handlers there.

**Filters.** Comparisons of a column with a constant, and `&`, `|` and `~` of those, test the column where it lies: a dictionary
once per entry, numbers at their own width. They go first and leave a bitmap. Other tests are computed for the rows left. Columns are
compacted once, after the last test, and only then loaded.

Any other test that reads one column, such as `contains`, is also done once per entry of a dictionary, if there are fewer entries than rows left in
the batch: the machine computes with the entries, and a null behind them, in place of rows. If the test fails for an entry, the rows are tested
after all, because a filter before may have dropped all that have it.

**`contains` searches a batch at once.** Its texts mostly lie one after another in the same buffer. If they do, in order and filling at least half of it, one search runs over
the buffer and each hit is assigned to its row; a hit that reaches across the end of a text doesn't count. A search in each text by itself spends most of its time on
starting. The one search compares three bytes of the literal at 64 places at a time, and never starts anew after a hit. With two bytes, as is usual, prose has too many
places that look right: one order comment in five has the `p.c` of "special" in a word such as "packages". A pattern of nothing but literals with `.*` between them needs no regular expression engine: it asks for the literals in this order on one line.

**A count needs no values.** If all that is asked of a joined column is how many of its values aren't null, the row list of its side already tells, as long as the
column itself has no nulls. Then no value is fetched.

**What runs for every row has no branch and no chain.** A verdict that is right for six rows of ten can't be predicted, and an addition that waits for the one before
takes four or five cycles instead of a quarter. So dictionary codes are unpacked eight at a time with byte shuffles, their verdicts are joined as a tree, the bits of
a second test are spread over the rows that the first one left with shifts, and a join's bitmap answers with bits, not with rows. If a unit has
at most 64 groups, each has eight states that rows take in turns within a batch, and rows are counted once for all aggregates that need it. That changes
the order in which floats are added, so it depends on the number of rows and groups alone.

**Expressions** compile to a short program over batch registers. An operation that can fail
reports the rows where it did, and they count only if the row is still selected and `when/then` chose that branch. Integers that fit 32 bits, which
one pass finds out as it multiplies, are multiplied several at a time; no processor of ours does that with 64 bits.

**Group-by.** A single key that isn't text is a word, and a single text a view. Several keys are packed into one text of a few bytes
per value, so there are two kinds of tables whatever the keys. A unit aggregates into its own small table. If its keys turn out mostly
distinct, or the table gets more groups than an eighth of the unit's rows, the table is given up and the unit's remaining rows are
partitioned by hash, in runs of 65,536 so that a run fits the cache. Each partition is then merged into a table sized from its row
count. The choice depends only on the data. Text and packed keys stay in the memory of the unit that brought them until the result is written; a merged
table only says which unit that was.

Whole numbers within a range of 65,536 in a unit's first batch find their group in an array and aren't hashed. The unit goes over to hashing, and puts the groups it has into
the index, once a key is outside of that range or comes as a dictionary code. Until then the index knows nothing of the array's groups.

**Keys that ascend** are common: rows come sorted by an order's number, or in the order of time. As long as each key of a unit is at least as large as the one
before it, a group is told from the last one by a comparison, without array or hash, and the unit is never given up. A batch that breaks the order is undone and goes the
usual way. If the keys of the units lie in ranges that don't overlap, sorted inside or not, two units share a group only where one range ends and the next begins. Only those groups are
combined, and every unit writes its own to the result, which is first-seen order already, and frees them. Query 18 of PDS-H has 15M such groups at scale factor
10; it takes less than half of the time and memory that it took with partitions. A null key, a text or several keys rule this out.

Packing several keys is slow, so a unit first numbers the values of each key by itself. The numbers are the digits of a code that finds
the group in a list, and only a new group is packed. If more than 262,144 codes are possible, the unit packs from there on.

**Integers that lie close together** need no table. If the only key is an integer column in memory, one pass finds its least and greatest value, which takes a tenth of the time that the group-by saves.
Every unit then has a slot for each number between them, and the units are combined slot by slot, with several additions in one instruction, instead of by looking up every group of every unit. It takes a third of the time with
60,000 numbers. It is done for more than 8,192 numbers, as fewer fit the array above just as well, and while the slots of a unit don't take more room than two words for each of its rows, since empty slots
cost as much as others. If the first rows have less than half of the range, then keys that are alike lie together, most slots of a unit would be empty, and it isn't done either.

**Keys that some rows tell.** Other single keys, texts above all, get slots too if a look at the first rows finds nearly all of them. How often keys repeat among 16,384 rows says about how many there are;
a second look, with five rows for each, collects them in one table, which all units look keys up in. One that isn't there belongs to the unit alone, and is combined with those of the others the usual way.
Before, a unit with that many keys gave up its table and sorted its rows by the hash of their keys, which writes every key and value twice. Texts of 28 bytes and 30,000 keys now take 0.28 of the time, short ones
0.45, and other integers 0.6. It is done from 2^20 rows on, for more than 8,192 keys, and up to one key for 50 rows if it is a text or 128 if it isn't: with more, the tables of all processors outgrow their caches. If the second look
finds clearly more keys than the first made likely, some are rare or come late, and it isn't done.

Numbering the rows by such a key, for windows, medians and `unique`, uses the same slots: a group's number is how many first rows come before its own.

**Tables that go on.** Counts, sums of integers, and the least and greatest integer are the same in whatever order the rows come. If a group-by asks for nothing else, a worker keeps its table for the next unit it
gets, and hands it over at the end. With 10,000 groups in 40 units, combining the units was a quarter of the work. The table remembers which rows were whose, so a group's first row is known by its unit as before,
and nothing shows who had which unit. It is handed over early if fewer than 16 rows a group have come, if a unit brings half as many new groups as there were, or if it has to be given up. Sums of floats depend on the
order, and are still made unit by unit.

**Several keys that seldom repeat** (`engine/rows/hashed.blood`) cost the most when they are packed: each row's keys are written, moved to a partition and compared. From a million rows
in memory on, a sample says whether fewer than about half of the keys come twice. Then rows are grouped by a hash of 64 bits, and the keys stay where they are. Rows that share a hash are written
down as pairs, and once the groups are there, the keys of every pair are compared. If two differ, which the seed makes as good as impossible to provoke, the groups are thrown away and the keys packed.

**The first look.** As long as a table has at most 512 groups, a key is compared with the last one that had its place in an array of 4,096 before the index is asked. That needs a cheaper hash, no tag and
no loop, and takes half as long. Long texts are left to the index.

A count of rows is kept once for a unit, and counts of values refer to it until their column has its first null.

Sums of integers are 128 bits wide, so only a result can overflow. As long as a unit's values are below 2^32, 64 bits are enough for the
unit, and it adds with those.

**Keys from a joined table** repeat with its rows. A group-by over a join finds the same customer's name, address and nation again for each of their orders.
If several keys come from one side of a join, or one that is a text, the rows that the join named are grouped first, each once. If the larger side streams, nobody knows yet which rows those will be, so all of the smaller side are. That gives every row of
the side a number, which takes the place of those keys. The result picks the keys from the side by a row of each number, so no text is copied either. It is done
from 65,536 rows on, if the join named each row twice on the mean, or eight times below 1,048,576 rows. Floats are left out because zeros of both signs are one
key and the group shows the first of its rows. So are left joins with rows that found nothing.

**Keys of rows in memory** aren't unpacked for the result. If there are several keys or a text, no filter waits, and the rows are in memory, the group-by answers the number of each
group's first row, and the key columns are the input's columns with a list of those rows, which later steps can narrow further without moving a value. With as many groups as rows that
takes 0.85 of the time and 0.88 of the memory.

**First-seen order** needs no sort. Every group remembers its first row. Marking those rows in a bitmap makes
the output position of a group the number of marks before it, and groups inside a partition are already in
ascending order, so the output is filled in parallel, one chunk at a time.

**Sort.** Every key becomes a number whose unsigned order is the order asked for, nulls and descending included, and as many as fit
share a word. The rows are cut into ranges of about equal count by their first word, at values found in a sample taken at fixed places,
and each range is radix-sorted by one worker. A range has 32,768 rows, and down to 2,048 when there are few in all. Rows that tie are
ordered by the words after it, and last by position. If all keys fit one word, the position fills the bits left, so that the rows of one
frequent value are shared out as well.

A text key is its rank, if each stack of rows has at most 4,096 different texts and no more than one for four rows. Otherwise it gives
the eight bytes behind the beginning that all its texts share, and only ties look at the rest. A rank is the whole key, and so are the
eight bytes if all texts are equally long and end there; then the next keys share the word (`engine/rows/recast.blood`).

When there are more rows than the cache holds, up to eight columns of fixed width move along with the keys, because gathering them
afterwards would read memory at random. A step that keeps only some of the rows turns that off. If a column is itself a key that fits its word, it is read back from there.
That holds for floats as well, unless some of them are equal and have other bits, as zeros and NaNs can: then those floats are kept beside their words. If all columns
that anyone needs move along, nobody writes down the numbers of the rows.

A word finds its range in a list of 16,384 pieces of the span between the first cut and the last, and at most three comparisons after it. If more cuts than that are in one
piece, it goes down a tree instead.

If only the first rows are asked for, up to 16,384 and a sixty-fourth of all, only rows that may be among them are sorted (`engine/rows/front.blood`). So many rows of a sample
taken over the whole input give a bound to begin with, and each worker lowers its own as it finds better rows. Numeric keys are packed into one word from the sample's range.
Nulls have a code of their own. All values below that range share one, and so do all above it, so nothing follows such a code in the word: a later key would order rows that this one orders
otherwise. If a key does not fit, the word takes its high prefix, as a sort does, and later keys stay ties. A row whose word comes too late is left out, and ties on that word stay in. Too many rows may be kept and never too few. The bound changes how many rows are sorted, and never which come out.
If the rows are still to be read, a few runs of units from the beginning, the end and in between give the bound, which becomes a test of the scan. So `sort(..).head(10)` of a file reads
the key twice in a few places, and holds next to nothing.

**Windows.** `over` moves inwards to the aggregates and windows it is around. The rows are numbered by group, in the order in which
groups first appear; windows with the same keys share the numbers. An aggregate over groups is a group-by whose result is not copied to
the rows: the numbers are a list of picked rows into it. A shift within groups is a list of picked rows too, and so are filled gaps, and `first` and `last`
with an `order_by`. A shift of all rows copies nothing: the blocks of the column get other edges, and a block of the fill value stands where no row came to. Ranks and folds of rows sort the rows by group (ranks by value within it) and bring the results home. `order_by` is nothing but more
keys of that sort, behind the group's number. Medians, quantiles and counts of different values can't be kept in a group
table as rows come by, so `group_by` uses the same numbers for them, and holds the rows in memory. A quantile of more than 262,144 rows without groups isn't found by a sort either:
a sample gives two values that it almost surely lies between, one pass counts what is below them and keeps what is between, and only that is sorted. If the counts say that
it lies elsewhere, the sort does it after all (`engine/rows/middle.blood`).

**Rolling windows.** Sums of integers are 128 bits wide and let a row go by subtracting it, so a sum that fits is right
whatever is beside it. That doesn't work for floats, where what was rounded off stays off and a NaN never leaves, nor for the smallest or largest value. Windows of up to 8,192
rows are put together there: those of two rows from single rows, those of four from two of two, and so on, one pass for each time they double. An extreme then takes two that
overlap, a sum those that add up to the size. A pass does the same to every row, so the machine does several rows at a time. For longer windows the
rows are cut into runs as long as the window. A window is then the end of one run, folded from its last row backwards, and the start of the next, folded forwards, which takes
three steps per row whatever the size.
Rows as they lie are done in lots side by side, each with the rows around it that its windows reach. The lots depend on the number of rows and the size of the
window and not on the threads, so floats are rounded the same way every time. Running sums of floats are the only ones that one thread does alone.

**Different values** are pairs of a group's number and a value. Texts are numbered first, and floats get one pattern of bits for both zeros and one for every NaN. Without groups, the different texts are found as `unique` finds
them. The pairs are split into partitions, and
a table of each, small enough for the cache, keeps the first of equal ones. Groups that follow each other share a partition, which then
counts them alone. If one group has more than a sixteenth of the rows, the hash of the pair decides instead, so that a large group is
split too.

**Unique** numbers groups the same way, and keeps the first or last row of each. The rows that stay are a picked list in input order.

**Join.** One side is indexed and the other one looks its keys up. With an index of the right side, the pairs come out by the row on the left and then by that
on the right, which is the order that a join has. If the left side isn't the larger one and none of its keys repeats, as in `customers.join(orders, ..)`, it is
indexed instead: each row on the right then finds one row at most, and what the units found is dealt to ranges of left rows and sorted there by counting. That takes a third to
a half less time than an index of the larger side, and half the memory. Whether keys repeat is seen from 16,384 of them, or at the latest by the index.
If the right side isn't twice as large and its keys don't repeat either, it stays the one that is indexed, because its index is then as cheap as the sorting.
Integer keys that lie close together, as ids do, index a table directly. Others are
hashed with the seed. An index of more than 32,768 keys is cut into shards that fit the cache, built side by side; the side that looks up isn't
cut. If a key has several rows, their numbers lie next to each other in ascending order. Several integer keys become one if 63 bits have a number for each combination between
the least and the greatest of each: a word is hashed and compared faster than a row of values, and may index a table.

**Rows that can't match are never held.** If a side is still to be read or filtered when a join comes, the engine guesses how many rows each
side has: those of the file or frame, times a fixed fraction for each condition. The side with fewer runs first, and if it has lost a fifth
of its rows or more, its keys become a test for the scan of the other, beside that one's own filters. So a fact table behind a chain of filtered dimensions is
held only as far as the query needs it, and its other columns are decoded only where a key was found. If the right
side is a plan with joins or groups of its own, the test becomes a filter at that plan's end and moves as any other does, so a `group_by` there never sees rows
whose groups no one asks for. Of several keys, one that alone tells more than half of the rows is tested first. For integers within 256 places
for each key, or 8 for each row that asks, the test is a bitmap. Where the held side is only good for such a test, each unit
keeps its keys as a bitmap at once if that takes less room than the numbers. A guess can cost time but never changes the result, and it depends on nothing but the plan and the input. The left
side of a left or full join keeps the rows that match nothing, and `validate` looks at all rows, so those stay. A semi or anti
join whose left side is the larger one is nothing but such a test, and holds none of its rows.

**Later joins are asked, too.** In `lines.join(suppliers, ..).join(nations.filter(..), ..)` the filter says which suppliers matter, and those which lines, but
the first join sees neither and would hold all lines. So before a plan runs, the key of each inner or semi join is followed back through the steps before it to the
frame that it is from. If that frame is still to be read and has at least eight times as many rows as the later join's other side ever had, that side runs
first. If it has lost a fifth of its rows, its keys become a test of the frame. The later join still runs. The rows left out are those that
it would have dropped, so nothing in the result changes. A window, a slice, `validate` or a full join in between ends the search.

**Only the smaller side is held** (`engine/exec/attach.blood`). If the side that seems smaller has no key twice, each row of the other one meets one row at most. The join is then
two more operations of the scan: one finds the row of the index, which is a test if the join is an inner one, and the other reads a column there. The larger side is never held, and
several joins, the filters behind them and a group-by run in one pass. A join of 60 million rows with 100,000 takes 94 MiB instead of 2,918. The order is that of the larger side,
so a left frame that is the smaller one takes part only if nobody sees the order. If the keys turn out to repeat, or the join is a full one or asks for unique keys on the left, both
sides are held as described above. Several integer keys are one number here too, by the ranges of the held side alone: a key outside of them has no row.

If a later step has to hold the rows, columns of the smaller side stay where they are, and a list of row numbers is kept for them, unless there is just one of fixed width.

**Tables are freed when no later step reads them.** After each step, what the plan has made since it began is looked through: tables, row lists and indexes that neither the rows of
that step nor those kept for a later one point to are empty from then on, and their numbers stay.

What a join of two held sides leaves is a list of row numbers for each, and no column is touched until a step reads it. A left join in which every row finds
at most one has no list for the left. The lists' length is counted before they are allocated, so a join with more rows
than a `u32` can number fails with `UnsupportedError` at once. When joins follow each other, the lists of the earlier ones are
rewritten through the new ones, in parallel pieces of 65,536 rows.

**An order that nobody sees** isn't kept (`engine/exec/loose.blood`). A small left side is found by the rows of the large right one, and the pairs are then put in the order of the left. After that, whatever
is read from the large side is read from all over it. If a `group_by` without `first` or `last` follows, and then a `sort` by all of its keys, no one can tell in which order the rows came, and
the pairs stay as the large side has them. The same goes for a `select` of such aggregates. Only the last bits of a float sum may tell the two orders apart, and which one it is depends on the plan and never on the threads.

**Out of core.** Scans, filters, projections, low-cardinality aggregates and the larger side of most joins run in memory that doesn't grow with
the input. High-cardinality group-bys, join builds, windows and sorts hold their data, and `explain()` says so. What of that doesn't fit goes to disk.

No operator has a second version for this. Everything large that a query holds is a finished list that nobody writes to again, and the operators say so (`base.rest`). Once three quarters of the limit
are in use, or if there is no limit, all that the system can give, `memory.c` writes the oldest of these blocks to a file and maps the file in their place, at the same address. Whoever
reads them later doesn't know. The kernel reads pages back when they are touched and drops them when it needs the memory, so what is needed again soon mostly stays. If there is nothing left to write, new blocks from 1 MB on are
pages of files from the start. The alternative was an external sort, a grace join and a partitioned group-by with formats of their own, each of which gives results in another order or needs work to
give them in the same one. Here a result is the same, bit for bit, at any limit, and the tests run the whole suite with a budget of one byte.

**What the system can give.** A file is a safety valve: a query that fits never waits for one. So without a limit the budget isn't a share of the machine but what is free right now and what we have already, less a tenth of
the memory (512 MB where that is less, but three tenths at most) for small blocks, which nobody counts, and for everybody else. It is asked again after 50 ms at the earliest, and always before the first byte goes to a file. On Linux it is
`MemAvailable` or what is left in the container, whichever is less, since Linux ends a process that wants more. On macOS it is at least 70% of the memory whatever others use: the system moves their pages to its own swap file, and a
query with a file of ours was slower than that. The budget was those 70% everywhere at first, and room for what is read in no order half of that. On a Mac with 16 GB that made a group-by of 100M rows write 0.6 GB and take 8.2 s, against 4.8 s with no
budget in reach, and a sort of 100M rows 5.8 s against 4.1 s (single runs, with other programs open).

What this can't do by itself is to read in a good order: a page for each value that is needed turns 60M rows into hundreds of gigabytes of reads. So four places ask whether what they read would outgrow what isn't in use yet, or half of the
budget if that is more (`Caller.room`), and then read it by region:

- Rows that are picked from a table are sorted by the region of the table that they are in, as is done for the caches anyway. That now goes for texts and nulls too, and is done before a pipeline would read them.
- A group-by makes fewer and larger partitions, so that a partition's part of a run is many pages and not a piece of one, and puts the texts of the keys in the order of the partitions.
- A join whose index is too large deals the keys of both sides to shards by their hash, and makes the index of one shard at a time (`rows/parted.blood`). The answers go back to the rows that asked, so the pairs are in the same order.
- Columns that a join would look up all over a table become row numbers first, and are then picked as above.

The kernel is told which pieces of 64 KB or more come next, and fewer workers run if each of them needs a large part of the memory. It was told of every piece at first. A sort of 60M rows has millions of them, of 150 bytes each,
and took 40 to 53 s in the container below instead of 29 to 34 s, with 225 s and more of processor time in the kernel instead of 136 to 179.

In a container with 1 GB and no swap, with 60M rows of 4 columns (1.8 GB of Parquet, a third of it text), each query to a file: a sort takes 22 to 34 s (before the calls described above came and went), a group-by with 30M groups 6 to 17 s, and a join with 30M rows 21 to 33 s, or
25 s if its keys are spread so far that the index doesn't fit. The disk was that of a virtual machine, whose speed varied by six times, so these are ranges. Polars 2.2.0 was killed on all three with its defaults, and with only
`POLARS_OVERRIDE_TOTAL_MEMORY_MB=1024`. With that at 700 and `POLARS_OOC_MEMORY_BUDGET_MB=500`, found by trying, it is faster where it finishes: the sort took 13 s and the group-by 9 s. The join was killed there too.
Without a limit in reach nothing changes: the core benchmarks take 1.00 times as long as before.

There are eight files, because Linux lets one thread at a time write to one. They are written past the page cache there if the memory itself is the limit: a page that waits to be written is memory that nobody can take. The
files have no names, so nothing is left behind however the process ends. They aren't encrypted.

**On Windows** `memory.c` is the same pool, with the same sizes, lists, limit and counting. The engine gets its memory there from `_aligned_malloc` and
`_aligned_free` alone, so `memory.c` defines both, and the linker takes them instead of the C runtime's. A block that is given back to the system is
decommitted, and committed again when it is taken; that may fail, and then a new block is tried. One thing differs. Windows can't put a file where a
block is while somebody reads it, as `MAP_FIXED` does, and every way around that leaves a moment in which a reader finds nothing there. So a finished
block stays at its address and leaves the working set (`VirtualUnlock`): Windows writes it to its page file when the memory is wanted and reads it back
when somebody does, which is what the file does elsewhere. Unlike a file of ours it stays committed, so this goes only as far as the system, or the job
that we are in, can commit more; and it is the page file that takes it, not the spill folder. New blocks of 1 MB and more that don't fit the budget are
files in the spill folder, as elsewhere. Their names are deleted as soon as they are mapped. `spill=False` turns both off.

**The memory limit.** `set_memory_limit` is for a process that must survive a query that is too large. `memory.c` knows the bytes of all large buffers in use.
Workers compare them with the limit where they ask about Ctrl-C, before each batch, and a query that is over unwinds in the same way, with a
`MemoryLimitError`. An allocation itself never fails because of the limit: in Blood that would be a trap, which leaks. Columns and tables are allocated
whole, but their pages only become memory when a batch writes to them, so a query mostly stops before it has what it asked for. In the
22 PDS-H queries, under 33 limits each at scale factor 1 and 16 at 10, it was over by at most 130 MB, and usually by 10 to 30. Afterwards nothing was left.

The limit is for the process and not for a query, because the memory that kills a process is all of it. Frames that are alive count. If several
queries run when it is exceeded, only the one that notices first gives up; the others go on with what it frees. Memory kept for the next query makes
way for the limit too, and so does what can go to disk: a query fails only if the disk is full, if it may not write there, or if what it works on at one moment is too large. Not counted are blocks below 128 KiB, of which a query on 10 threads may have 200 MB, and what others allocated, like
the arrays of NumPy that a frame shares. Counting the process as the system does would include these, but that is slower to ask and would stop queries for
what other libraries do. A sanitized build has no limit.

## 8. Files

**Parquet.** Our own page decoder and footer parser. `pkg/parquet` rejects files with nested columns and drops logical
types, so we don't use it. The codecs come from Blood. A page is read in place if its values are PLAIN and lie as they do at
rest. Any other is turned into that first, whole: the delta encodings, split bytes, small integers (Parquet has none under
32 bits), and times that don't count microseconds. Durations, which Parquet has no type for, are recognized by the Arrow
schema that writers leave in the footer, and so are the names of time zones. A type we don't have is `Other`, and its column
may be there as long as no one touches it. Dictionary-encoded columns stay codes: a filter is
evaluated once per dictionary entry, and a key is hashed once per entry. The largest code of a batch is checked against
the dictionary before any lookup, so a corrupt code is an error, not a trap. A dictionary is read only when a page needs it, because
writers also leave one in front of columns that turned out plain. Page checksums aren't verified.

A row group is skipped if its statistics show that no row can pass the filter. They are trusted only as far as the format
defines them: not for `>` on floats, since NaN is the largest float and writers leave it out, not where a file doesn't say
how it compared unsigned numbers or text, and cut-off text counts as the bound it is. What is skipped isn't looked at, so
damage there, or a time that isn't a whole microsecond, goes unnoticed. The page index isn't used.

A query may ask of a column only which rows are null, as `is_not_null()` does and every declared column of a contract. If the statistics of a row group say that there are none, or the file declares the column as required, its
pages aren't read. A program knows for each lane whether anyone looks at its values (`Stage.valued`), and `Scan.whole` holds the chunks that can be left out. If only the sink does (`Stage.read` is
false), an operation takes the nulls alone and the sink gets the lane as it came: decoding every declared column for its nulls took as much time as the rules themselves.

**CSV.** Types are inferred from 100 rows at the beginning and at eight more places. `schema_overrides`, as in Polars, gives some columns their types instead; a
value that isn't of the type is an error, as below. It reads every type but `Duration`, which has no form in CSV. Dates and times are read only as `write_csv` writes them
and ISO 8601 has them (`base/iso.blood`): a date is `2024-01-02`, and a time may stop after the minutes, have up to nine digits of a second, of which microseconds
are kept, or be the date alone. A time in UTC has to say its offset and one without a zone must not, since either guess reads one moment as another. Every reader of
a type, whoever asked for it, is the same one (`csv/values.blood`), so `007` is no number. Values with leading zeros, such as
`01234`, stay String, and one that turns up in a column of numbers after all is an error, as is any other value that isn't of
the column's type. If the first rows hold text of several lines, only they are looked at, since a sample from within such a
text could pass for rows.

A separator or a newline counts unless an odd number of quotes comes before it. `pkg/csv` has another rule, which can only
be followed from the start of the file, so we split rows ourselves. A unit is 2 MiB of the file and the rows that begin in it.
The worker that reads it counts its quotes and tells the others, so each knows whether its unit begins within a quoted text
without anyone reading the file twice, or to its end for the first few rows. By that rule a stray quote turns text
into data and data into text. So wherever a quote opens or closes in the middle of something, the fields of the batch are
checked, and a value whose quotes hide a separator or a newline is an error.

First a batch's fields are found, then the columns that the query needs are parsed, one after the other. Text isn't copied
but points into the bytes read.

**Other ways to write a CSV file** are named by the caller, with Polars' names, meaning and defaults: `separator`, `quote_char`, `skip_rows`, `decimal_comma`,
`truncate_ragged_lines` and `encoding`. What the defaults read is what Polars reads with them. The decisions:

- Another quote byte, or none, goes through every place that looks for quotes. Without quotes no unit has to know anything of the others.
- `skip_rows` counts lines as Polars does: blank ones before the header are passed first, then that many lines, blank or not, though a quoted text may go over
  several. A quote in the middle of something hides no newline there, unlike in Polars, where the inch mark in `Size 12" report` takes the header and all rows
  up to the next quote along. The file is cut from the first row on, so what comes before needn't follow the rule.
- Only files with `decimal_comma` pay for it: they have parsers of their own. A dot makes a value text, and is an error where the type is given, since there it
  groups thousands. Polars reads `1.234` as 1.234 in a column of which `schema_overrides` says that it is a float.
- A row with fields beyond the columns is laid out with one field more, which holds them. Their quotes count, and if they hide a newline, they must be sound:
  otherwise rows would be lost among dropped fields.
- UTF-8 is what the engine reads. Another `encoding` is decoded by Python, which has the codecs, when the file is scanned, and the result is held in memory
  like the bytes of a file that the caller passes. So such a file costs its size in memory, and isn't read again by `collect()`. ASCII needs none of this.

**Not a table.** Some files would be read without an error, as a table of garbage: a compressed file or a zip archive such as an `.xlsx`, UTF-16 with a mark or with Latin letters at the start, a header that
isn't UTF-8, and lines that end in a carriage return alone, which give one long header and no rows. Each is a `ParseError` that says what the file is and how to
read it. Compressed files aren't decompressed here, unlike in Polars, because an open file of Python's does it: `scan_csv(gzip.open(path))`.

Left out on purpose: `comment_prefix` and backslash escapes, since a quote in a comment or after a backslash breaks the rule by which a file is cut in units;
guessing the dialect or the encoding, which is right most of the time and silently wrong otherwise; and dates by inference.

**JSON** (`engine/json`). A pass over 64 bytes at a time finds the brackets, colons, commas and newlines that aren't within strings, and leaves their places in an array (`marks.blood`). A second pass walks these
places, not the bytes (`walk.blood`): it checks that they form objects, tells the keys, and notes where the value of each column begins and ends. The key that followed the last time is compared first, eight bytes at a time, so
objects whose keys come in the same order cost one comparison per key and no hash. Then each column that the query reads is parsed by a loop of its own, as in CSV. A nested value is skipped by its brackets, and
its inside is only checked if it is read. Text is not copied: views point into the bytes read, in which escapes are undone in place, since the result is never longer.

A line is a row, and JSON allows no newline within a string, so NDJSON is cut at any newline: units need to know nothing of each other. In an array a comma means something only at depth 1 and outside of strings. As in CSV, the worker that
reads a unit says what it does to both, a count of the quotes and the change of the depth for either way it may begin, and those after it add that up. So one array is read by all threads too, which Polars 2.2 and
DuckDB 2.0 don't do.

The samples are the first 256 KiB, or `infer_schema_length` rows if they are longer, and 16 KiB at eight more places; of an array only the first MiB, because no one knows what lies around a place in its middle. A query takes the columns from the plan and doesn't sample again.
What breaks an object's structure is an error in whatever column it is. What is wrong within a value, such as a bad escape or `01`, shows only if it is read, as in the other formats, except in the samples,
where it fails the scan. A row, and so a file that is one object, may be 256 MiB.

**Many files.** Units go on from one file to the next, so nothing after the scan knows how many files there are. All footers and samples are
read before the query runs, side by side. Up to 64 files stay open; if there are more, each worker opens the one it reads and closes it when it goes
on, since a process may have only 256 files open on macOS. A worker that goes on keeps its buffers, and numbers dictionaries on, because
a filter remembers what it found in one. A file in memory is a frame with one `UInt8` column, which holds on to Python's object; the plan has its handle.

**Files whose columns differ** (`engine/exec/unite.blood`). The plan and its steps see the union's types only. What a file has in another way is settled where the cursor hands out its lanes (`Fit`), so kernels, sinks
and the optimizer know nothing of it, and a file that has all columns with their types is read as if there were no union. A lane that a file lacks is a shared block of zeros and an empty bitmap: nothing is read or
allocated for it. Integers of all widths are the same in flight, and so are floats, so only an integer that becomes a float is converted: once per dictionary for codes, and else per batch. A filter that no null can pass skips a file that lacks its
column, and statistics are compared in the file's own type, except that a 64-bit integer beside a float may be rounded, and then they aren't asked. Workers number dictionaries across files with one counter, because the lane that a dictionary belonged
to may be another column's in the next file. The files are compared again when the query runs. Below folders, where only the files that are left are opened, each has to fit the columns that the scan found.

**Files that aren't opened** (`src/platelet/_hive.py`, `engine/exec/paths.blood`). Python lists the paths, finds what the folders say and infers the types, because that is work on a few
texts, once per scan. The engine gets it as a frame with one row per file. Before a scan runs, those of its tests that read only these columns run on that frame, by the code that tests any
rows. So whatever a filter can compute can leave files out: `is_in`, arithmetic, text functions, a renamed column. Nobody had to write a second evaluator, and its answers can't differ from
the first one's. A file whose row fails is dropped from the list, and the tests are done. If one raises, as an overflow does, no file is dropped and the scan decides, since the file may have no rows.

Of a condition that reads the files too, such as `(year == 1) & (x > 2) | (year == 2)`, what it says about the folders becomes a test of its own, as joins do it for their sides (section 7).
Polars reads all files for that one. The keys that one side of a join has are such a test as well, so a join with a few filtered dates reads only their files.

In the scan, a column of the folders is a batch of dictionary codes that are all zero, for a dictionary with one entry, so filters, keys and copies do their work once per file. Footers
are read after the choice. Only that of the first file is read before, by `scan_parquet`, for the schema. So the others may be damaged, or have other columns, and it shows only when they are read. There is
one exception: to know which side of a join is the smaller one, up to 16 footers of the files that filters have left are read, and the rest is guessed from these.
`explain()` says how many files are left, `4 of 84 files`, without opening any. With `analyze=True` the number is what the scan did, joins included.

**Writing.** A unit leaves text, or a block of columns that is encoded afterwards. Row groups are put together in input order, and each of their
columns is a task of its own, which moves to whoever has time, so one row group keeps many cores busy and a column's memory is freed as soon as it is encoded.
What is ready gets its place in the file once the length of everything before it is known, and up to four workers write at the same time, each at its own place:
one thread writes 1.1 GB/s here, and two to four write 2.0 to 2.6. Workers prefer writing to encoding and encoding to a new unit, which bounds what is
in memory, and one that is ahead of the others by twice their number does something else or waits before it begins another. So a file larger than memory can be
written, by `write_*` and `sink_*` alike, which are the same functions, and its bytes don't depend on the timing. The file is written beside its target and renamed, so a failure leaves no half-written file and
an old one stays as it was, and a query may write to the file it reads. The file is created before the query runs, so that
a bad path fails first. With two files, both are complete before either is renamed, the one with the rejected rows first. If the second rename fails, which takes a directory that vanished in the meantime
or the like, the rejected rows are in place and the good ones aren't: nobody goes on with good rows whose rejected ones are lost.

A unit with 98,304 rows or more left is a Parquet row group. Others are joined first, up to 262,144 rows. A column gets a
dictionary if that takes less room than its values, up to 65,536 entries. Whole numbers of a small range find their entry in an array, others and text in a hash table. The first 16,384 values tell whether to go on: drawn from 65,536 at random they would show
about 14,500 different ones, and a column that shows more is given up. If the next 16,384 bring new values just as fast, the column is sorted or nearly so. Then a codec
makes more of the values themselves (order keys take 2.5 MB with zstd, and 8.7 MB as codes), unless each comes eight times or more.
Rows that come from a dictionary share the bytes of its entries: a text is copied once per batch and entry, not per row. So the writer
finds the code of most texts by their views, without a look at the bytes. Types are Parquet's logical ones, and Arrow's schema in the footer adds durations and the names
of time zones. Least and greatest values are left out for a column with NaN, about which readers disagree, or with text of more than 128
bytes; zeros are widened to -0.0 and 0.0. Blood's brotli only decompresses, so we don't write it.

Pages of numbers have a zstd encoder of our own, `engine/zstd/pack.blood`. What repeats in them begins where a number begins, or in the middle of one: a whole
number seen before, its lower half, or the upper bytes of the number just before. So it looks at an eighth or a fourth of the places that a general encoder looks at,
and runs at 600 to 900 MB/s where std's runs at 320 to 390, mostly with smaller files. Text and dictionary codes go through std's encoder,
which a finder of our own for text didn't beat. Frames carry no checksum, as Parquet asks for none.

LZ4 has one of our own too, `engine/lz`. A page of numbers is searched at one byte of each number, always the same: which one is tried on the first of them. A
general encoder begins its next look where the last match ended, and has to wait for that. Here the next number is known, so several are looked at at the same time:
2.0 to 2.7 GB/s on one core, where liblz4 makes 0.85 and Blood's package 0.65, mostly with smaller output. Text is searched byte by byte, at 640 MB/s where liblz4
makes 630 and the package 505. Snappy stays with its package, which is as fast on text.

The bytes of a column are encoded where they lie. Only nulls, narrow types and a row group made of several units need a copy. A finished page of 64 KiB or more isn't
copied again before it is written. Near the end of a file the longest column of each row group goes first, since everybody waits for the last one.

CSV looks as Polars writes it, with quotes only where a value would be read as something else without them. Durations have
no form there, in Polars neither. Times in a zone other than UTC wait for the time zone database. A column's values are written into cells of 16, 32 or 48
bytes, 256 rows at a time and each type by a loop of its own, and the rows are then put together from the cells, 16 bytes at once. That takes half
the time of appending value after value. A float with at most four digits behind the point and 15 in all needs no search for its shortest form, as no other
float shares those digits. Casts to String use the same cells.

**Reading.** Files are read into worker buffers rather than mapped. Mapping saved less than 10% of the time in the group-by
benchmarks and added 100 to 190 MiB of peak memory. A mapped file that another process truncates also kills the
Python process.

## 9. Failure

A trap in Blood skips cleanup and leaks whatever is live, and a stack overflow ends the process. So anything a user or
a file can cause is a typed failure (`fails`), never a trap: indexes, types and lengths are checked at the boundary,
and expressions nest at most 200 deep, which takes half of the 512 KiB stack of a macOS thread. A trap that does happen reaches Python as `EngineError`, and is our bug.
