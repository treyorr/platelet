"""Expressions: arithmetic, comparison, logic, nulls, casts, strings, dates, windows and aggregates."""

import datetime as dt
import functools
import itertools

import pyarrow as pa

from frames import FEW_SHAPES, INF, NAN, SHAPES, shaped
from harness import case, exactly, retyped

from files import from_parquet

F64, F32 = {"z": 1e-12}, {"z": 1e-5}  # for results derived from float sums
MAX, MIN = 2**63 - 1, -(2**63)


def column(name, expr, **options):
    """`expr(pl, c)` as column z, beside the row's id."""
    options.setdefault("shapes", FEW_SHAPES)
    if "tables" in options:
        options["tables"] = {"t": options["tables"]}
        del options["shapes"]
        case(name, lambda pl, f: f.t.select(expr(pl, pl.col).alias("z")), **options)
    else:
        case(name, lambda pl, f: f.t.select("id", expr(pl, pl.col).alias("z")), **options)


def columns(group, exprs, **options):
    for name, expr in exprs.items():
        column(f"{group}/{name}", expr, **options)


# --- Arithmetic ----------------------------------------------------------------------------------

columns("arith", {
    "add": lambda pl, c: c("i") + c("j"),
    "divide by zero": lambda pl, c: c("i") / c("j"),
    "floordiv, zero gives null": lambda pl, c: c("i") // c("j"),
    "mod takes the divisor's sign": lambda pl, c: c("i") % c("j"),
    "negate": lambda pl, c: -c("i"),
}, shapes=SHAPES)
columns("arith", {
    "sub": lambda pl, c: c("i") - c("j"),
    "mul": lambda pl, c: c("i") * c("j"),
    "nested": lambda pl, c: (c("i") + 1) * 2 - c("j") * (c("i") - 3),
    "literal left": lambda pl, c: 10 - c("i"),
    "literal keeps the column's type": lambda pl, c: c("i8") + 1,
    "int with float literal": lambda pl, c: c("i") * 1.5,
    "f32 with float literal": lambda pl, c: c("f32") * 1.5,
    "float add": lambda pl, c: c("f") + c("y"),
    "float mul": lambda pl, c: c("f") * c("j"),
    "float divide": lambda pl, c: c("y") / c("f"),
    "float floordiv": lambda pl, c: c("y") // c("j"),
    "float mod": lambda pl, c: c("y") % c("j"),
    "float special floordiv": lambda pl, c: c("f") // 2,
    "float special mod": lambda pl, c: c("f") % 2,
    "float negate": lambda pl, c: -c("f"),
    "abs int": lambda pl, c: c("i").abs(),
    "abs float": lambda pl, c: c("f").abs(),
    "round": lambda pl, c: (c("y") * 100).round(),
    "round decimals": lambda pl, c: c("y").round(2),
    "round int": lambda pl, c: c("i").round(1),
    "clip": lambda pl, c: c("i").clip(-100, 100),
    "clip float": lambda pl, c: c("f").clip(0, 1),
    "string concat": lambda pl, c: c("s") + "-" + c("s"),
    "date minus date": lambda pl, c: c("d") - c("d").shift(1),
    "datetime plus duration": lambda pl, c: c("ts") + c("dur"),
    "datetime minus datetime": lambda pl, c: c("ts") - c("ts").shift(1),
})
column("arith/round half to even", lambda pl, c: c("a").round(), tables={"a": [0.5, 1.5, 2.5, -0.5, -1.5, 1e20, NAN, None]})
column("arith/signs", lambda pl, c: c("a") // c("b") * 100 + c("a") % c("b"),
       tables={"a": [7, -7, 7, -7, 0], "b": [2, 2, -2, -2, 5]})
column("arith/zero over zero", lambda pl, c: c("a") / 0, tables={"a": [0, 5, -5, None]})

# Every pair of widths that some type here can hold.
NUMBERS = ["i8", "i16", "i32", "i", "u8", "u16", "u32", "u64", "f32", "y"]
SIGNED, UNSIGNED = {"i8", "i16", "i32", "i"}, {"u8", "u16", "u32", "u64"}
for n, a in enumerate(NUMBERS):
    for b in NUMBERS[n:]:
        if not ({a, b} & SIGNED and "u64" in (a, b)):
            column(f"widen/{a} + {b}", lambda pl, c, a=a, b=b: c(a) + c(b), shapes=("65", "all_null"))
            column(f"widen/{a} / {b}", lambda pl, c, a=a, b=b: c(a) / c(b), shapes=("65",))

# --- Comparison and logic ------------------------------------------------------------------------

COMPARE = {
    "==": lambda a, b: a == b, "!=": lambda a, b: a != b, "<": lambda a, b: a < b,
    "<=": lambda a, b: a <= b, ">": lambda a, b: a > b, ">=": lambda a, b: a >= b,
}
for op, apply in COMPARE.items():
    columns(f"compare {op}", {
        "ints": lambda pl, c, apply=apply: apply(c("i"), c("j")),
        "int literal": lambda pl, c, apply=apply: apply(c("k"), 1),
        "float with NaN": lambda pl, c, apply=apply: apply(c("f"), c("f").shift(1)),
        "string literal": lambda pl, c, apply=apply: apply(c("s"), "twelve bytes"),
    })
    columns(f"compare {op}", {
        "int with float": lambda pl, c, apply=apply: apply(c("j"), c("f")),
        "strings": lambda pl, c, apply=apply: apply(c("s"), c("s").shift(1)),
        "bools": lambda pl, c, apply=apply: apply(c("b"), c("b").shift(1)),
        "date literal": lambda pl, c, apply=apply: apply(c("d"), dt.date(1970, 1, 1)),
        "datetime literal": lambda pl, c, apply=apply: apply(c("ts"), dt.datetime(1970, 1, 1)),
    }, shapes=("65", "1025"))

HUGE = pa.table({"a": [2**53 + 1, 2**53, MAX, None], "b": [2.0**53, 2.0**53, 2.0**63, 1.0]})
column("compare exact/==", lambda pl, c: c("a") == c("b"), tables=HUGE,
       diverges="exact-int-float-compare", expect=exactly(z=[False, True, False, None]))
column("compare exact/>", lambda pl, c: c("a") > c("b"), tables=HUGE,
       diverges="exact-int-float-compare", expect=exactly(z=[True, False, False, None]))

columns("logic", {
    "and": lambda pl, c: c("b") & (c("i") > 0),
    "or": lambda pl, c: c("b") | (c("i") > 0),
    "not": lambda pl, c: ~c("b"),
    "mixed": lambda pl, c: ~(c("b") & (c("i") > 0)) | (c("j") == 0),
}, shapes=SHAPES)
TRUTH = pa.table({"a": [True, True, True, False, False, False, None, None, None], "b": [True, False, None] * 3})
column("logic/Kleene and", lambda pl, c: c("a") & c("b"), tables=TRUTH)
column("logic/Kleene or", lambda pl, c: c("a") | c("b"), tables=TRUTH)
columns("logic", {
    "bitwise and": lambda pl, c: c("i") & c("j"),
    "bitwise or": lambda pl, c: c("i") | c("j"),
    "bitwise not": lambda pl, c: ~c("i"),
}, shapes=("65",))

columns("missing", {
    "is_null": lambda pl, c: c("i").is_null(),
    "is_not_null": lambda pl, c: c("s").is_not_null(),
    "fill_null literal": lambda pl, c: c("i").fill_null(0),
}, shapes=SHAPES)
columns("missing", {
    "is_nan": lambda pl, c: c("f").is_nan(),
    "fill_null keeps NaN": lambda pl, c: c("f").fill_null(0.0),
    "fill_null column": lambda pl, c: c("i").fill_null(c("j")),
    "fill_null string": lambda pl, c: c("s").fill_null("none"),
    "fill_nan": lambda pl, c: c("f").fill_nan(0.0),
    "fill_nan to null": lambda pl, c: c("f").fill_nan(None),
    "coalesce": lambda pl, c: pl.coalesce(c("i"), c("j"), 0),
    "coalesce columns by name": lambda pl, c: pl.coalesce("i", "k"),
    "is_in ints": lambda pl, c: c("k").is_in([1, 2, 99]),
    "is_in strings": lambda pl, c: c("s").is_in(["a", "日本", "longer than a string view"]),
    "is_in with null": lambda pl, c: c("k").is_in([1, None]),
    "is_in empty": lambda pl, c: c("k").is_in([]),
    "is_in NaN": lambda pl, c: c("f").is_in([NAN, 0.0]),
    "is_between": lambda pl, c: c("i").is_between(-10, 500),
    "is_between float": lambda pl, c: c("f").is_between(0.0, INF),
    "is_between dates": lambda pl, c: c("d").is_between(dt.date(1970, 1, 1), dt.date(2000, 2, 29)),
})

columns("when", {
    "otherwise": lambda pl, c: pl.when(c("i") > 0).then(c("i")).otherwise(c("j")),
    "no otherwise": lambda pl, c: pl.when(c("i") > 0).then(c("i")),
    "null predicate": lambda pl, c: pl.when(c("b")).then(c("i")).otherwise(0),
    "chain": lambda pl, c: pl.when(c("i") > 500).then(pl.lit("high")).when(c("i") > 0).then(pl.lit("low")).otherwise(c("s")),
    "widens": lambda pl, c: pl.when(c("b")).then(c("i8")).otherwise(c("i32")),
    "int and float": lambda pl, c: pl.when(c("b")).then(c("i")).otherwise(c("y")),
    "guards division": lambda pl, c: pl.when(c("j") != 0).then(c("i") // c("j")).otherwise(-1),
})
column("when/integers alone", lambda pl, c: pl.when(c("b")).then(1).otherwise(0),
       diverges="integers-are-int64", expect=retyped(z=pa.int64()))

EDGE = {"a": [1, MAX, None, MIN, 5], "s": ["1", "x", None, "", "5"]}
columns("when/unselected overflow", {
    "add": lambda pl, c: pl.when(c("a") < 10).then(c("a") + 1).otherwise(0),
    "sub in otherwise": lambda pl, c: pl.when(c("a") < 0).then(0).otherwise(c("a") - 2),
    "mul": lambda pl, c: pl.when(c("a").is_between(0, 10)).then(c("a") * c("a")),
    "negate": lambda pl, c: pl.when(c("a") > MIN).then(-c("a")).otherwise(c("a")),
    "abs": lambda pl, c: pl.when(c("a") == MIN).then(c("a")).otherwise(c("a").abs()),
    "chain": lambda pl, c: pl.when(c("a") == MAX).then(1).when(c("a") > 0).then(c("a") + 1).otherwise(c("a")),
    "nested": lambda pl, c: pl.when(c("a") < 10).then(pl.when(c("a") > 0).then(c("a") * 2).otherwise(7)).otherwise(c("a")),
    "null predicate": lambda pl, c: pl.when(c("a").is_null() & (c("a") > 0)).then(c("a") + 1).otherwise(3),
    "inside a sum": lambda pl, c: pl.when(c("a").is_between(0, 10)).then(c("a") + 1).sum(),
}, tables=EDGE)
column("when/unselected cast", lambda pl, c: pl.when(c("s").is_in(["1", "5"])).then(c("s").cast(pl.Int64)).otherwise(-1),
       tables=EDGE)
case("when/unselected cast in agg", lambda pl, f: f.t.group_by("g").agg(
    pl.when(pl.col("s").is_in(["1", "5"])).then(pl.col("s").cast(pl.Int64)).sum().alias("z")),
    tables={"t": {"g": [1, 1, 2, 2, 2], "s": EDGE["s"]}}, ambiguous="unselected-cast-in-agg", expect=exactly(g=[1, 2], z=[1, 5]))
WHEN = pa.table({"a": [1, 2, 3, None], "big": [7, 7, 7, 7]})
column("when/bare strings are values", lambda pl, c: pl.when(c("a") > 2).then("big").otherwise("small"),
       tables={**{n: WHEN[n] for n in WHEN.column_names}, "small": [0, 0, 0, 0]},
       diverges="strings-are-values", expect=exactly(z=["small", "small", "big", "small"]))

# --- Casts ---------------------------------------------------------------------------------------

for source, targets in {
    "i8": ["Int64", "Float32", "String"], "i": ["Int32", "Int16", "Float64", "Float32", "String", "Boolean"],
    "u8": ["Int8", "UInt64", "Float64"], "u64": ["Int64", "UInt32"], "x": ["Int64", "Float32"],
    "y": ["Int32", "UInt8", "Float32", "String"], "f32": ["Float64", "Int32"], "f": ["String", "Boolean"],
    "b": ["Int64", "UInt8", "Float64", "String"], "s": ["String"], "d": ["String", "Int32"], "ts": ["Date", "String", "Int64"],
    "dur": ["Int64"],
}.items():
    for target in targets:
        column(f"cast/{source} to {target}", lambda pl, c, s=source, t=target: c(s).cast(getattr(pl, t)),
               shapes=("0", "1025", "all_null"))
column("cast/date to datetime", lambda pl, c: c("d").cast(pl.Datetime("us")), shapes=("65",))
column("cast/string to int", lambda pl, c: c("a").cast(pl.Int64), tables={"a": ["1", "+2", "-3", "007", None, str(MAX)]})
column("cast/string to float", lambda pl, c: c("a").cast(pl.Float64), tables={"a": ["1", ".5", "-1e5", "NaN", "inf", None, "0.1"]})
column("cast/float to string", lambda pl, c: c("a").cast(pl.String),
       tables={"a": [1.0, 0.1, 1e20, 1e-7, 1e16, 123456789.125, 1 / 3, 5e-324, 1.7976931348623157e308, -0.0, NAN, -INF, None]})
column("cast/float truncates", lambda pl, c: c("a").cast(pl.Int64), tables={"a": [1.9, -1.9, 0.0, None, 2.0**62]})

# --- Strings and dates ---------------------------------------------------------------------------

columns("str", {
    "contains": lambda pl, c: c("s").str.contains("byte"),
    "contains literal": lambda pl, c: c("s").str.contains("a.", literal=True),
    "contains regex": lambda pl, c: c("s").str.contains("^[ab]+$"),
    "starts_with": lambda pl, c: c("s").str.starts_with("t"),
    "ends_with": lambda pl, c: c("s").str.ends_with("本"),
    "replace is the first match": lambda pl, c: c("s").str.replace("t", "T"),
    "replace literal": lambda pl, c: c("s").str.replace("a.", "*", literal=True),
    "replace regex": lambda pl, c: c("s").str.replace("[aeiou]", "*"),
    "slice": lambda pl, c: c("s").str.slice(1, 3),
    "slice from the end": lambda pl, c: c("s").str.slice(-2),
    "slice past the end": lambda pl, c: c("s").str.slice(20),
    "to_uppercase": lambda pl, c: c("s").str.to_uppercase(),
    "to_lowercase": lambda pl, c: c("s").str.to_lowercase(),
    "strip_chars": lambda pl, c: (" " + c("s") + "\n").str.strip_chars(),
})
LENGTH = {"diverges": "counts-are-int64", "expect": retyped(z=pa.int64())}
column("str/len_chars", lambda pl, c: c("s").str.len_chars(), **LENGTH)
TEXT = {"a": ["ß", "ΑΣ", "İ", "\u00a0x\t", "👨‍👩‍👧", "a.b", "axb", None, ""]}
columns("str unicode", {
    "upper": lambda pl, c: c("a").str.to_uppercase(),
    "lower": lambda pl, c: c("a").str.to_lowercase(),
    "strip": lambda pl, c: c("a").str.strip_chars(),
    "strip set": lambda pl, c: c("a").str.strip_chars("ab"),
    "slice": lambda pl, c: c("a").str.slice(0, 1),
    "dot is any character": lambda pl, c: c("a").str.contains("a.b"),
}, tables=TEXT)
column("str unicode/len", lambda pl, c: c("a").str.len_chars(), tables=TEXT, **LENGTH)
column("str unicode/replace literal", lambda pl, c: c("a").str.replace("a.b", "$0", literal=True), tables=TEXT)
column("str/to_date", lambda pl, c: c("a").str.to_date("%Y-%m-%d"), tables={"a": ["2024-02-29", "1969-12-31", None]})
column("str/to_date format", lambda pl, c: c("a").str.to_date("%d/%m/%Y"), tables={"a": ["29/02/2024", None]})
column("str/to_date inferred", lambda pl, c: c("a").str.to_date(), tables={"a": ["2024-02-29", "1969-12-31", None]})
column("str/to_date inferred, day first", lambda pl, c: c("a").str.to_date(), tables={"a": ["29/2/2024", "1/12/1969", None]})
column("str/to_date inferred, mixed", lambda pl, c: c("a").str.to_date(), tables={"a": ["2024-02-29", "31.12.1969", None]},
       polars_raises=("InvalidOperationError",), diverges="date-inference", expect=exactly(z=[dt.date(2024, 2, 29), dt.date(1969, 12, 31), None]))

STAMPS = ["2024-02-29 13:04:05", "1969-12-31T23:59:59.999999", "2024-01-02 03:04", "2024-01-02", "2024-01-02 03:04:05.123456789", None]
column("str/to_datetime inferred", lambda pl, c: c("a").str.to_datetime(), tables={"a": STAMPS})
for name, format, values in [
    ("with a format", "%d/%m/%Y %H:%M", ["29/02/2024 13:04", "1/12/1969 3:4", None]),
    ("with fractions", "%Y-%m-%d %H:%M:%S%.f", ["2024-01-02 03:04:05.5", "2024-01-02 03:04:05", "2024-01-02 03:04:05.123456789"]),
    ("with %f", "%Y%m%d %H%M%S %f", ["20240102 030405 500000000", "20240102 030405 1"]),
    ("date alone", "%d.%m.%Y", ["02.01.2024", None]),
]:
    column(f"str/to_datetime {name}", lambda pl, c, f=format: c("a").str.to_datetime(f), tables={"a": values})
for name, method, values in [
    ("to_date", "to_date", ["2024-02-29", "x", "2023-02-29", None]),
    ("to_datetime", "to_datetime", ["2024-02-29 01:02:03", "x", "2023-02-29 00:00:00", None]),
]:
    column(f"str/{name} not strict", lambda pl, c, m=method: getattr(c("a").str, m)("%Y-%m-%d %H:%M:%S" if m == "to_datetime" else "%Y-%m-%d", strict=False), tables={"a": values})

for part in ["year", "month", "day", "weekday"]:
    column(f"dt/{part} of date", lambda pl, c, p=part: getattr(c("d").dt, p)())
for part in ["year", "month", "day", "weekday", "hour"]:
    column(f"dt/{part} of datetime", lambda pl, c, p=part: getattr(c("ts").dt, p)())
for every in ["1h", "15m", "1d", "1w", "1mo", "1q", "1y"]:
    column(f"dt/truncate {every}", lambda pl, c, e=every: c("ts").dt.truncate(e))
column("dt/truncate date", lambda pl, c: c("d").dt.truncate("1mo"))

# --- Windows -------------------------------------------------------------------------------------

columns("window", {
    "sum over": lambda pl, c: c("i").sum().over("k"),
    "shift": lambda pl, c: c("i").shift(1),
    "cum_sum": lambda pl, c: c("i").cum_sum(),
}, shapes=SHAPES)
columns("window", {
    "sum over two keys": lambda pl, c: c("i").sum().over("k", "s"),
    "sum over float key": lambda pl, c: c("i").sum().over("f"),
    "max over": lambda pl, c: c("s").max().over("k"),
    "shift over": lambda pl, c: c("i").shift(1).over("k"),
    "cum_sum over": lambda pl, c: c("i").cum_sum().over("k"),
    "rank over": lambda pl, c: c("i").rank().over("k"),
    "share of group": lambda pl, c: c("i") - c("i").min().over("k"),
    "sums over different keys": lambda pl, c: c("i").sum().over("k") - c("i").sum().over("s"),
    "shifts over different keys": lambda pl, c: c("i").shift(1).over("k") - c("i").shift(1).over("b"),
    "median over": lambda pl, c: c("j").median().over("k") + c("j").median(),
    "aggregate of a window": lambda pl, c: (c("i") - c("i").shift(1).over("k")).max().over("s"),
    "shift back": lambda pl, c: c("s").shift(-2),
    "shift too far": lambda pl, c: c("i").shift(300_000),
    "shift fill_value": lambda pl, c: c("i").shift(1, fill_value=0),
    "rank": lambda pl, c: c("i").rank(),
    "rank with NaN": lambda pl, c: c("f").rank(),
})
columns("window", {
    "rank strings": lambda pl, c: c("s").rank("dense"),
    "rank min": lambda pl, c: c("i").rank("min"),
    "rank max": lambda pl, c: c("i").rank("max"),
    "rank ordinal": lambda pl, c: c("i").rank("ordinal"),
    "rank descending": lambda pl, c: c("i").rank("dense", descending=True),
}, diverges="counts-are-int64", expect=retyped(z=pa.int64()))
column("window/cum_sum float", lambda pl, c: c("x").cum_sum(), approx=F64)
column("window/mean over", lambda pl, c: c("y").mean().over("k"), approx=F64)
column("window/len over", lambda pl, c: pl.len().over("k"),
       diverges="counts-are-int64", expect=retyped(z=pa.int64()))
column("window/cum_sum Int32", lambda pl, c: c("i32").cum_sum(),
       diverges="sums-are-64-bit", expect=retyped(z=pa.int64()))
column("window/cum_sum Boolean", lambda pl, c: c("b").cum_sum(),
       diverges="bool-sum-is-int64", expect=retyped(z=pa.int64()))
column("window/max over NaN", lambda pl, c: c("a").max().over("g"), tables={"g": [1, 1, 2], "a": [NAN, 1.0, 2.0]},
       diverges="nan-is-largest", expect=exactly(z=[NAN, NAN, 2.0]))

ORDERED = {
    "cum_sum": lambda e: e.cum_sum(), "cum_min": lambda e: e.cum_min(), "cum_max": lambda e: e.cum_max(), "shift": lambda e: e.shift(1), "diff": lambda e: e.diff(),
    "forward_fill": lambda e: e.forward_fill(), "backward_fill, limit": lambda e: e.backward_fill(1), "first": lambda e: e.first(), "last": lambda e: e.last(),
    "rolling_sum": lambda e: e.rolling_sum(3), "rolling_min": lambda e: e.rolling_min(4, min_samples=1), "rolling_max, center": lambda e: e.rolling_max(4, min_samples=2, center=True),
    "sum": lambda e: e.sum(),
}
columns("window", {f"{name} over, in order": lambda pl, c, f=f: f(c("i")).over("k", order_by=["j", "id"]) for name, f in ORDERED.items()})
columns("window", {f"{name} over all, in order": lambda pl, c, f=f: f(c("i")).over(order_by=["s", "id"], descending=True, nulls_last=True) for name, f in ORDERED.items()})
columns("window", {name: lambda pl, c, f=f: f(c("i")) for name, f in ORDERED.items() if name not in ("first", "last", "sum", "shift", "cum_sum")}, shapes=SHAPES)
columns("window", {
    "rolling_sum over": lambda pl, c: c("i").rolling_sum(2, min_samples=1).over("k"),
    "rolling_sum longer than the table": lambda pl, c: c("i").rolling_sum(300_000, min_samples=1),
    "rolling_sum centered in a long window": lambda pl, c: c("i").rolling_sum(10**12, min_samples=1, center=True),
    "a window of windows": lambda pl, c: c("i").cum_sum().max().over("k", order_by="id") - c("i").shift(1).over("k", order_by="id").rolling_max(3, min_samples=1),
    "cum_max of dates": lambda pl, c: c("d").cum_max(),
    "rolling_min of datetimes": lambda pl, c: c("ts").rolling_min(3, min_samples=1),
    "forward_fill of text": lambda pl, c: c("s").forward_fill(2).over("k", order_by="id"),
    "cum_min Boolean": lambda pl, c: c("b").cum_min(),
})
columns("window", {
    "cum_count": lambda pl, c: c("s").cum_count().over("k"),
    "rank ordinal, in order": lambda pl, c: c("j").rank("ordinal").over("k", order_by="id", descending=True),
}, diverges="counts-are-int64", expect=retyped(z=pa.int64()))
columns("window", {
    "rolling_mean": lambda pl, c: c("x").rolling_mean(3, min_samples=1),
    "rolling_sum float": lambda pl, c: c("x").rolling_sum(5, min_samples=2, center=True).over("k", order_by=["j", "id"]),
    "rolling_mean of integers": lambda pl, c: c("i").rolling_mean(3, min_samples=1).over("k"),
    "pct_change": lambda pl, c: c("x").pct_change(),
}, approx=F64)
column("window/rolling_min of NaN", lambda pl, c: c("a").rolling_min(2), tables={"a": [NAN, NAN, 2.0, 3.0]},
       diverges="nan-is-largest", expect=exactly(z=[None, NAN, 2.0, 2.0]))
column("window/cum_max of NaN", lambda pl, c: c("a").cum_max(), tables={"a": [1.0, NAN, 2.0]},
       diverges="nan-is-largest", expect=exactly(z=[1.0, NAN, NAN]))

# --- Aggregates: every one of them on every dtype, whole-column and grouped ------------------------

AGGREGATES = {
    "sum": lambda e: e.sum(), "mean": lambda e: e.mean(), "median": lambda e: e.median(),
    "quantile": lambda e: e.quantile(0.3, interpolation="linear"), "std": lambda e: e.std(), "var": lambda e: e.var(),
    "min": lambda e: e.min(), "max": lambda e: e.max(), "first": lambda e: e.first(), "last": lambda e: e.last(),
    "count": lambda e: e.count(), "len": lambda e: e.len(), "n_unique": lambda e: e.n_unique(),
}
COUNTS = {"count", "len", "n_unique"}
ANY_TYPE = COUNTS | {"min", "max", "first", "last"}
ALLOWED = {**dict.fromkeys(NUMBERS, set(AGGREGATES)), "b": ANY_TYPE | {"sum", "mean", "median", "std", "var"}, "s": ANY_TYPE,
           "d": ANY_TYPE | {"mean", "median"}, "ts": ANY_TYPE | {"mean", "median"}, "f": ANY_TYPE - {"max"},
           "dur": ANY_TYPE | {"sum", "mean", "median"}}
WIDER_SUM = {"i32": pa.int64(), "u8": pa.uint64(), "u16": pa.uint64(), "u32": pa.uint64()}


def difference(agg, name):
    if agg in COUNTS:
        return {"diverges": "counts-are-int64", "expect": retyped(z=pa.int64())}
    if agg == "sum" and name == "b":
        return {"diverges": "bool-sum-is-int64", "expect": retyped(z=pa.int64())}
    if agg == "sum" and name in WIDER_SUM:
        return {"diverges": "sums-are-64-bit", "expect": retyped(z=WIDER_SUM[name])}
    return {}


for name, allowed in ALLOWED.items():
    for agg in sorted(allowed):
        options = difference(agg, name)
        if agg in ("mean", "std", "var") and name not in ("d", "ts", "dur") or agg == "sum" and name in ("f32", "y"):
            options["approx"] = F32 if name == "f32" else F64
        apply = AGGREGATES[agg]
        temporal_average = name in ("d", "ts", "dur") and agg in ("mean", "median")
        if temporal_average:
            continue  # below, against exact results
        case(f"agg/{agg} of {name}", lambda pl, f, a=apply, n=name: f.t.select(a(pl.col(n)).alias("z")),
             shapes=FEW_SHAPES, **options)
        case(f"group agg/{agg} of {name}", lambda pl, f, a=apply, n=name: f.t.group_by("k").agg(a(pl.col(n)).alias("z")),
             shapes=FEW_SHAPES, **options)

MICROSECONDS = {"d": 86_400_000_000, "ts": 1, "dur": 1}  # in one unit of the column


def exact_average(agg, name, shape, by_k):
    """The averages of a temporal column, computed with Python integers and rounded down."""
    t = shaped(shape)["t"]
    numbers = t[name].cast(pa.int32() if name == "d" else pa.int64()).to_pylist()
    groups = {} if by_k else {None: []}
    for key, value in zip(t["k"].to_pylist() if by_k else [None] * len(numbers), numbers):
        groups.setdefault(key, []).extend([] if value is None else [value * MICROSECONDS[name]])

    def average(values):
        if agg == "median":
            values = sorted(values)[(len(values) - 1) // 2 : len(values) // 2 + 1]
        return sum(values) // len(values) if values else None

    type = pa.duration("us") if name == "dur" else pa.timestamp("us")
    z = pa.array([average(v) for v in groups.values()], pa.int64()).cast(type)
    return pa.table({"k": pa.array(groups, pa.int64()), "z": z} if by_k else {"z": z})


for name in MICROSECONDS:
    for agg in ("mean", "median"):
        for shape in FEW_SHAPES:
            options = {"tables": shaped(shape), "ambiguous": "large-temporal-averages"}
            case(f"agg/{agg} of {name}[{shape}]", lambda pl, f, a=AGGREGATES[agg], n=name: f.t.select(a(pl.col(n)).alias("z")),
                 expect=lambda _, args=(agg, name, shape, False): exact_average(*args), **options)
            case(f"group agg/{agg} of {name}[{shape}]", lambda pl, f, a=AGGREGATES[agg], n=name: f.t.group_by("k").agg(a(pl.col(n)).alias("z")),
                 expect=lambda _, args=(agg, name, shape, True): exact_average(*args), **options)
TIMES = {"Datetime": pa.timestamp("us"), "Duration": pa.duration("us")}
for (kind, type), agg in itertools.product(TIMES.items(), ("mean", "median")):
    for name, values, expected in [("rounds down", [-1, 0], -1), ("beyond 2**53", [2**53 + 1] * 3, 2**53 + 1)]:
        values, expected = (pa.array(v, pa.int64()).cast(type) for v in (values, [expected]))
        case(f"{agg} of {kind}/{name}", lambda pl, f, a=agg: f.t.select(getattr(pl.col("a"), a)()), tables={"t": {"a": values}},
             diverges="temporal-averages-are-exact", expect=exactly(a=expected))
        case(f"{agg} of {kind}/{name}, by group", lambda pl, f, a=agg: f.t.group_by("g").agg(getattr(pl.col("a"), a)()),
             tables={"t": {"g": [7] * len(values), "a": values}},
             diverges="temporal-averages-are-exact", expect=exactly(g=[7], a=expected))
case("mean of Date/rounds down", lambda pl, f: f.t.select(pl.col("a").mean()),
     tables={"t": {"a": pa.array([-1] + [0] * 6, pa.int32()).cast(pa.date32())}}, diverges="temporal-averages-are-exact",
     expect=exactly(a=pa.array([-86_400_000_000 // 7], pa.int64()).cast(pa.timestamp("us"))))

CANCEL = [2**62, 1, -(2**62)]
# Here every split of the rows leaves each 1 beside a 2**62, where Float64 loses it.
CANCEL_LONG = [2**62, 1] * 1000 + [-(2**62)] * 1000
for name, values, why in [("three", CANCEL, {"ambiguous": "mean-of-three-integers"}), ("many", CANCEL_LONG, {"diverges": "integer-means-are-exact"})]:
    data = {"g": [1] * len(values), "a": values}
    write = functools.partial(from_parquet, f"cancel {name}", data)
    case(f"mean of integers/select, {name}", lambda pl, f: f.t.select(pl.col("a").mean()), tables={"t": data}, expect=exactly(a=[1 / 3]), **why)
    case(f"mean of integers/group_by, {name}", lambda pl, f, w=write: pl.scan_parquet(w()).group_by("g").agg(pl.col("a").mean()),
         tables={}, expect=exactly(g=[1], a=[1 / 3]), **why)

ZEROS = {"up": [-0.0, 0.0], "down": [0.0, -0.0], "mixed": [0.0, None, -0.0, 0.0], "long": [0.0] * 70_000 + [-0.0] + [0.0] * 200_000}
for name, zeros in ZEROS.items():
    both = {"g": [i % 2 for i in range(2 * len(zeros))], "a": [z for z in zeros for _ in range(2)]}
    both["a"][1::2] = zeros[::-1]
    write = functools.partial(from_parquet, f"zeros {name}", both)
    zero = {"ambiguous": "sign-of-a-zero-minimum"}
    case(f"min and max of zeros/select, {name}", lambda pl, f: f.t.select(pl.col("a").min(), pl.col("a").max().alias("b")), tables={"t": {"a": zeros}},
         expect=exactly(a=[-0.0], b=[0.0]), **zero)
    case(f"min and max of zeros/group_by, {name}",
         lambda pl, f, w=write: pl.scan_parquet(w()).group_by("g").agg(pl.col("a").min(), pl.col("a").max().alias("b")),
         tables={}, expect=exactly(g=[0, 1], a=[-0.0] * 2, b=[0.0] * 2), **zero)
    case(f"min and max of zeros/over, {name}",
         lambda pl, f: f.t.select(pl.col("a").min().over("g"), pl.col("a").max().over("g").alias("b")), tables={"t": both},
         expect=exactly(a=[-0.0] * len(both["g"]), b=[0.0] * len(both["g"])), **zero)
case("agg/ddof", lambda pl, f: f.t.select(pl.col("i").std(ddof=0).alias("z")), shapes=("1", "65"), approx=F64)
case("agg/len of the frame", lambda pl, f: f.t.select(pl.len()), shapes=SHAPES,
     diverges="counts-are-int64", expect=retyped(len=pa.int64()))
case("agg/len - 1 of an empty frame", lambda pl, f: f.t.select(pl.len() - 1), shapes=("0",),
     diverges="counts-are-int64", expect=exactly(len=[-1]))
case("agg/arithmetic on aggregates", lambda pl, f: f.t.select((pl.col("i").max() - pl.col("i").min()).alias("z")), shapes=FEW_SHAPES)
case("agg/aggregate beside a column", lambda pl, f: f.t.select("id", (pl.col("i") - pl.col("i").max()).alias("z")), shapes=FEW_SHAPES)

SPECIAL = {"k": [1, 1, 2, 2, 3, 3, 4], "a": [1.0, NAN, INF, NAN, 2.0, None, None]}
case("NaN/max", lambda pl, f: f.t.select(pl.col("a").max()), tables={"t": SPECIAL},
     diverges="nan-is-largest", expect=exactly(a=[NAN]))
case("NaN/max by group", lambda pl, f: f.t.group_by("k").agg(pl.col("a").max()), tables={"t": SPECIAL},
     diverges="nan-is-largest", expect=exactly(k=[1, 2, 3, 4], a=[NAN, NAN, 2.0, None]))
case("NaN/max agrees with sort", lambda pl, f: f.t.sort("a").select(pl.col("a").last()), tables={"t": SPECIAL})
for agg in ("min", "median", "n_unique"):
    options = {"diverges": "counts-are-int64", "expect": retyped(a=pa.int64())} if agg == "n_unique" else {}
    case(f"NaN/{agg}", lambda pl, f, a=agg: f.t.group_by("k").agg(getattr(pl.col("a"), a)()), tables={"t": SPECIAL}, **options)
case("NaN/sum and mean", lambda pl, f: f.t.group_by("k").agg(pl.col("a").sum(), pl.col("a").mean().alias("m")), tables={"t": SPECIAL})

FOUR = {"a": [1, 2, 3, 4]}
case("quantile/default is linear", lambda pl, f: f.t.select(pl.col("a").quantile(0.5)), tables={"t": FOUR},
     diverges="quantile-is-linear", expect=exactly(a=[2.5]))
case("quantile/by group", lambda pl, f: f.t.group_by(pl.col("a") > 0).agg(pl.col("a").quantile(0.25).alias("q")), tables={"t": FOUR},
     diverges="quantile-is-linear", expect=exactly(a=[True], q=[1.75]))
case("sum/f32 accumulates in f32 or better", lambda pl, f: f.t.select(pl.col("a").sum()),
     tables={"t": {"a": pa.array([0.5] * 100, pa.float32())}})

# A null's slot holds arbitrary bytes, which must not leak into results or overflow checks.
GARBAGE = pa.Array.from_buffers(pa.int64(), 3, [pa.py_buffer(b"\x05"), pa.py_buffer(b"".join(v.to_bytes(8, "little") for v in (1, MAX, 3)))])
column("nulls/garbage below a null, add", lambda pl, c: c("a") + 1, tables={"a": GARBAGE})
column("nulls/garbage below a null, sum", lambda pl, c: c("a").sum(), tables={"a": GARBAGE})
column("nulls/garbage below a null, max", lambda pl, c: c("a").max(), tables={"a": GARBAGE})
column("arith/largest values that fit", lambda pl, c: (c("a") + c("b")) - c("b"), tables={"a": [MAX - 1, MIN], "b": [1, 0]})

case("literal/alone", lambda pl, f: f.t.select(pl.lit(1).alias("a"), pl.lit("x").alias("b"), pl.lit(0.5).alias("c"), pl.lit(True).alias("d")),
     diverges="integers-are-int64", expect=retyped(a=pa.int64()))

# Partial sums that overflow while the total fits. Polars wraps back to the right total. The long ones put
# the overflow in one morsel and what undoes it in another. test_design.py repeats these per thread count.
LONG = 200_000
half, step = [2**62] * (LONG // 2), [2**62, -(2**62)]
PARTIAL = {
    "up then down": [MAX, MAX, -MAX, -MAX, 5],
    "down then up": [MIN, MIN, MAX, MAX, 7],
    "alternating": [MAX, -MAX, MAX, -MAX, MAX],
    "total is the maximum": [MAX, 1, -1],
    "total is the minimum": [MIN, -1, 1],
    "with nulls": [MAX, None, 1, None, -5],
    "halves of 200000 rows": half + [-v for v in half],
    "alternating in 200000 rows": step * (LONG // 2),
    "undone by the last of 200000 rows": [MAX, 1] + [0] * (LONG - 3) + [-9],
}
for name, values in PARTIAL.items():
    # Group 0 has every value; group 1 sits between its rows, and its total is the row count.
    both = {"g": [0, 1] * len(values), "a": [x for v in values for x in (v, 1)]}
    write = functools.partial(from_parquet, name, both)
    case(f"partial overflow/select, {name}", lambda pl, f: f.t.select(pl.col("a").sum()), tables={"t": {"a": values}})
    case(f"partial overflow/group_by, {name}", lambda pl, f: f.t.group_by("g").agg(pl.col("a").sum()), tables={"t": both})
    case(f"partial overflow/from Parquet, {name}", lambda pl, f, w=write: pl.scan_parquet(w()).group_by("g").agg(pl.col("a").sum()), tables={})
case("literal/broadcasts", lambda pl, f: f.t.select("id", pl.lit("x").alias("b"), pl.lit(dt.date(2024, 1, 1)).alias("c")), shapes=FEW_SHAPES)

# --- filter in an aggregate, and unique ----------------------------------------------------------

FILTERED = {name: AGGREGATES[name] for name in ("sum", "mean", "median", "std", "min", "max", "count", "len", "n_unique")}
for agg, of in FILTERED.items():
    more = difference(agg, "i")
    for name in ("i", "s") if agg in COUNTS or agg in ("min", "max") else ("i",):
        def filtered(pl, of=of, name=name):
            return of(pl.col(name).filter(pl.col("j") > 0)).alias("z")

        approx = F64 if agg in ("std", "mean") else {}
        case(f"filtered/{agg} of {name}", lambda pl, f, e=filtered: f.t.select(e(pl)), approx=approx, **more, shapes=SHAPES)
        case(f"filtered/{agg} of {name} by group", lambda pl, f, e=filtered: f.t.group_by("k").agg(e(pl)), approx=approx, **more, shapes=SHAPES)
case("filtered/over", lambda pl, f: f.t.select("id", z=pl.col("i").filter(pl.col("b")).sum().over("k")), shapes=FEW_SHAPES)
case("filtered/several predicates", lambda pl, f: f.t.group_by("k").agg(pl.col("i").filter(pl.col("b"), pl.col("j") < 2).sum()), shapes=FEW_SHAPES)
case("filtered/a function after it", lambda pl, f: f.t.group_by("k").agg((pl.col("i").filter(pl.col("j") > 0).abs() + 1).max()), shapes=FEW_SHAPES)
case("filtered/by an aggregate", lambda pl, f: f.t.group_by("k").agg(pl.col("i").filter(pl.col("i") > pl.col("i").mean()).min()), shapes=FEW_SHAPES)
case("filtered/overflow where it is left out", lambda pl, f: f.t.select((pl.col("a") + 1).filter(pl.col("a") < MAX).sum()), tables={"t": {"a": [MAX, 1]}})
case("unique/of a column", lambda pl, f: f.t.select(pl.col("k").unique()).sort("k"), shapes=SHAPES)
case("unique/of an expression", lambda pl, f: f.t.select((pl.col("i") % 5).unique().alias("z")).sort("z"), shapes=FEW_SHAPES)
case("unique/then a join", lambda pl, f: f.t.select(pl.col("k").unique()).join(f.r, on="k").sort("k", "i"), shapes=FEW_SHAPES)
case("unique/that no one reads", lambda pl, f: f.t.select(pl.col("k").unique()).select(pl.len()), diverges="counts-are-int64", expect=retyped(len=pa.int64()), shapes=FEW_SHAPES)

# --- Shortcuts -----------------------------------------------------------------------------------

for name in ("sum", "mean", "min", "max"):
    case(f"shortcut/{name}", lambda pl, f, n=name: f.t.select(getattr(pl, n)("i")), shapes=FEW_SHAPES)
    case(f"shortcut/{name} by group", lambda pl, f, n=name: f.t.group_by("k").agg(getattr(pl, n)("i")), shapes=FEW_SHAPES)
case("shortcut/in arithmetic", lambda pl, f: f.t.select((pl.sum("i") / pl.max("j")).alias("z")), shapes=FEW_SHAPES)
case("col/as an attribute", lambda pl, f: f.t.select(pl.col.i, pl.col.s, (pl.col.i + pl.col.j).alias("z")), shapes=FEW_SHAPES)
case("not_/of a column", lambda pl, f: f.t.select(pl.col("b").not_()), shapes=FEW_SHAPES)
case("not_/of text that contains", lambda pl, f: f.t.filter(pl.col("s").str.contains("a.*b").not_()), shapes=FEW_SHAPES)
