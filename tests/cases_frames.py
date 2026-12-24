"""Frame methods, and pipelines that chain them."""

import datetime as dt

import pyarrow as pa

from frames import FEW_SHAPES, INF, NAN, SHAPES, shaped
from files import from_parquet
from harness import case, exactly, retyped

COUNT = {"diverges": "counts-are-int64", "expect": retyped(len=pa.int64())}


def frame(name, query, shapes=FEW_SHAPES, **options):
    case(name, query, shapes=shapes, **options)


# --- Rows and columns ----------------------------------------------------------------------------

frame("select/every dtype", lambda pl, f: f.t, shapes=SHAPES)
frame("select/order", lambda pl, f: f.t.select("s", "id", pl.col("k")))
frame("select/keyword", lambda pl, f: f.t.select("id", double=pl.col("i") * 2))
frame("select/a keyword renames", lambda pl, f: f.t.select(total="i"))
frame("with_columns/a keyword copies", lambda pl, f: f.t.select("id", "i").with_columns(x="i"))
frame("select/leftmost name", lambda pl, f: f.t.select(pl.col("i") + pl.col("j"), 1 + pl.col("x")), shapes=("65",))
frame("with_columns/add and replace", lambda pl, f: f.t.with_columns(pl.col("i") + 1, (pl.col("i") * 2).alias("new")))
frame("with_columns/sees the old columns", lambda pl, f: f.t.with_columns(pl.col("j").alias("i"), pl.col("i").alias("j")).select("i", "j"))
frame("drop", lambda pl, f: f.t.drop("i", "s"))
frame("rename", lambda pl, f: f.t.rename({"i": "j", "j": "i"}).select("i", "j", "k"))

frame("filter/int", lambda pl, f: f.t.filter(pl.col("i") > 0), shapes=SHAPES)
frame("filter/string", lambda pl, f: f.t.filter(pl.col("s") == "longer than a string view"))
frame("filter/null predicate drops", lambda pl, f: f.t.filter(~pl.col("b")))
frame("filter/several predicates", lambda pl, f: f.t.filter(pl.col("i") > 0, pl.col("j") != 0))
frame("filter/nothing matches", lambda pl, f: f.t.filter(pl.col("i") > 10**6), shapes=SHAPES)
frame("filter/everything matches", lambda pl, f: f.t.filter(pl.col("id") >= 0), shapes=SHAPES)
frame("filter/on an aggregate", lambda pl, f: f.t.filter(pl.col("x") > pl.col("x").max() * 0.5))

for n in (0, 1, 5, 64, 1024, 300_000):
    frame(f"head {n}", lambda pl, f, n=n: f.t.select("id", "s").head(n))
    frame(f"tail {n}", lambda pl, f, n=n: f.t.select("id", "s").tail(n))
for offset, length in ((0, 3), (60, 10), (1000, 100), (-5, 2), (-5, None), (10**6, 5), (3, 0)):
    frame(f"slice {offset}, {length}", lambda pl, f, o=offset, n=length: f.t.select("id", "s").slice(o, n))
frame("head/after filter", lambda pl, f: f.t.filter(pl.col("i") > 0).head(100))
frame("filter/after head", lambda pl, f: f.t.head(100).filter(pl.col("i") > 0))

# --- Sort ----------------------------------------------------------------------------------------

for key in ("i", "s", "f", "b", "d", "ts", "u64", "f32"):
    frame(f"sort/{key}", lambda pl, f, k=key: f.t.select("id", k).sort(k), shapes=SHAPES if key in "is" else FEW_SHAPES)
    frame(f"sort/{key} descending", lambda pl, f, k=key: f.t.select("id", k).sort(k, descending=True))
frame("sort/nulls last", lambda pl, f: f.t.sort("k", nulls_last=True))
frame("sort/descending, nulls last", lambda pl, f: f.t.sort("k", descending=True, nulls_last=True))
frame("sort/two keys", lambda pl, f: f.t.sort("k", "s"))
frame("sort/mixed directions", lambda pl, f: f.t.sort("k", "f", descending=[True, False]))
frame("sort/list of keys", lambda pl, f: f.t.sort(["b", "k"], descending=[False, True], nulls_last=[True, False]))
frame("sort/expression", lambda pl, f: f.t.sort(pl.col("i").abs()))
frame("sort/then head", lambda pl, f: f.t.sort("i").head(10))
LONG = {"id": range(400), "s": [None if i % 13 == 0 else "a prefix they share " * (i % 5 * 4) + str(i * 7919 % 101) for i in range(400)]}
frame("sort/long texts", lambda pl, f: f.t.sort("s"), tables={"t": LONG})
frame("sort/long texts descending", lambda pl, f: f.t.sort("s", descending=True, nulls_last=True), tables={"t": LONG})
frame("sort/twice is stable", lambda pl, f: f.t.sort("i").sort("k"))

# --- Unique --------------------------------------------------------------------------------------

for key in ("k", "s", "f", "b", "d"):
    frame(f"unique/{key}", lambda pl, f, k=key: f.t.select(k).unique())
frame("unique/subset", lambda pl, f: f.t.unique("k"))
frame("unique/two columns", lambda pl, f: f.t.unique(["k", "s"]), shapes=SHAPES)
frame("unique/keep last", lambda pl, f: f.t.unique("k", keep="last"))
frame("unique/keep none", lambda pl, f: f.t.unique(["k", "s", "b"], keep="none"))

# --- Group by ------------------------------------------------------------------------------------


def shows_the_first_zero(shape):
    """Polars' result, with the zero among the keys that the column has first."""

    def expect(table):
        zero = next((x for x in shaped(shape)["t"]["f"].to_pylist() if x == 0), None)
        return table.set_column(0, "f", pa.array([zero if x == 0 else x for x in table["f"].to_pylist()], table["f"].type))

    return expect


for key in ("k", "s", "b", "d", "f", "i32", "ts"):
    query = lambda pl, f, k=key: f.t.group_by(k).agg(pl.col("i").sum(), pl.col("id").first())  # noqa: E731
    if key == "f":
        for shape in SHAPES:
            frame("group_by/f", query, shapes=(shape,), ambiguous="negative-zero-among-keys", expect=shows_the_first_zero(shape))
    else:
        frame(f"group_by/{key}", query, shapes=SHAPES)
frame("group_by/len", lambda pl, f: f.t.group_by("k").agg(pl.len()), **COUNT)
frame("group_by/two keys", lambda pl, f: f.t.group_by("k", "s").agg(pl.col("i").sum()), shapes=SHAPES)
frame("group_by/four keys", lambda pl, f: f.t.group_by("s", "u8", "b", "d").agg(pl.col("i").min()))
frame("group_by/key expression", lambda pl, f: f.t.group_by((pl.col("i") % 7).alias("m")).agg(pl.col("i").max()))
frame("group_by/aggregate of expression", lambda pl, f: f.t.group_by("k").agg((pl.col("i") * pl.col("j")).sum().alias("z")))
frame("group_by/expression of aggregates",
      lambda pl, f: f.t.group_by("k").agg((pl.col("i").max() - pl.col("i").min()).alias("range"), pl.col("s").last()))
frame("group_by/keyword", lambda pl, f: f.t.group_by("k").agg(top=pl.col("i").max()))
frame("group_by/float sum", lambda pl, f: f.t.group_by("s").agg(pl.col("x").sum(), pl.col("y").mean()), approx={"x": 1e-12, "y": 1e-12})
frame("group_by/then filter", lambda pl, f: f.t.group_by("k").agg(pl.col("i").sum()).filter(pl.col("i") > 0))
frame("group_by/then sort", lambda pl, f: f.t.group_by("s").agg(pl.col("i").sum()).sort("s"))
case("group_by/zeros and NaNs are one group each", lambda pl, f: f.t.group_by("a").agg(pl.col("v").sum()),
     tables={"t": {"a": [0.0, NAN, -0.0, None, -NAN, INF, None], "v": [1, 2, 3, 4, 5, 6, 7]}})
case("group_by/negative zero in two keys", lambda pl, f: f.t.group_by("a", "g").agg(pl.col("v").sum()),
     tables={"t": {"a": [-0.0, 0.0, 1.0], "g": [1, 1, 1], "v": [1, 2, 3]}}, ambiguous="negative-zero-among-keys",
     expect=exactly(a=[-0.0, 1.0], g=[1, 1], v=[3, 3]))

# --- Joins ---------------------------------------------------------------------------------------

for how in ("inner", "left", "full", "semi", "anti"):
    frame(f"join {how}/int key", lambda pl, f, how=how: f.t.select("id", "k", "i").join(f.r, on="k", how=how), shapes=SHAPES)
    frame(f"join {how}/string key", lambda pl, f, how=how: f.t.select("id", "s").join(f.r, on="s", how=how))
    frame(f"join {how}/two keys", lambda pl, f, how=how: f.t.select("id", "k", "s").join(f.r, on=["k", "s"], how=how))
    frame(f"join {how}/unique keys", lambda pl, f, how=how: f.t.select("id", "x").join(f.big, on="id", how=how), shapes=SHAPES)
    frame(f"join {how}/small left", lambda pl, f, how=how: f.r.join(f.t.select("k", "id"), on="k", how=how))
    frame(f"join {how}/empty right", lambda pl, f, how=how: f.t.select("id", "k").join(f.r.head(0), on="k", how=how))
    frame(f"join {how}/no key matches",
          lambda pl, f, how=how: f.t.select("id", "k").join(f.r.filter(pl.col("k") == 77), on="k", how=how))
frame("join cross", lambda pl, f: f.t.select("id", "k").join(f.r, how="cross"))
frame("join/left_on, right_on", lambda pl, f: f.t.select("id", "k").join(f.r, left_on="k", right_on="i", how="left"))
frame("join/suffix", lambda pl, f: f.t.select("k", "i").join(f.r, on="k", suffix="_r"), shapes=("65",))
frame("join/nulls_equal", lambda pl, f: f.t.select("id", "k").join(f.r, on="k", nulls_equal=True), shapes=("65", "all_null"))
frame("join/keys of different widths", lambda pl, f: f.t.select("id", pl.col("k").cast(pl.Int8)).join(f.r, on="k"), shapes=("65",))
frame("join/self", lambda pl, f: f.t.select("id", "i").join(f.t.select("id", "j"), on="id"))
case("join/zeros and NaNs match", lambda pl, f: f.t.join(f.u, on="a", how="left"),
     tables={"t": {"a": [0.0, -0.0, NAN, 1.0, None]}, "u": {"a": [-0.0, NAN, None], "w": [1, 2, 3]}})

# --- Concat --------------------------------------------------------------------------------------

frame("concat/two", lambda pl, f: pl.concat([f.t, f.t]))
frame("concat/with an empty frame", lambda pl, f: pl.concat([f.t.head(0), f.t, f.t.head(3)]))
frame("concat/one", lambda pl, f: pl.concat([f.t]), shapes=("65",))
case("concat/different widths", lambda pl, f: pl.concat([f.t, f.u]),
     tables={"t": {"a": pa.array([1, None], pa.int32())}, "u": {"a": [2**40]}},
     polars_raises=("InvalidOperationError",), diverges="concat-widens", expect=exactly(a=[1, None, 2**40]))

# --- Pipelines -----------------------------------------------------------------------------------

frame("pipeline/spike", lambda pl, f: f.t.filter(pl.col("x") > 0.5).group_by("k").agg(pl.col("x").sum().alias("v_sum"), pl.len()),
      shapes=SHAPES, approx={"v_sum": 1e-12}, **COUNT)
frame("pipeline/join, group, sort", lambda pl, f: (
    f.t.join(f.r, on="k", how="left")
    .with_columns(pl.col("w").fill_null("none"))
    .group_by("w").agg(pl.col("i").sum(), pl.col("i_right").max())
    .sort("w", descending=True)))
frame("pipeline/top rows of each group", lambda pl, f: (
    f.t.with_columns(pl.col("i").rank("ordinal", descending=True).over("k").alias("n"))
    .filter(pl.col("n") <= 2).select("k", "i", "n").sort("k", "n")),
      diverges="counts-are-int64", expect=retyped(n=pa.int64()))
frame("pipeline/unused columns", lambda pl, f: f.t.with_columns((pl.col("i") // 0).alias("bad")).group_by("s").agg(pl.col("i").max()).select("i"))
frame("pipeline/a frame used twice", lambda pl, f: (
    lambda g: g.join(g.group_by("k").agg(pl.col("i").max().alias("top")), on="k").filter(pl.col("i") == pl.col("top")))(f.t.select("k", "i", "id")))

# The same expression before and after a step that changes what it means.
AGAIN = {
    "filter": lambda pl, t: t.filter(pl.col("id") > pl.col("id").mean()),
    "two filters": lambda pl, t: t.filter(pl.col("id") * 3 > pl.len()).filter(pl.col("id") * 2 > pl.len()),
    "head": lambda pl, t: t.head(7),
    "sort": lambda pl, t: t.sort("i", "id", descending=True, nulls_last=True),
    "unique": lambda pl, t: t.unique("i", keep="first").sort("id"),
    "another column": lambda pl, t: t.with_columns(pl.col("id") * 2 + 1),
    "another key": lambda pl, t: t.with_columns(pl.col("id") % 3 == 0).with_columns(k=pl.col("id")),
    "rename": lambda pl, t: t.rename({"id": "k", "k": "id"}),
    "select": lambda pl, t: t.select("t", "o", "c", "i", id="k", k="id"),
}
for name, step in AGAIN.items():
    def again(pl, f, step=step, name=name):
        def known(a, b, c):
            return (pl.col("id").cast(pl.Int64).sum().alias(a), pl.col("id").cast(pl.Int64).sum().over("k").alias(b), pl.col("id").cast(pl.Int64).cum_sum().over("k").alias(c))
        return step(pl, f.t.select("id", "k", "i").with_columns(*known("t", "o", "c"))).with_columns(*known("t2", "o2", "c2"))
    frame(f"again/{name}", again)
frame("again/group_by", lambda pl, f: f.t.filter(pl.col("id") > pl.col("id").mean()).group_by("k").agg((pl.col("id") - pl.col("id").mean()).max(), pl.len()), **COUNT)

# --- Leaving the library -------------------------------------------------------------------------

SMALL = {"t": {"a": [1, 2, None], "b": [0.5, NAN, -0.0], "s": ["x", None, ""], "d": [dt.date(2024, 1, 1), None, dt.date(1969, 1, 1)]}}
case("out/rows", lambda pl, f: f.t.collect().rows(), tables=SMALL)
case("out/item", lambda pl, f: f.t.select(pl.col("a").sum()).collect().item(), tables=SMALL)
case("out/len", lambda pl, f: len(f.t.filter(pl.col("a") > 1).collect()), tables=SMALL)
case("out/columns", lambda pl, f: f.t.collect().columns, tables=SMALL)
case("out/schema", lambda pl, f: [(n, str(t)) for n, t in f.t.select("a", "b", "s", "d").collect().schema.items()], tables=SMALL)
case("out/to_numpy", lambda pl, f: f.t.select("b").collect().to_numpy(), tables=SMALL)
case("out/to_dict", lambda pl, f: f.t.collect().to_dict(), tables=SMALL,
     diverges="to-dict-gives-lists", expect=lambda d: {k: v.to_list() for k, v in d.items()})
MOMENTS = [0, -1, 1_700_000_000_123, None]
for unit, factor in (("ms", 1), ("ns", 1000)):
    values = pa.array([v and v * factor for v in MOMENTS], pa.int64()).cast(pa.timestamp(unit))
    options = {"diverges": "times-are-microseconds", "expect": retyped(a=pa.timestamp("us"))}
    case(f"in/from_arrow {unit}", lambda pl, f: f.t, tables={"t": {"a": values}}, **options)
    case(f"in/parquet {unit}", lambda pl, f, u=unit, v=values: pl.scan_parquet(from_parquet(u, {"a": v})), tables={}, **options)
case("in/DataFrame of a dict", lambda pl, f: pl.DataFrame({"a": [1, None], "b": [1.5, 2.0], "s": ["x", None], "t": [True, None],
                                                         "d": [dt.date(2024, 1, 1), None], "u": [dt.datetime(2024, 1, 1, 2), None]}))
