"""Parquet files in folders such as `year=2026/month=1`: what the folders say, and filters on it."""

import os
import re

import polars
import pyarrow as pa
import pyarrow.compute as pc

from files import ROOT
from harness import case, error, exactly

NULL = "__HIVE_DEFAULT_PARTITION__"


def tree(name, *files, **columns) -> str:
    """A folder with these files, each a path or a pair of one and its columns. Row by row, `x` counts through all files."""
    root = ROOT / "hive" / name
    if not root.exists():
        for i, file in enumerate(files):
            path, table = file if isinstance(file, tuple) else (file, {"x": [3 * i, 3 * i + 1, 3 * i + 2], "s": ["a", None, f"é{i}"], **columns})
            (root / path).parent.mkdir(parents=True, exist_ok=True)
            if isinstance(table, bytes):
                (root / path).write_bytes(table)
            else:
                polars.DataFrame(table).write_parquet(root / path)
    return str(root)


def named(name):
    """A case as the name of a folder, which on Windows may not have some signs, nor end in a space."""
    return re.sub(r'[<>:"\\|?]', lambda m: f"({ord(m[0])})", name.replace("/", " ").replace("*", "all"))


def hive(name, files, query=lambda pl, t: t, below="", options=None, **case_options):
    """`query(pl, t)` on a frame over these files."""
    folder = named(name)
    case(f"hive/{name}", lambda pl, f: query(pl, pl.scan_parquet(tree(folder, *files) + below, **(options(pl) if options else {}))), tables={}, **case_options)


def values(*texts, key="k"):
    return [f"{key}={text}/a.parquet" for text in texts]


# --- Types ---------------------------------------------------------------------------------------

for name, texts in {
    "integers": "0 7 -5 9223372036854775807 -9223372036854775808", "integers that begin with zeros": "01 02 10 007", "integers and null": f"1 {NULL} 3",
    "eight digits": "20240101 20240102", "floats": "1.5 -0.25 1e3 .5 5. +1.5", "infinite floats": "inf -inf NaN 1.5", "integers and floats": "1 2.5", "nan": "nan 1.5",
    "booleans": "true false", "booleans in any case": "TRUE False true", "booleans and an integer": "true 1",
    "dates": "2024-01-02 1969-12-31 2024-02-29", "a date that isn't": "2024-02-30 2024-01-01", "dates and null": f"2024-01-02 {NULL}", "a date and an integer": "2024-01-02 5",
    "times": "2024-01-02%2003%3A04%3A05 1969-12-31%2023%3A59%3A59", "times with T": "2024-01-02T03%3A04 2024-01-02T03%3A04%3A05",
    "milliseconds": "2024-01-02%2003%3A04%3A05.678 2024-01-02%2003%3A04%3A06.001", "microseconds": "2024-01-02%2003%3A04%3A05.000001 1960-01-02%2003%3A04%3A05.999999",
    "fractions of any length": " ".join(f"2024-01-02%2003%3A04%3A05.{'123456789'[:n]}" for n in range(1, 10)),
    "dates and times": "2024-01-02 2024-01-03%2000%3A00%3A00", "texts": "de fr", "texts and integers": "1 b", "a sign in front": "+1 +2", "all null": NULL,
    "the word null": "null 1", "texts and null": f"a {NULL} b", "spaces": "%201 a%20b", "a slash": "a%2Fb %2F", "a percent": "100%25 5%", "plus is no space": "a+b c%2Bd",
    "UTF-8": "日本 %C3%A9 é", "long texts": f"{'x' * 100} {'x' * 99}y", "13 bytes": "abcdefghijklm abcdefghijkln", "an equals sign in code": "a%3Db c",
}.items():
    hive(f"types: {name}", values(*texts.split()))
hive("types: an empty text", values("", "a"))
hive("types: an empty integer", values("", "1"))
hive("types: a null of each kind", [f"i={i}/s={s}/d={d}/a.parquet" for i, s, d in ((1, "a", "2024-01-01"), (NULL, "b", "2024-01-02"), (2, NULL, NULL))])

def with_k(k):
    return lambda t: exactly(x=t["x"], s=t["s"], k=k)(t)


hive("types: beyond Int64", values("9223372036854775808", "1"), diverges="partitions-beyond-int64", expect=with_k(pa.array([1, 1, 1] + [2**63] * 3, pa.uint64())))
hive("types: beyond UInt64", values("99999999999999999999", "1"), diverges="partitions-beyond-int64", expect=with_k(["1"] * 3 + ["9" * 20] * 3))
hive("types: other ways to write dates", values("2024-1-1", "2024-1-2"), diverges="partition-dates-are-iso", expect=with_k(["2024-1-1"] * 3 + ["2024-1-2"] * 3))


# --- Folders -------------------------------------------------------------------------------------

TWO = [f"y={y}/m={m}/{f}.parquet" for y in (2024, 2025, 2026) for m in ("01", "02", "12") for f in "ab"]
ON = lambda pl: {"hive_partitioning": True}  # noqa: E731
OFF = lambda pl: {"hive_partitioning": False}  # noqa: E731

hive("folders", TWO)
hive("folders, with a slash at the end", TWO, below="/")
hive("a folder within", TWO, below="/y=2025")
hive("a folder without partitions", ["b.parquet", "a.parquet", "c/a.parquet", "a-b/x.parquet"])
hive("switched off", TWO, options=OFF)
hive("switched on where there are none", ["a.parquet"], options=ON)
hive("a pattern", TWO, below="/y=*/m=*/*.parquet")
hive("a pattern, switched on", TWO, below="/y=*/m=*/*.parquet", options=ON)
hive("a pattern below a partition, switched on", TWO, below="/y=2025/m=*/*.parquet", options=ON)
hive("one file", TWO, below="/y=2025/m=01/a.parquet")
hive("one file, switched on", TWO, below="/y=2025/m=01/a.parquet", options=ON)
hive("the order of names", [*values(*range(1, 12)), "k=2/B.parquet"])
hive("folders between", ["old/y=1/part/a.parquet", "new/y=2/a.parquet"])
hive("keys in another order", ["a=1/b=2/x.parquet", "b=3/a=4/x.parquet"])
hive("keys in code", ["a%20b=1/x.parquet"])
hive("odd keys", ["日本=1/a b=2/x.parquet", "日本=2/a b=3/x.parquet"])
hive("two equals signs", ["y=1/k=a=b/x.parquet", "y=2/k=c=d/x.parquet"])
hive("a list of files, switched on", TWO, lambda pl, t: pl.scan_parquet([tree("folders", *TWO) + f"/y={y}/m=01/a.parquet" for y in (2026, 2024)], hive_partitioning=True))
hive("a list of files", TWO, lambda pl, t: pl.scan_parquet([tree("folders", *TWO) + f"/y={y}/m=01/a.parquet" for y in (2026, 2024)]))
hive("more files than are kept open", [f"k={i % 7}/{i:03}.parquet" for i in range(200)])

OWN = [("k=1/a.parquet", {"k": [9, 9], "x": [1, 2]}), ("k=2/a.parquet", {"k": [8, None], "x": [3, 4]})]
hive("a column of the files too", OWN)
hive("a column of the files too, filtered", OWN, lambda pl, t: t.filter(pl.col("k") == 2))
hive("a column of the files too, of another type", [("k=1/a.parquet", {"k": ["p"], "x": [1]}), ("k=2/a.parquet", {"k": ["q"], "x": [3]})])
hive("a column of the first file too", [OWN[0], ("k=2/a.parquet", {"x": [3, 4]})])
hive("a column of the first file too, computed with", [OWN[0], ("k=2/a.parquet", {"x": [3, 4]})], lambda pl, t: t.filter(pl.col("x") > 1).select(pl.col("k") + pl.col("x")))
hive("only partitions of a file's columns", [("k=1/a.parquet", {"k": [1, 2]})])

hive("files without rows", [("k=1/a.parquet", {"x": [1]}), ("k=2/a.parquet", {"x": polars.Series([], dtype=polars.Int64)}), ("k=3/a.parquet", {"x": [3]})])
hive("hidden files", [*values(1, 2), ("k=1/.hidden.parquet", {"x": [100], "s": ["no"]}), ("_old/k=5/a.parquet", {"x": [100], "s": ["no"]})],
     diverges="hidden-files-are-skipped", expect=lambda t: t.filter(pc.less(t["x"], 100)))


def hive_error(name, files, cls, *says, options=None, **case_options):
    folder = named("error " + name)
    # An error names a file with the separators of the system.
    says = [re.sub(r"\S+\.parquet", lambda m: m[0].replace("/", os.sep), words) for words in says]
    error(f"hive/{name}", lambda pl, f: pl.scan_parquet(tree(folder, *files), **(options(pl) if options else {})), cls, *says, tables={}, **case_options)


hive_error("a file without the partition", ["k=1/a.parquet", "k=2/a.parquet", "z.parquet"], "ParseError", 'z.parquet is in no folder "k=..."', "k=1/a.parquet is", "hive_partitioning=False",
           polars="ShapeError", diverges="partitions-must-agree")
hive_error("a first file without the partition", ["a.parquet", "k=1/a.parquet"], "ParseError", 'a.parquet is in no folder "k=..."', diverges="partitions-must-agree")
hive_error("a file with another partition", ["a=1/a.parquet", "b=1/a.parquet"], "ParseError", "in no folder", polars="SchemaFieldNotFoundError", diverges="partitions-must-agree")
hive_error("a file with one partition more", ["a=1/a.parquet", "a=2/b=1/a.parquet"], "ParseError", 'a=1/a.parquet is in no folder "b=..."', polars="SchemaFieldNotFoundError", diverges="partitions-must-agree")
hive_error("the same partition twice", ["k=1/k=2/a.parquet"], "ParseError", 'in two folders "k=..."', polars="ShapeError")
hive_error("hive_schema: a name that is no partition", values(1), "ColumnNotFoundError", 'no partition "q"', "partitions: k", options=lambda pl: {"hive_schema": {"k": pl.Int64, "q": pl.Int64}},
           diverges="hive_schema-is-checked")
hive_error("hive_schema: a value that isn't of the type", values(1, "b"), "ParseError", "k=b/a.parquet", "isn't Int64", "pl.String", options=lambda pl: {"hive_schema": {"k": pl.Int64}}, polars="ComputeError")
hive_error("hive_schema: a value out of range", values(1, 300), "ParseError", "'300'", "UInt8", options=lambda pl: {"hive_schema": {"k": pl.UInt8}}, polars="ComputeError")
hive_error("hive_schema: switched off", values(1), "ValueError", "hive_schema", options=lambda pl: {"hive_schema": {"k": pl.Int64}, "hive_partitioning": False}, polars="ComputeError")


# --- hive_schema ---------------------------------------------------------------------------------

for name, texts, ty in [("text", "01 02", "String"), ("Int8", "01 127", "Int8"), ("UInt64", "18446744073709551615 0", "UInt64"), ("Int16", f"1 {NULL}", "Int16"), ("Float64", "1 2", "Float64"),
                        ("Float32", "0.1 2", "Float32"), ("Date", "2024-01-02 2024-01-03", "Date"), ("Datetime", "2024-01-02 2024-01-03", "Datetime"), ("Boolean", "true false", "Boolean"), ("text with nulls", f"{NULL} 2", "String")]:
    hive(f"hive_schema: {name}", values(*texts.split()), options=lambda pl, ty=ty: {"hive_schema": {"k": getattr(pl, ty)}})
hive("hive_schema: with a pattern", TWO, below="/*/*/*.parquet", options=lambda pl: {"hive_schema": {"y": pl.Int32, "m": pl.String}})
hive("hive_schema: a column of the files too", OWN, options=lambda pl: {"hive_schema": {"k": pl.Int16}})


# --- Queries -------------------------------------------------------------------------------------

def small(pl):
    return pl.DataFrame({"y": [2, 7], "n": ["two", "de"]}).lazy()


MIXED = [f"y={y}/c={c}/a.parquet" for y in (1, 2, NULL) for c in ("de", "fr", NULL)]
for name, test in {
    "==": lambda pl, y, c, x: y == 2, "!=": lambda pl, y, c, x: y != 2, "<": lambda pl, y, c, x: y < 2, "both": lambda pl, y, c, x: (y == 2) & (c == "de"), "either": lambda pl, y, c, x: (y == 2) | (c == "de"),
    "not": lambda pl, y, c, x: ~(y == 2), "is_in": lambda pl, y, c, x: y.is_in([2, 5]), "is_null": lambda pl, y, c, x: y.is_null(), "is_not_null": lambda pl, y, c, x: c.is_not_null(),
    "not or null": lambda pl, y, c, x: y.is_null() | (y != 1), "is_between": lambda pl, y, c, x: y.is_between(2, 9), "nothing": lambda pl, y, c, x: y > 5, "everything": lambda pl, y, c, x: y.is_null() | (y < 5),
    "computed": lambda pl, y, c, x: y * 2 + 1 == 5, "text": lambda pl, y, c, x: c.str.starts_with("d"), "with the files": lambda pl, y, c, x: (y == 2) & (x > 10), "or the files": lambda pl, y, c, x: (y == 2) | (x > 20),
    "each with the files": lambda pl, y, c, x: ((y == 1) & (x > 1)) | ((y == 2) & (x < 12)), "compared with the files": lambda pl, y, c, x: x % 3 == y, "a literal": lambda pl, y, c, x: pl.lit(False),
    "fill_null": lambda pl, y, c, x: y.fill_null(0) == 0, "when": lambda pl, y, c, x: pl.when(y == 1).then(c == "de").otherwise(x > 20), "cast": lambda pl, y, c, x: y.cast(pl.String) == "1",
}.items():
    hive(f"filter: {name}", MIXED, lambda pl, t, test=test: t.filter(test(pl, pl.col("y"), pl.col("c"), pl.col("x"))))
for name, query in {
    "only partitions": lambda pl, t: t.select("c", "y"), "one partition, filtered by the other": lambda pl, t: t.filter(pl.col("y") == 1).select("c"),
    "only columns of the files": lambda pl, t: t.select("x"), "files' columns, filtered": lambda pl, t: t.filter(pl.col("c") == "fr").select("s"), "head": lambda pl, t: t.head(4), "tail": lambda pl, t: t.tail(4),
    "filter, head": lambda pl, t: t.filter(pl.col("y") == 2).head(4), "a count": lambda pl, t: t.filter(pl.col("y") == 2).select(pl.len().cast(pl.Int64)),
    "groups": lambda pl, t: t.group_by("y", "c").agg(pl.col("x").sum()), "groups by one": lambda pl, t: t.group_by("c").agg(pl.col("x").max(), pl.col("y").sum()),
    "groups, filtered": lambda pl, t: t.group_by("y").agg(pl.col("x").sum()).filter(pl.col("y") > 1), "groups with a file's column": lambda pl, t: t.group_by("s", "c").agg(pl.col("x").min()),
    "aggregates": lambda pl, t: t.select(pl.col("y").sum(), pl.col("c").max(), pl.col("x").sum()), "sort": lambda pl, t: t.sort("c", "x", descending=[True, False]), "unique": lambda pl, t: t.select("y").unique(),
    "windows": lambda pl, t: t.with_columns(r=pl.col("x").sum().over("y")), "computed": lambda pl, t: t.with_columns(z=pl.col("y") * 100 + pl.col("x"), u=pl.col("c").str.to_uppercase()),
    "renamed": lambda pl, t: t.rename({"y": "x2"}).filter(pl.col("x2") == 1), "computed, then filtered": lambda pl, t: t.with_columns(q=pl.col("y") + 1).filter(pl.col("q") == 2),
    "replaced, then filtered": lambda pl, t: t.with_columns(y=pl.col("x")).filter(pl.col("y") == 2), "dropped": lambda pl, t: t.filter(pl.col("y") == 1).drop("y"),
    "inner join": lambda pl, t: t.join(small(pl), on="y"), "left join": lambda pl, t: t.join(small(pl), on="y", how="left"), "semi join": lambda pl, t: t.join(small(pl), on="y", how="semi"),
    "anti join": lambda pl, t: t.join(small(pl), on="y", how="anti"), "full join": lambda pl, t: t.join(small(pl), on="y", how="full"), "join of small with it": lambda pl, t: small(pl).join(t, on="y"),
    "join with a filtered side": lambda pl, t: t.join(small(pl).filter(pl.col("n") == "two"), on="y"), "join with itself": lambda pl, t: t.filter(pl.col("y") == 1).join(t.filter(pl.col("c") == "de"), on="x"),
    "concat": lambda pl, t: pl.concat([t.filter(pl.col("y") == 2), t.filter(pl.col("c") == "de")]), "join by a text": lambda pl, t: t.join(small(pl), left_on="c", right_on="n", how="left"),
}.items():
    hive(f"query: {name}", MIXED, query)
