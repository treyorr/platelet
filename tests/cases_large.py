"""Inputs large enough to change the algorithm.

platelet cuts a file into units of 262,144 rows, gives up on a unit's hash table when keys are mostly
distinct, and combines units by partition. The 800,000 rows here make four units, with nulls in the
filter, key and value columns, keys of every distribution, and row groups that don't line up with units.
"""

import numpy as np
import polars
import pyarrow as pa
import pyarrow.parquet as pq

from files import kept
from harness import case, retyped

ROWS = 800_000
KEYS = ("few", "many", "skewed", "sorted", "runs", "text_few", "text_many", "text_skewed")
LAYOUTS = {
    "one large page": {"row_group_size": ROWS, "data_page_size": 1 << 30, "use_dictionary": False, "compression": "none"},
    "small groups and pages": {"row_group_size": 20_000, "data_page_size": 4096, "compression": "snappy"},
    "dictionary": {"row_group_size": 300_000, "compression": "zstd"},
    "polars": None,
}


def rows(path, layout):
    rng = np.random.default_rng(800)

    def nulls(values, share=0.1, type=None):
        return pa.array(values, type, mask=rng.random(ROWS) < share)

    few, many = rng.integers(0, 50, ROWS), rng.integers(0, 5_000_000, ROWS)
    skewed = np.where(rng.random(ROWS) < 0.6, 7, many)
    runs = np.repeat(rng.integers(0, 3000, ROWS), rng.integers(1, 400, ROWS))[:ROWS]
    table = pa.table({
        "id": np.arange(ROWS),
        "few": nulls(few), "many": nulls(many, 0.02), "skewed": nulls(skewed), "sorted": np.arange(ROWS) // 3, "runs": nulls(runs, 0.01),
        "text_few": nulls([f"k{x}" for x in few]), "text_many": nulls([f"a longer key {x}" for x in many], 0.02),
        "text_skewed": nulls([f"a longer key {x}" for x in skewed]),
        "f": nulls(rng.integers(0, 100, ROWS), 0.3), "g": nulls(rng.random(ROWS), 0.3),
        "v": nulls(rng.integers(-(10**12), 10**12, ROWS)), "x": rng.random(ROWS), "y": nulls(rng.uniform(1, 2, ROWS)),
    })
    if LAYOUTS[layout] is None:
        polars.from_arrow(table).write_parquet(path)
    else:
        pq.write_table(table, path, **LAYOUTS[layout])


def folders(path):
    """800,000 rows in 40 files, below folders that name two of their columns."""
    rng = np.random.default_rng(802)
    for i in range(40):
        folder = path / f"y={2020 + i // 12}" / f"m={i % 12 + 1:02}"
        folder.mkdir(parents=True)
        pq.write_table(pa.table({"x": rng.random(20_000), "few": rng.integers(0, 50, 20_000)}), folder / "a.parquet")


def matches(path):
    """A table to join: half its keys occur in `many`, some twice, some null."""
    rng = np.random.default_rng(801)
    keys = rng.integers(0, 10_000_000, ROWS)
    pq.write_table(pa.table({"many": pa.array(keys, mask=rng.random(ROWS) < 0.02), "w": np.arange(ROWS)}), path)


def large(name, query, layouts=("dictionary",), **options):
    for layout in layouts:
        case(f"large/{name}, {layout}", lambda pl, f, at=layout: query(pl, pl.scan_parquet(kept(rows, at))), tables={}, **options)


COUNT = {"diverges": "counts-are-int64", "expect": retyped(len=pa.int64(), n=pa.int64())}


def summary(pl, frame, key):
    v, x, y = pl.col("v"), pl.col("x"), pl.col("y")
    return frame.group_by(key).agg(pl.len(), v.sum(), v.count().alias("n"), v.min().alias("low"), v.max().alias("high"), x.sum(), y.mean())


FILTERS = {
    # A null slot reads as 0 or as its neighbour, so each of these keeps rows that a lost null mask lets through.
    "a filter with nulls": lambda c: c("f") < 60,
    "a rare match": lambda c: c("f") == 0,
    "two filters": lambda c: (c("f") != 3) & (c("g") < 0.7),
    "either filter": lambda c: (c("f") > 90) | (c("g") <= 0.2),
    "a filter on text": lambda c: c("text_few") != "k7",
    "a filter on long text": lambda c: c("text_skewed") >= "a longer key 7",
}
for key in KEYS:
    large(f"group_by {key}", lambda pl, t, k=key: summary(pl, t, k), LAYOUTS, approx={"x": 1e-11, "y": 1e-11}, **COUNT)
    large(f"group_by {key} after a filter", lambda pl, t, k=key: summary(pl, t.filter(pl.col("f") < 60), k), LAYOUTS,
          approx={"x": 1e-11, "y": 1e-11}, **COUNT)
for name, keep in FILTERS.items():
    for key in ("few", "text_many"):
        large(f"group_by {key} after {name}", lambda pl, t, k=key, keep=keep: t.filter(keep(pl.col)).group_by(k).agg(pl.col("v").sum(), pl.col("id").min()))
    large(f"filter/{name}", lambda pl, t, keep=keep: t.filter(keep(pl.col)).select("id", "f", "g", "text_few"), LAYOUTS)
large("filter/skips by statistics", lambda pl, t: t.filter(pl.col("sorted") == 200_000).group_by("sorted").agg(pl.col("id").min()), LAYOUTS)
large("group_by two keys", lambda pl, t: t.group_by("few", "text_many").agg(pl.col("v").sum()))
large("group_by three keys", lambda pl, t: t.group_by("few", "text_few", pl.col("f") % 7).agg(pl.col("v").sum(), pl.col("id").min().alias("first")))
# Few combinations at first, and then more and more.
large("group_by growing keys", lambda pl, t: t.group_by((pl.col("id") // 4000).alias("a"), (pl.col("id") // 90_000).alias("b"), "few").agg(
    pl.col("v").sum(), pl.col("id").min().alias("first")))
large("group_by keys that turn out many", lambda pl, t: t.group_by(
    pl.when(pl.col("id") % 262_144 < 100_000).then(pl.col("few")).otherwise(pl.col("many")).alias("a"), "text_few").agg(pl.col("v").sum(), pl.col("x").sum()), approx={"x": 1e-11})
# The same within one unit, whose groups nothing merges afterwards: those found before the keys turned out many must be found again.
START = lambda pl, t: t.head(200_000).with_columns(
    pl.when(pl.col("id") < 40_000).then(pl.col("id") % 10).otherwise(pl.col("id") * 7919 % 701).alias("a"),
    pl.when(pl.col("id") < 40_000).then(pl.col("id") % 7).otherwise(pl.col("id") * 104_729 % 709).alias("b"))
large("group_by keys that turn out many, in one unit", lambda pl, t: START(pl, t).group_by("a", "b").agg(pl.col("v").sum(), pl.col("id").min().alias("first")))
large("window over keys that turn out many, in one unit", lambda pl, t: START(pl, t).select("id", pl.col("id").min().over("a", "b").alias("first")))
large("unique keys that turn out many, in one unit", lambda pl, t: START(pl, t).select("a", "b").unique())
# Sums of small numbers become sums of large ones on the way, and some don't fit 64 bits until the end.
large("sums that grow", lambda pl, t: t.group_by((pl.col("id") % 50).alias("few")).agg(
    pl.when(pl.col("id") % 100_000 < 50_000).then(pl.col("id") % 5 - 2).when(pl.col("id") < 400_000).then(pl.lit(2**58)).otherwise(pl.lit(-(2**58))).sum().alias("s"),
    pl.col("f").sum()))
large("scan/every column", lambda pl, t: t, LAYOUTS)
large("scan/last rows", lambda pl, t: t.tail(1000), LAYOUTS)

for key in ("few", "many", "skewed", "text_many"):
    large(f"sort {key}", lambda pl, t, k=key: t.select("id", k).sort(k))
    large(f"unique {key}", lambda pl, t, k=key: t.select("id", k).unique(k))
large("sort descending, two keys", lambda pl, t: t.select("id", "few", "g").sort("few", "g", descending=[True, False], nulls_last=True))
large("sort after a filter", lambda pl, t: t.filter(pl.col("f") < 60).select("id", "y").sort("y"))
large("unique, two keys", lambda pl, t: t.select("few", "text_skewed").unique())
for key in ("few", "many", "skewed", "text_skewed"):
    large(f"windows over {key}", lambda pl, t, k=key: t.select(
        "id", pl.col("v").sum().over(k), pl.col("f").median().over(k).alias("m"), pl.col("id").shift(1).over(k).alias("before"),
        pl.col("f").cum_sum().over(k).alias("so far"), pl.col("g").rank("ordinal", descending=True).over(k).cast(pl.Int64).alias("place")))
    large(f"ranks over {key}", lambda pl, t, k=key: t.select(
        "id", *(pl.col("f").rank(m).over(k).cast(pl.Float64).alias(m) for m in ("average", "min", "max", "dense"))))
    large(f"medians by {key}", lambda pl, t, k=key: t.group_by(k).agg(
        pl.len().cast(pl.Int64), pl.col("v").median(), pl.col("text_few").n_unique().cast(pl.Int64), pl.col("y").sum()), approx={"y": 1e-11})
    large(f"unique, last of {key}", lambda pl, t, k=key: t.select("id", k).unique(k, keep="last"))
    large(f"unique, once in {key}", lambda pl, t, k=key: t.select("id", k).unique(k, keep="none"))
large("windows of all rows", lambda pl, t: t.select(
    "id", pl.col("id").shift(-300_000).alias("later"), pl.col("f").cum_sum(), pl.col("v").rank("dense").cast(pl.Int64), pl.col("g").median()))
for how in ("inner", "left", "full", "semi", "anti"):
    large(f"join {how}", lambda pl, t, how=how: (
        t.filter(pl.col("f") < 60).select("id", "many").join(pl.scan_parquet(kept(matches)), on="many", how=how)))

    # Every key has 3 rows on the left and 4 on the right, so that units end within keys on all sides.
    large(f"join {how}, several rows of a key on both sides", lambda pl, t, how=how: (
        t.select("id", "sorted").join(t.select((pl.col("id") // 4 + 1000).alias("sorted"), "x"), on="sorted", how=how)))
    large(f"join {how}, several rows of a text", lambda pl, t, how=how: (
        t.select("id", "text_many").join(t.filter(pl.col("f") < 60).select("text_many", "x"), on="text_many", how=how)))
    # 480,000 rows of one key, which is more than a unit.
    large(f"join {how}, one huge key on the right", lambda pl, t, how=how: (
        t.select("id", "skewed").head(5).join(t.select("skewed", "x"), on="skewed", how=how)))
    large(f"join {how}, one huge key on the left", lambda pl, t, how=how: (
        t.select("id", "skewed").join(t.select("skewed", "x").head(5), on="skewed", how=how)))
# The left side is the smaller one, and no key is in it twice.
for how in ("inner", "left", "full"):
    large(f"join {how}, one row each on the left", lambda pl, t, how=how: (
        t.group_by("many").agg(pl.col("id").min().alias("first")).sort("first").head(90_000).join(t.select("many", "x", "id"), on="many", how=how)))
    large(f"join {how}, one row each for a text on the left", lambda pl, t, how=how: (
        t.group_by("text_many").agg(pl.col("id").min().alias("first")).sort("first").tail(200_000).join(t.select("text_many", "x"), on="text_many", how=how)))
    large(f"join {how}, few rows on the left", lambda pl, t, how=how: (
        t.group_by("few").agg(pl.len().cast(pl.Int64).alias("n")).sort("few").tail(20).join(t.select("few", "id"), on="few", how=how)))
    large(f"join {how}, one row each for two keys on the left", lambda pl, t, how=how: (
        t.filter(pl.col("f") < 20).select("id", "many", "few").join(t.select("id", "few", "x").filter(pl.col("few") < 40), on=["id", "few"], how=how)))
large("join, two keys", lambda pl, t: t.select("id", "many", "text_many").join(t.select("many", "text_many", "x", "text_few").tail(500_000), on=["many", "text_many"], how="left"))
large("join, columns of every kind", lambda pl, t: t.select("id", "v").join(t.filter(pl.col("f") < 60), on="id", how="left"))
