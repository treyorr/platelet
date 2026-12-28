"""Errors: the class, the names in the message, and that they surface at the call that was wrong."""

import datetime as dt
import operator

import pyarrow as pa

from files import from_parquet
from harness import case, error

MAX, MIN = 2**63 - 1, -(2**63)
SALES = {"t": {"store": ["a", "b"], "revenue": [1.5, 2.5], "units": [1, 2], "open": [True, False],
               "day": [dt.date(2024, 1, 1)] * 2, "at": [dt.datetime(2024, 1, 1)] * 2},
         "u": {"store": ["a"], "units": [7], "units_right": [8]}}


def on_sales(group, cls, queries, says=(), **options):
    for name, (query, *words) in queries.items():
        error(f"{group}/{name}", query, cls, *says, *words, tables=SALES, **options)


# --- Names ---------------------------------------------------------------------------------------

on_sales("no such column", "ColumnNotFoundError", {
    "select": (lambda pl, f: f.t.select("revenu"),),
    "select an expression": (lambda pl, f: f.t.select(pl.col("revenu") * 2),),
    "with_columns": (lambda pl, f: f.t.with_columns(pl.col("revenu").alias("x")),),
    "filter": (lambda pl, f: f.t.filter(pl.col("revenu") > 1),),
    "group_by": (lambda pl, f: f.t.group_by("revenu").agg(pl.col("units").sum()),),
    "agg": (lambda pl, f: f.t.group_by("store").agg(pl.col("revenu").sum()),),
    "over": (lambda pl, f: f.t.select(pl.col("units").sum().over("revenu")),),
    "over, order_by": (lambda pl, f: f.t.select(pl.col("units").cum_sum().over("store", order_by="revenu")),),
    "sort": (lambda pl, f: f.t.sort("revenu"),),
    "unique": (lambda pl, f: f.t.unique("revenu"),),
    "drop": (lambda pl, f: f.t.drop("revenu"),),
    "rename": (lambda pl, f: f.t.rename({"revenu": "x"}),),
    "join": (lambda pl, f: f.t.join(f.u, on="revenu"),),
    "join, right side": (lambda pl, f: f.t.join(f.u, left_on="store", right_on="revenu"),),
    "used later": (lambda pl, f: f.t.select("store").filter(pl.col("units") > 1), '"units"'),
}, polars="ColumnNotFoundError")
error("no such column/message", lambda pl, f: f.t.select("revenu"), "ColumnNotFoundError",
      'no column "revenu"', 'did you mean "revenue"?', "store, revenue, units", tables=SALES, polars="ColumnNotFoundError")

on_sales("no such column, a value was meant", "ColumnNotFoundError", {
    "with_columns": (lambda pl, f: f.t.with_columns(x="big"),),
    "select": (lambda pl, f: f.t.select("big"),),
    "select by keyword": (lambda pl, f: f.t.select(x="big"),),
}, says=('"big"', 'pl.lit("big")'), polars="ColumnNotFoundError", diverges="missing-column-suggests-lit")

for name, query in {
    "head": lambda pl, f: f.t.head(-1),
    "slice": lambda pl, f: f.t.slice(0, -1),
    "slice from the end": lambda pl, f: f.t.slice(-2, -1),
}.items():
    error(f"negative length/{name}", query, "ValueError", "-1", tables=SALES, polars="ValueError", polars_at="call")
error("negative length/tail", lambda pl, f: f.t.tail(-1), "ValueError", "-1", tables=SALES, polars="OverflowError", polars_at="call")

on_sales("bare column in agg", "TypeMismatchError", {
    "by name": (lambda pl, f: f.t.group_by("store").agg("units"),),
    "col": (lambda pl, f: f.t.group_by("store").agg(pl.col("units")),),
    "expression": (lambda pl, f: f.t.group_by("store").agg(pl.col("units") + 1),),
    "beside an aggregate": (lambda pl, f: f.t.group_by("store").agg(pl.col("units") - pl.col("units").min()),),
}, says=('"units"',), diverges="no-lists")

on_sales("duplicate name", "DuplicateColumnError", {
    "select": (lambda pl, f: f.t.select("units", pl.col("revenue").alias("units")), '"units"'),
    "agg": (lambda pl, f: f.t.group_by("store").agg(pl.col("units").sum(), pl.col("units").max()), '"units"'),
    "agg names a key": (lambda pl, f: f.t.group_by("store").agg(pl.col("units").sum().alias("store")), '"store"'),
    "rename": (lambda pl, f: f.t.rename({"units": "store"}), '"store"'),
    "join suffix": (lambda pl, f: f.t.join(f.u, on="store"), '"units_right"'),
}, polars="DuplicateError")
on_sales("duplicate name", "DuplicateColumnError", {
    "with_columns": (lambda pl, f: f.t.with_columns(pl.col("units").alias("z"), pl.col("store").alias("z")), '"z"'),
}, polars="ComputeError")

# --- Types ---------------------------------------------------------------------------------------

on_sales("wrong type", "TypeMismatchError", {
    "arithmetic on string": (lambda pl, f: f.t.select(pl.col("units") * pl.col("store")), '"units"', '"store"', "Int64", "String"),
    "sum of string": (lambda pl, f: f.t.select(pl.col("store").sum()), '"store"', "String"),
    "mean of string by group": (lambda pl, f: f.t.group_by("units").agg(pl.col("store").mean()), '"store"', "String"),
    "abs of string": (lambda pl, f: f.t.select(pl.col("store").abs()), '"store"', "String"),
    "dt on string": (lambda pl, f: f.t.select(pl.col("store").dt.year()), '"store"', "String"),
    "str on int": (lambda pl, f: f.t.select(pl.col("units").str.contains("a")), '"units"', "Int64"),
    "hour of date": (lambda pl, f: f.t.select(pl.col("day").dt.hour()), '"day"', "Date"),
    "filter by int": (lambda pl, f: f.t.filter(pl.col("units")), '"units"', "Int64"),
    "is_in strings": (lambda pl, f: f.t.filter(pl.col("units").is_in(["1"])), '"units"', "Int64", "String"),
    "concat": (lambda pl, f: pl.concat([f.t.select("units"), f.t.select(pl.col("store").alias("units"))]), '"units"', "Int64", "String"),
}, polars="InvalidOperationError")
on_sales("wrong type", "TypeMismatchError", {
    "compare with string": (lambda pl, f: f.t.filter(pl.col("units") == "7"), "cannot compare", '"units"', "Int64", "String"),
    "compare columns": (lambda pl, f: f.t.filter(pl.col("units") == pl.col("store")), '"units"', '"store"'),
    "bool and int": (lambda pl, f: f.t.select(pl.col("open") & pl.col("units")), '"units"', "Boolean", "Int64"),
}, polars="ComputeError")
on_sales("wrong type", "TypeMismatchError", {
    "join keys": (lambda pl, f: f.t.join(f.u, left_on="store", right_on="units"), '"store"', '"units"', "String", "Int64"),
    "join int with float": (lambda pl, f: f.t.join(f.u, left_on="revenue", right_on="units"), '"revenue"', "Float64", "Int64"),
    "when on int": (lambda pl, f: f.t.select(pl.when(pl.col("units")).then(1)), '"units"', "Int64"),
}, polars="SchemaError")
on_sales("join", "ValueError", {
    "how": (lambda pl, f: f.t.join(f.u, on="store", how="sideways"), "sideways", "inner"),
    "validate": (lambda pl, f: f.t.join(f.u.select("store"), on="store", validate="1:2"), "1:2", "m:1"),
    "cross with keys": (lambda pl, f: f.t.join(f.u, on="store", how="cross"), "keys"),
    "no keys": (lambda pl, f: f.t.join(f.u), "left_on"),
}, polars="ValueError", polars_at="call")
on_sales("join", "ValueError", {
    f"validate, {how}": (lambda pl, f, how=how: f.t.join(f.u, on="store", how=how, validate="1:1"), "validate", f'"{how}"') for how in ("semi", "anti")
}, polars="ComputeError")
on_sales("join", "TypeMismatchError", {
    "an alias among the keys": (lambda pl, f: f.t.join(f.u.select("store"), on=pl.col("store").alias("x")), "name"),
}, polars="InvalidOperationError")
on_sales("join", "TypeMismatchError", {
    "keys are Date and Datetime": (lambda pl, f: f.t.join(f.t.select("at"), left_on="day", right_on="at"), '"day"', '"at"', "Date", "Datetime"),
    "keys are Boolean and Int64": (lambda pl, f: f.t.join(f.u.select("units"), left_on="open", right_on="units"), '"open"', '"units"', "Boolean", "Int64"),
    "the second key": (lambda pl, f: f.t.join(f.u, left_on=["store", "units"], right_on=["store", "store"]), '"units"', '"store"'),
}, polars="SchemaError")
error("join/keys in different time zones", lambda pl, f: f.t.join(f.u, on="a"), "TypeMismatchError", '"a"', "UTC", polars="SchemaError",
      tables={"t": {"a": pa.array([1], pa.timestamp("us", "UTC"))}, "u": {"a": pa.array([1], pa.timestamp("us"))}})
error("join/a right join that validates", lambda pl, f: f.t.join(f.u.select("store"), on="store", how="right", validate="1:m"), "UnsupportedError", 'how="left"', tables=SALES, polars="ComputeError")
error("join/keys are floats of different widths", lambda pl, f: f.t.join(f.u, on="a"), "TypeMismatchError", '"a"', "Float32", "Float64", diverges="join-float-widths",
      tables={"t": {"a": pa.array([0.1], pa.float32())}, "u": {"a": [0.1]}})
error("join/UInt64 with signed", lambda pl, f: f.t.join(f.u, on="a"), "TypeMismatchError", '"a"', "UInt64", "Int64", diverges="no-int128",
      tables={"t": {"a": pa.array([1], pa.uint64())}, "u": {"a": [1]}})
DOUBLE = {"t": {"k": [1, 2, 2], "s": ["a", "b", "b"]}, "u": {"k": [1, 1, 2], "s": ["a", "a", "b"]}, "one": {"k": [1, 2], "s": ["a", "b"]}}
for how in ("inner", "left", "full"):
    for name, query, *says in (
        ("m:1", lambda pl, f, how=how: f.t.join(f.u, on="k", how=how, validate="m:1"), "right", '"k"'),
        ("1:m", lambda pl, f, how=how: f.t.join(f.u, on="k", how=how, validate="1:m"), "left", '"k"'),
        ("1:1, left", lambda pl, f, how=how: f.t.join(f.one, on="k", how=how, validate="1:1"), "left", '"k"'),
        ("1:1, right", lambda pl, f, how=how: f.one.join(f.u, on="s", how=how, validate="1:1"), "right", '"s"'),
        ("two keys", lambda pl, f, how=how: f.t.join(f.one, on=["k", "s"], how=how, validate="1:1"), "left", '"k"', '"s"'),
    ):
        error(f"join {how} violates validate/{name}", query, "PlateletError", "validate", *says, at="collect", polars="ComputeError", tables=DOUBLE)

for name, query in {
    "names": lambda pl, f: pl.concat([f.t.select("units"), f.t.select(pl.col("units").alias("count"))]),
    "order": lambda pl, f: (lambda t: pl.concat([t.select("units", "count"), t.select("count", "units")]))(
        f.t.with_columns(pl.col("units").alias("count"))),
}.items():  # Polars' engines raise one class each
    error(f"concat/different {name}", query, "PlateletError", '"units"', tables=SALES, polars=("SchemaError", "ShapeError"))

# What Polars accepts and platelet does not.
on_sales("strict", "TypeMismatchError", {
    "when mixes int and string": (lambda pl, f: f.t.select(pl.when(pl.col("open")).then(pl.col("units")).otherwise(pl.col("store"))), "Int64", "String"),
    "when mixes int and bool": (lambda pl, f: f.t.select(pl.when(pl.col("open")).then(pl.col("units")).otherwise(pl.col("open"))), "Int64", "Boolean"),
    "fill_null with string": (lambda pl, f: f.t.select(pl.col("units").fill_null("x")), '"units"', "Int64", "String"),
    "coalesce": (lambda pl, f: f.t.select(pl.coalesce(pl.col("units"), pl.col("store"))), "Int64", "String"),
    "bool plus bool": (lambda pl, f: f.t.select(pl.col("open") + pl.col("open")), '"open"', "Boolean"),
    "bool plus int": (lambda pl, f: f.t.select(pl.col("open") + pl.col("units")), '"open"', "Boolean", "Int64"),
    "bool compared with int": (lambda pl, f: f.t.select(pl.col("open") == pl.col("units")), '"open"', "Boolean", "Int64"),
    "string plus bool": (lambda pl, f: f.t.select(pl.col("store") + pl.col("open")), '"store"', "String", "Boolean"),
    "date compared with datetime": (lambda pl, f: f.t.select(pl.col("day") < pl.col("at")), '"day"', "Date", "Datetime"),
}, diverges="strict-types")

COMPARISONS = {"==": operator.eq, "!=": operator.ne, "<": operator.lt, ">=": operator.ge}
for column in ("units", "revenue", "store", "open", "day"):
    for op in COMPARISONS if column == "units" else ("==", "!="):
        # From a Parquet file, so that it needs only a scan and a filter.
        error(f"comparing with None/{column} {op}", lambda pl, f, c=column, op=op: (
            pl.scan_parquet(from_parquet("sales", SALES["t"])).filter(COMPARISONS[op](pl.col(c), None))),
            "TypeMismatchError", f'"{column}"', "is_null()", tables={}, diverges="comparing-with-None-raises")

WIDTHS = {"t": {"i": pa.array([1], pa.int64()), "i8": pa.array([1], pa.int8()), "u8": pa.array([1], pa.uint8()), "u64": pa.array([1], pa.uint64())}}
for name, query in {
    "add": lambda pl, f: f.t.select(pl.col("u64") + pl.col("i")),
    "compare": lambda pl, f: f.t.select(pl.col("u64") < pl.col("i8")),
    "when": lambda pl, f: f.t.select(pl.when(pl.col("i") > 0).then(pl.col("u64")).otherwise(pl.col("i"))),
}.items():
    error(f"UInt64 with signed/{name}", query, "TypeMismatchError", "UInt64", "Int", tables=WIDTHS, diverges="no-int128")
for name, (query, column) in {
    "add": (lambda pl, f: f.t.select(pl.col("i8") + 300), "i8"),
    "compare": (lambda pl, f: f.t.select(pl.col("i8") > 300), "i8"),
    "negative with unsigned": (lambda pl, f: f.t.select(pl.col("u8") > -1), "u8"),
    "fill_null": (lambda pl, f: f.t.select(pl.col("i8").fill_null(300)), "i8"),
}.items():
    error(f"literal doesn't fit/{name}", query, "TypeMismatchError", f'"{column}"', tables=WIDTHS, diverges="literals-must-fit")

# --- Values: these depend on the data, so they surface at collect ----------------------------------


def overflow(name, query, values, type=pa.int64(), column="a"):
    error(f"overflow/{name}", query, "OverflowError", f'"{column}"', at="collect", diverges="overflow-raises",
          tables={"t": {"g": [1] * len(values), column: pa.array(values, type)}})


for type, top in {pa.int8(): 127, pa.int16(): 2**15 - 1, pa.int32(): 2**31 - 1, pa.int64(): MAX,
                  pa.uint8(): 255, pa.uint16(): 2**16 - 1, pa.uint32(): 2**32 - 1, pa.uint64(): 2**64 - 1}.items():
    # The overflow is in the last row of a run, where a vectorised loop hands over to its tail.
    overflow(f"{type} add", lambda pl, f: f.t.select(pl.col("a") + 1), [0] * 64 + [top], type)
    overflow(f"{type} mul", lambda pl, f: f.t.select(pl.col("a") * pl.col("a")), [1] * 64 + [top], type)
    low = -top - 1 if pa.types.is_signed_integer(type) else 0
    overflow(f"{type} sub", lambda pl, f: f.t.select(pl.col("a") - 1), [5] * 64 + [low], type)
    if low:
        overflow(f"{type} negate", lambda pl, f: f.t.select(-pl.col("a")), [low], type)
        overflow(f"{type} abs", lambda pl, f: f.t.select(pl.col("a").abs()), [low], type)
        overflow(f"{type} floordiv", lambda pl, f: f.t.select(pl.col("a") // -1), [low], type)
overflow("sum", lambda pl, f: f.t.select(pl.col("a").sum()), [MAX, 1])
overflow("sum, negative", lambda pl, f: f.t.select(pl.col("a").sum()), [MIN, -1])
overflow("sum, unsigned", lambda pl, f: f.t.select(pl.col("a").sum()), [2**64 - 1, 1], pa.uint64())
overflow("sum by group", lambda pl, f: f.t.group_by("g").agg(pl.col("a").sum()), [MAX, 1])
overflow("sum over", lambda pl, f: f.t.select(pl.col("a").sum().over("g")), [MAX, 1])
overflow("rolling_sum", lambda pl, f: f.t.select(pl.col("a").rolling_sum(2)), [0, MAX, 1])
overflow("cum_sum over", lambda pl, f: f.t.select(pl.col("a").cum_sum().over("g")), [MAX, 1])
overflow("cum_sum", lambda pl, f: f.t.select(pl.col("a").cum_sum()), [MAX, 1])
overflow("sum by a total one too large, in 200000 rows", lambda pl, f: f.t.select(pl.col("a").sum()), [MAX] + [0] * 199_997 + [3, -2])
overflow("a selected value", lambda pl, f: f.t.select(pl.when(pl.col("a") > 1).then(pl.col("a") + 1).otherwise(0)), [1, MAX])
error("nanoseconds that don't fit microseconds",
      lambda pl, f: pl.scan_parquet(from_parquet("inexact", {"a": pa.array([1000, 1001], pa.int64()).cast(pa.timestamp("ns"))})),
      "CastError", '"a"', at="collect", tables={}, diverges="times-are-microseconds")
case("overflow/filtered out first", lambda pl, f: f.t.filter(pl.col("a") < 10).select(pl.col("a") + 1), tables={"t": {"a": [1, MAX]}})

for name, target, values, says in [
    ("int too large", "Int8", [1, 300], "Int8"),
    ("negative to unsigned", "UInt8", [-1], "UInt8"),
    ("NaN to int", "Int64", [float("nan")], "Int64"),
    ("text to int", "Int64", ["1", "x1"], '"x1"'),
    ("text with a space to int", "Int64", [" 1"], '" 1"'),
    ("text to float", "Float64", ["1.5", "abc"], '"abc"'),
]:
    error(f"cast/{name}", lambda pl, f, t=target: f.t.select(pl.col("a").cast(getattr(pl, t))), "CastError", '"a"', says,
          at="collect", polars="InvalidOperationError", tables={"t": {"a": values}})
error("cast/text to date, two-digit year", lambda pl, f: f.t.select(pl.col("a").str.to_date()), "CastError", '"a"', '"24-02-29"',
      at="collect", tables={"t": {"a": ["24-02-29"]}}, diverges="date-inference")
error("cast/text to date", lambda pl, f: f.t.select(pl.col("a").str.to_date("%Y-%m-%d")), "CastError", '"a"', '"x"',
      at="collect", polars="InvalidOperationError", tables={"t": {"a": ["2024-01-01", "x"]}})

error("cast/text to datetime", lambda pl, f: f.t.select(pl.col("a").str.to_datetime("%Y-%m-%d %H:%M")), "CastError", '"a"', '"x"',
      at="collect", polars="InvalidOperationError", tables={"t": {"a": ["2024-01-01 10:00", "x"]}})
error("cast/text to datetime, not by cast", lambda pl, f: f.t.select(pl.col("a").cast(pl.Datetime)), "TypeMismatchError", ".str.to_datetime()",
      polars="InvalidOperationError", tables={"t": {"a": ["x"]}})
for name, value, polars_raises in [("with a zone", "2024-01-02T03:04:05Z", "ComputeError"), ("with an offset", "2024-01-02 03:04:05+02:00", "ComputeError"),
                                   ("a leap second", "2024-01-02 03:04:60", ())]:
    error(f"cast/text to datetime, {name}", lambda pl, f: f.t.select(pl.col("a").str.to_datetime()), "CastError", '"a"', value,
          at="collect", tables={"t": {"a": [value]}}, polars=polars_raises, diverges=() if polars_raises else "to_datetime-leap-seconds")

# --- filter and unique as expressions ------------------------------------------------------------

for name, query, says in (
    ("filter alone", lambda pl, f: f.t.select(pl.col("units").filter(pl.col("open"))), "aggregate"),
    ("filter within an expression", lambda pl, f: f.t.select((pl.col("units").filter(pl.col("open")) * pl.col("units")).sum()), "filter last"),
    ("unique beside a column", lambda pl, f: f.t.select(pl.col("units").unique(), pl.col("store").first()), "select()"),
):
    error(f"changes the length/{name}", query, "UnsupportedError", says, tables=SALES, diverges="no-lists")
