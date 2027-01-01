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

frame("filter/not not", lambda pl, f: f.t.filter(~(~pl.col("b").is_null()) | pl.col("s").is_null()))
frame("filter/not not, a comparison", lambda pl, f: f.t.filter(~(~(pl.col("i") > 0)), ~~~pl.col("b")))

for column in ("i", "x", "b", "s", "d"):
    def together(pl, f, by, c=column):
        e = pl.col(c)
        kinds = {"count": e.count().cast(pl.Int64), "min": e.min(), "max": e.max(), "first": e.first(), "last": e.last()} | (
            {"sum": e.sum().cast(pl.Float64), "mean": e.mean()} if c in "ix" else {})
        return f.t.group_by("k").agg(**kinds) if by else f.t.select(**kinds)
    frame(f"agg/all of one column, {column}", lambda pl, f, q=together: q(pl, f, True), shapes=SHAPES, approx={"sum": 1e-12, "mean": 1e-12} if column in "ix" else {})
    frame(f"agg/all of one column in one group, {column}", lambda pl, f, q=together: q(pl, f, False), approx={"sum": 1e-12, "mean": 1e-12} if column in "ix" else {})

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

for how in ("inner", "left", "right", "full", "semi", "anti"):
    frame(f"join {how}/int key", lambda pl, f, how=how: f.t.select("id", "k", "i").join(f.r, on="k", how=how), shapes=SHAPES)
    frame(f"join {how}/string key", lambda pl, f, how=how: f.t.select("id", "s").join(f.r, on="s", how=how))
    frame(f"join {how}/two keys", lambda pl, f, how=how: f.t.select("id", "k", "s").join(f.r, on=["k", "s"], how=how))
    frame(f"join {how}/unique keys", lambda pl, f, how=how: f.t.select("id", "x").join(f.big, on="id", how=how), shapes=SHAPES)
    frame(f"join {how}/small left", lambda pl, f, how=how: f.r.join(f.t.select("k", "id"), on="k", how=how))
    frame(f"join {how}/empty right", lambda pl, f, how=how: f.t.select("id", "k").join(f.r.head(0), on="k", how=how))
    frame(f"join {how}/no key matches",
          lambda pl, f, how=how: f.t.select("id", "k").join(f.r.filter(pl.col("k") == 77), on="k", how=how))
frame("join/right, other names", lambda pl, f: f.t.select("id", "k", "i").join(f.r, left_on="k", right_on="i", how="right"))
frame("join/right, a suffix", lambda pl, f: f.t.select("id", "k", "i").join(f.r, on="k", how="right", suffix="_r"))
# Polars mixes the rows of the columns when it streams, so they are sorted. test_design.py has the order.
for name, columns, on, index in (("integers", ["id", "i", "k"], ["i", "k"], "id"), ("integers and floats", ["id", "s", "i", "x"], ["x", "i"], ["id", "s"]), ("one", ["s", "i"], "s", None),
                                 ("all but the index", ["b", "i", "ts", "k", "s"], None, ["ts", "s", "b"]), ("all", ["d", "k"], "d", None), ("text twice", ["s", "id"], ["s", "s"], "s")):
    frame(f"unpivot/{name}", lambda pl, f, columns=columns, on=on, index=index: f.t.select(columns).unpivot(on, index=index).sort("variable"))
frame("unpivot/integers of two widths", lambda pl, f: f.t.unpivot(["i32", "i"], index="id").sort("variable"))
frame("unpivot/names, and a filter after", lambda pl, f: f.t.unpivot(["i", "k"], index="id", variable_name="which", value_name="what").filter(pl.col("what") > 0).sort("which"))
frame("join cross", lambda pl, f: f.t.select("id", "k").join(f.r, how="cross"))
frame("join/left_on, right_on", lambda pl, f: f.t.select("id", "k").join(f.r, left_on="k", right_on="i", how="left"))
frame("join/suffix", lambda pl, f: f.t.select("k", "i").join(f.r, on="k", suffix="_r"), shapes=("65",))
frame("join/nulls_equal", lambda pl, f: f.t.select("id", "k").join(f.r, on="k", nulls_equal=True), shapes=("65", "all_null"))
frame("join/keys of different widths", lambda pl, f: f.t.select("id", pl.col("k").cast(pl.Int8)).join(f.r, on="k"), shapes=("65",))
frame("join/self", lambda pl, f: f.t.select("id", "i").join(f.t.select("id", "j"), on="id"))
case("join/zeros and NaNs match", lambda pl, f: f.t.join(f.u, on="a", how="left"),
     tables={"t": {"a": [0.0, -0.0, NAN, 1.0, None]}, "u": {"a": [-0.0, NAN, None], "w": [1, 2, 3]}})

HOWS = ("inner", "left", "right", "full", "semi", "anti")
for how in HOWS:
    frame(f"join {how}/empty left", lambda pl, f, how=how: f.t.select("id", "k").head(0).join(f.r, on="k", how=how), shapes=("65",))
    frame(f"join {how}/both empty", lambda pl, f, how=how: f.t.select("id", "s").head(0).join(f.r.head(0), on="s", how=how), shapes=("65",))
    frame(f"join {how}/after filters", lambda pl, f, how=how: (
        f.t.filter(pl.col("i") > 0).select("id", "k", "s").join(f.r.filter(pl.col("i") > 10), on="k", how=how)))
    frame(f"join {how}/nulls_equal, several null keys", lambda pl, f, how=how: (
        f.t.select("id", "k").join(f.t.select("k", "s").head(40), on="k", how=how, nulls_equal=True)), shapes=("65", "1025", "all_null"))
    frame(f"join {how}/nulls_equal, two keys", lambda pl, f, how=how: (
        f.t.select("id", "k", "s").join(f.r, on=["k", "s"], how=how, nulls_equal=True)), shapes=("65", "1025", "all_null"))
    frame(f"join {how}/then other steps", lambda pl, f, how=how: (
        f.t.select("id", "k").join(f.r.select("k", "i"), on="k", how=how).with_columns((pl.col("id") + 1).alias("n")).filter(pl.col("n") > 3).tail(20)))
    # A Boolean and a text of the other side, which have nulls of their own beside those of rows without a match.
    frame(f"join {how}/every dtype beside", lambda pl, f, how=how: f.t.select("id", "k").join(f.t.with_columns(pl.col("id") * 2), on="id", how=how))
for key in ("b", "d", "f", "x", "s", "i8", "i16", "i32", "u8", "u16", "u32", "u64", "f32", "ts", "dur"):
    for how in ("inner", "full"):
        frame(f"join {how}/key {key}", lambda pl, f, k=key, how=how: (
            f.t.select("id", k).join(f.t.select(k, pl.col("id").alias("other")).tail(30), on=k, how=how)), shapes=("65", "1025"))
for a, b in (("i8", "i64"), ("u8", "i16"), ("i32", "u16"), ("u32", "i32"), ("u32", "u64"), ("i64", "u32")):
    names = {"i64": "i"}
    frame(f"join/{a} with {b}", lambda pl, f, a=names.get(a, a), b=names.get(b, b): (
        f.t.select("id", pl.col(a).alias("a")).join(f.t.select(pl.col(b).alias("b"), pl.col("id").alias("other")).head(50), left_on="a", right_on="b", how="semi")),
        shapes=("65", "1025"))
for how in ("left", "full"):
    frame(f"join {how}/keys that are far apart", lambda pl, f, how=how: (
        f.t.select("id", (pl.col("id") * 10**15 - 5 * 10**17).alias("far"))
        .join(f.big.select((pl.col("id") * 10**15 - 5 * 10**17).alias("far"), "w"), on="far", how=how)), shapes=("65", "1025"))
case("join/keys at the ends of their type", lambda pl, f: f.t.join(f.u, on="a", how="full"),
     tables={"t": {"a": [2**63 - 1, -(2**63), 0, -1]}, "u": {"a": [-(2**63), 2**63 - 1, 1], "w": [1, 2, 3]}})
case("join/unsigned keys at the ends of their type", lambda pl, f: f.t.join(f.u, on="a", how="full"),
     tables={"t": {"a": pa.array([2**64 - 1, 0, 2**63], pa.uint64())}, "u": {"a": pa.array([2**63, 2**64 - 1, 1], pa.uint64()), "w": [1, 2, 3]}})
case("join/texts that differ late", lambda pl, f: f.t.join(f.u, on="a", how="left"),
     tables={"t": {"a": ["twelve bytes", "twelve bytes, and more", "twelve bytes, and mor", "", None, "twelve byte"]},
             "u": {"a": ["twelve bytes, and mora", "twelve bytes, and more", "twelve bytes", ""], "w": [1, 2, 3, 4]}})
case("join/texts that only together are the same", lambda pl, f: f.t.join(f.u, on=["a", "b"]),
     tables={"t": {"a": ["ab", "a", ""], "b": ["c", "bc", "abc"], "n": [1, 2, 3]}, "u": {"a": ["a", "", "abc"], "b": ["bc", "abc", ""], "w": [1, 2, 3]}})

# Conditions behind a join that move to one of its sides, and some that mustn't.
LATER = {
    "left": lambda pl: pl.col("i") > 0,
    "right": lambda pl: pl.col("w") > 0,
    "right, null": lambda pl: pl.col("w").is_null(),
    "key": lambda pl: pl.col("k") > 1,
    "same name": lambda pl: pl.col("i_right") > 10,
    "either": lambda pl: ((pl.col("i") > 0) & (pl.col("w") > 1)) | ((pl.col("i") < -5) & (pl.col("w") < 3)),
    "either, one says nothing": lambda pl: (pl.col("i") > 0) | (pl.col("w") > 1),
    "both": lambda pl: (pl.col("i") > 0) & (pl.col("w") > 0) & (pl.col("i") > pl.col("i_right")),
}
for how in ("inner", "left", "full"):
    for name, later in LATER.items():
        frame(f"join {how}/filtered later, {name}", lambda pl, f, how=how, later=later: (
            f.t.select("id", "k", "i").join(f.r.with_columns(w=pl.col("i") // 10 % 5), on="k", how=how).filter(later(pl))), shapes=("65", "1025"))
for how in ("semi", "anti"):
    frame(f"join {how}/filtered later", lambda pl, f, how=how: f.t.select("id", "k").join(f.r, on="k", how=how).filter(pl.col("id") > 9, pl.col("k") < 3))
frame("join cross/filtered later", lambda pl, f: f.t.select("id", "k").join(f.r, how="cross").filter(pl.col("i") > 10, pl.col("id") > 5, pl.col("k") == pl.col("k_right")))
frame("filter/moves through other steps", lambda pl, f: (
    f.t.select("id", "k", "i", "x").sort("i", "id").rename({"i": "k", "k": "i"}).with_columns(y=pl.col("k") + 1, z="i").drop("x").filter(pl.col("z") > 1, pl.col("k") < 5, pl.col("y") > 0)))
# No column of the source is read, so the constants are the first operations there are.
for name, value in {"an int": 1 << 40, "a float": 1.5, "a bool": True, "a text": "a text that is longer than a view"}.items():
    frame(f"with_columns/shifts of {name} that is constant", lambda pl, f, value=value: (
        pl.concat([f.t.select("id"), f.t.select("id").head(5)]).with_columns(c=pl.lit(value)).select(
            down=pl.col("c").shift(3), up=pl.col("c").shift(-2), far=pl.col("c").shift(9999), filled=pl.col("c").shift(1, fill_value=value),
            gone=pl.col("c").shift(1).is_null())), shapes=("0", "1", "65", "1025"))
frame("with_columns/differences of a constant", lambda pl, f: (
    pl.concat([f.t.select("id"), f.t.select("id").head(5)]).with_columns(c=pl.lit(1 << 40)).select(d=pl.col("c").diff(), p=pl.col("c").pct_change())), shapes=("1", "65", "1025"))
frame("filter/behind a window", lambda pl, f: (
    f.t.select("id", "i").sort("id").with_columns(before=pl.col("i").shift(1)).sort("id").filter(pl.col("i") > 0)))
frame("filter/behind a filter that needs all rows", lambda pl, f: (
    f.t.select("id", "x").sort("id").filter(pl.col("x") > pl.col("x").mean()).filter(pl.col("id") > 9)))
frame("filter/behind a slice", lambda pl, f: f.t.select("id", "i").sort("id").head(20).filter(pl.col("i") > 0))
frame("filter/behind a group_by", lambda pl, f: (
    f.t.group_by("k").agg(pl.col("i").sum(), n=pl.col("i").max()).filter(pl.col("k") > 1, pl.col("n") > 2).sort("k")), shapes=("65", "1025"))
frame("filter/a join that is filtered twice", lambda pl, f: (
    f.t.select("id", "k").join(f.r.select("k", "i"), on="k").filter(pl.col("i") > 10).join(f.t.select("id", "j"), on="id").filter(pl.col("j") > 0, pl.col("i") < 14)))
# One side is filtered, so its keys are looked for in the other before that is held. `few` filters less than `fewer`.
KEYS = {"int": ["k"], "id": ["id"], "text": ["s"], "float": ["x"], "two": ["k", "s"], "two ints": ["k", "i"]}
for how in ("inner", "left", "full", "semi", "anti"):
    for name, on in KEYS.items():
        for nulls_equal in (False, True):
            def sides(pl, f, on=on):
                fewer = f.t.select(*on, a=pl.col("id") + 0 if "id" in on else pl.col("id")).filter(pl.col("a") % 3 == 0, pl.col("a") > 5, pl.col("a") < 40)
                few = f.t.select(*on, b=pl.col("id") * 2).filter(pl.col("b") != 7)
                return fewer, few
            label = f"by {name}{', nulls_equal' if nulls_equal else ''}"
            frame(f"join {how}/right side reduced {label}", lambda pl, f, how=how, on=on, eq=nulls_equal, sides=sides: (
                sides(pl, f)[0].join(sides(pl, f)[1], on=on, how=how, nulls_equal=eq)), shapes=("65", "all_null"))
            frame(f"join {how}/left side reduced {label}", lambda pl, f, how=how, on=on, eq=nulls_equal, sides=sides: (
                sides(pl, f)[1].join(sides(pl, f)[0], on=on, how=how, nulls_equal=eq)), shapes=("65", "all_null"))
    frame(f"join {how}/reduced to nothing", lambda pl, f, how=how: (
        f.t.select("id", "k").filter(pl.col("id") < 0).join(f.big.filter(pl.col("w") > 5), on="id", how=how)), shapes=("65", "0"))
    frame(f"join {how}/reduced one after the other", lambda pl, f, how=how: (
        f.r.filter(pl.col("i") == 10).select("k").join(f.t.select("id", "k").filter(pl.col("id") > 3), on="k", how=how)
        .join(f.big.filter(pl.col("w") > 5), left_on="k", right_on="id", how=how)), shapes=("65", "1025"))
    frame(f"join {how}/reduced, keys that are expressions", lambda pl, f, how=how: (
        f.t.select("id", "i").filter(pl.col("id") < 9).join(f.big.filter(pl.col("w") > 5), left_on=pl.col("id") + 30, right_on=pl.col("id").cast(pl.Int32) + 1, how=how)), shapes=("65",))
# The keys of the left side move into what the right side is made of.
DEEP = {
    "groups": lambda pl, t: t.group_by("k", "i").agg(pl.col("x").max(), n=pl.col("id").min()),
    "groups by another key": lambda pl, t: t.group_by("i").agg(pl.col("k").max(), pl.col("id").min()).sort("i"),
    "a join": lambda pl, t: t.select("id", "k", "i").join(t.select("id", "x"), on="id", how="left"),
    "a sorted slice": lambda pl, t: t.select("id", "k", "i").sort("i", "id").head(30),
    "a window": lambda pl, t: t.select("id", "k", "i").sort("id").with_columns(m=pl.col("i").max().over("k"), before=pl.col("id").shift(1)),
    "unique rows": lambda pl, t: t.select("k", "i").unique(["k", "i"]).sort("k", "i"),
    "a new key": lambda pl, t: t.select("id", "k", "i").sort("id").with_columns(k=pl.col("k") % 3),
    "a concat": lambda pl, t: pl.concat([t.select("id", "k", "i"), t.select("id", "k", "i").head(9)]),
}
for how in ("inner", "left", "full", "semi", "anti"):
    for name, deep in DEEP.items():
        for on in (["k"], ["k", "i"]):
            frame(f"join {how}/keys move into {name}, by {' and '.join(on)}", lambda pl, f, how=how, on=on, deep=deep: (
                f.t.select("k", "i", a="id").filter(pl.col("a") % 7 == 0, pl.col("a") > 3, pl.col("a") < 50).join(deep(pl, f.t), on=on, how=how)), shapes=("65", "1025"))


def shared(pl, f):
    return f.t.select("id", "k", "i", "s").filter(pl.col("id") > 2).join(f.r.select("k", "w"), on="k", how="left").with_columns(n=pl.col("i") * 2)


frame("shared/twice", lambda pl, f: shared(pl, f).join(shared(pl, f).group_by("k").agg(m=pl.col("n").max()), on="k"))
frame("shared/each reads other columns", lambda pl, f: (
    shared(pl, f).group_by("k").agg(pl.col("i").sum()).join(shared(pl, f).select("k", "s", "w"), on="k", how="left")))
frame("shared/three times", lambda pl, f: (
    shared(pl, f).select("id", "k").join(shared(pl, f).select("k", "n").head(5), on="k").join(shared(pl, f).select("id", "w"), on="id")))
frame("shared/filtered differently", lambda pl, f: (
    shared(pl, f).filter(pl.col("i") > 0).join(shared(pl, f).filter(pl.col("i") < 0, pl.col("w") == "p").select("k", j="i"), on="k", how="left")), shapes=("65", "1025"))
frame("shared/within what is shared", lambda pl, f: (
    pl.concat([shared(pl, f).sort("n", "id").select("id", "s"), shared(pl, f).sort("n", "id").select("id", "s"), shared(pl, f).select("id", "s")])))
frame("shared/concat of the same", lambda pl, f: (
    pl.concat([f.t.group_by("k").agg(pl.col("i").max()).sort("k")] * 2).sort("k", "i")))
frame("join semi/a key that is an expression", lambda pl, f: f.t.select("id", "i").join(f.r, left_on=pl.col("i") % 5, right_on=pl.col("k") + 1, how="semi"))
frame("join full/keys that are expressions", lambda pl, f: f.t.select("id", "i").join(f.r, left_on=pl.col("i") % 5, right_on=pl.col("k") + 1, how="full"))
frame("join inner/keys that are expressions", lambda pl, f: f.t.select("id", "i").join(f.r, left_on=pl.col("i") % 5, right_on=pl.col("k") + 1))
frame("join/a text that is computed", lambda pl, f: f.t.select("id", "s").join(f.r, left_on=pl.col("s") + "!", right_on=pl.col("s") + "!", how="left"))
case("join/an aggregate among the keys", lambda pl, f: f.t.join(f.u, left_on=pl.col("a").max() - pl.col("a"), right_on="b"),
     tables={"t": {"a": [1, 2, 3, None]}, "u": {"b": [0, 1, 1], "w": [1, 2, 3]}},
     polars_raises=("InvalidOperationError",), diverges="join-keys-may-aggregate", expect=exactly(a=[2, 2, 3], w=[2, 3, 1]))
for how in ("inner", "left"):
    case(f"join {how}/a constant key", lambda pl, f, how=how: f.t.with_columns(a=pl.lit(True)).join(f.r, left_on="a", right_on="b", how=how).select("w"),
         tables={"t": {"a": [1, 2]}, "r": {"b": [True, False, True], "w": [1, 2, 3]}},
         diverges="join-order-with-a-constant-key", expect=exactly(w=[1, 3, 1, 3]))
frame("join/a column of the right side that is a key", lambda pl, f: f.t.select("id", "i").join(f.r, left_on=pl.col("i") % 5, right_on="k").drop("i_right"),
      shapes=("65", "1025"), diverges="join-drops-right-keys", expect=lambda table: table.drop_columns(["k"]))

for how in ("inner", "left", "full"):
    frame(f"join {how}/validate m:1", lambda pl, f, how=how: f.t.select("id", "x").join(f.big, on="id", how=how, validate="m:1"), shapes=("0", "65", "200000"))
    frame(f"join {how}/validate 1:1", lambda pl, f, how=how: f.t.select("id", "x").join(f.big, on="id", how=how, validate="1:1"), shapes=("0", "65", "200000"))
    frame(f"join {how}/validate 1:m", lambda pl, f, how=how: f.big.join(f.t.select("i", "s"), left_on="id", right_on="i", how=how, validate="1:m"), shapes=("65", "200000"))
frame("join/validate doesn't count null keys", lambda pl, f: f.t.select("id", "k").join(f.r.filter(pl.col("w").is_null() | (pl.col("k") != 2)), on="k", validate="m:1"), shapes=("65",))

for how in HOWS:
    case(f"join {how}/a left side without columns", lambda pl, f, how=how: f.t.drop("a").join(f.u, left_on=pl.lit(2), right_on="b", how=how).select(pl.len()),
         tables={"t": {"a": [1, 2, 3]}, "u": {"b": [2, 2, 5]}}, **{"diverges": "counts-are-int64", "expect": retyped(len=pa.int64())})
case("join cross/a left side without columns", lambda pl, f: f.t.drop("a").join(f.u.select("b"), how="cross").sort("b"), tables={"t": {"a": [1, 2, 3]}, "u": {"b": [2, 2, 5]}})
case("join cross/nothing selected on the left", lambda pl, f: f.t.select([]).join(f.u, how="cross"), tables={"t": {"a": [1, 2, 3]}, "u": {"b": [2, 2, 5]}})
frame("join cross/a name twice", lambda pl, f: f.r.join(f.r.select("w", "i"), how="cross", suffix="_2"), shapes=("65",))
frame("join cross/an empty side", lambda pl, f: f.t.select("id").join(f.r.head(0), how="cross"), shapes=("65",))
frame("join/three frames", lambda pl, f: f.t.select("id", "k", "s").join(f.r, on="k", how="left").join(f.big, on="id", how="left").join(f.r.select("s", "i"), on="s", suffix="_2"))
frame("join/after a sort", lambda pl, f: f.t.select("id", "k").sort("k", descending=True).join(f.r.sort("w"), on="k", how="left"))
frame("join/an aggregate after it is about its rows", lambda pl, f: (
    f.t.select("id", "k").filter(pl.col("id") >= pl.col("id").min()).join(f.r, on="k").filter(pl.col("id") == pl.col("id").max())))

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
frame("pipeline/only constants are left", lambda pl, f: f.t.select("k").head(10).with_columns(pl.lit(True).alias("k")))
frame("pipeline/only constants are left after a filter", lambda pl, f: f.t.filter(pl.col("i") > 0).tail(9).select(k=pl.lit("x")).head(3))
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
    "join": lambda pl, t: t.join(t.group_by("k").agg(j=pl.col("id").max()), on="k", how="left"),
    "semi join": lambda pl, t: t.join(t.filter(pl.col("i") > 0).select("k", "i"), on=["k", "i"], how="semi"),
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
case("out/to_numpy of integers", lambda pl, f: f.t.filter(pl.col("a").is_not_null()).select("a").collect().to_numpy(), tables=SMALL)
case("out/to_numpy of integers and null", lambda pl, f: f.t.select("a").collect().to_numpy(), tables=SMALL)
case("out/to_numpy of two types", lambda pl, f: f.t.select("a", "b").collect().to_numpy(), tables=SMALL)
case("out/to_numpy of a slice", lambda pl, f: f.t.select("b").collect().slice(1, 2).to_numpy(), tables=SMALL)
case("out/to_numpy without rows", lambda pl, f: f.t.select("b").collect().head(0).to_numpy(), tables=SMALL)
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

# --- GroupBy.len ---------------------------------------------------------------------------------

frame("group_by/len method", lambda pl, f: f.t.group_by("k").len(), **COUNT)
frame("group_by/len method, two keys", lambda pl, f: f.t.group_by("k", "s").len(None), **COUNT)
frame("group_by/len method, named", lambda pl, f: f.t.group_by("k").len(name="n"), diverges="counts-are-int64", expect=retyped(n=pa.int64()))
frame("group_by/len of a len", lambda pl, f: f.t.group_by("k").len().group_by("len").len("n").sort("len"), diverges="counts-are-int64",
      expect=retyped(len=pa.int64(), n=pa.int64()))
