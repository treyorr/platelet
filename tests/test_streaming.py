"""Joins that hold only one side, and sorts that hold only the first rows. Each answer is compared with that of Polars, and a memory limit shows what is held."""

import datetime as dt
import pathlib
import random
import tempfile

import numpy as np
import polars
import pyarrow as pa
import pyarrow.parquet as pq
import pytest

from compare import compare, to_table
from harness import IN_MEMORY, import_platelet
from test_engine import run


@pytest.fixture(scope="module")
def pl():
    return import_platelet()


def gaps(r, values, share):
    return pa.array(values, mask=r.random(len(values)) < share)


@pytest.fixture(scope="module", params=[0, 1, 2])
def files(request, tmp_path_factory):
    """Many lines, and three smaller tables that they refer to: by a number, by a text, and by two numbers of which one is negative."""
    r = np.random.default_rng(request.param)
    folder = tmp_path_factory.mktemp("star")
    n, parts, shops = 200_000, 3_000, 40
    share = [0.0, 0.02, 0.2][request.param]
    names = [f"a shop with a long name {i % 25}" if i % 3 else f"s{i % 7}" for i in range(shops)]
    lines = pa.table({
        "row": np.arange(n), "part": gaps(r, r.integers(-20, parts + 20, n), share),
        "shop": pa.array([f"key {i}" for i in range(shops + 3)]).take(gaps(r, r.integers(0, shops + 3, n), share)),
        "a": gaps(r, r.integers(-5, 30, n).astype("int32"), share), "b": gaps(r, r.integers(0, 50, n).astype("int16"), share),
        "x": gaps(r, np.where(r.random(n) < 0.01, np.nan, r.random(n).round(4)), share), "qty": r.integers(1, 50, n)})
    ids = r.permutation(parts)
    parts = pa.table({"id": ids, "kind": gaps(r, np.array([f"kind {i % 11}" for i in range(parts)]), share), "size": gaps(r, ids % 17, share),
                      "ok": gaps(r, ids % 2 == 0, share), "day": pa.array((ids % 400).astype("int32")).cast(pa.date32()), "f": gaps(r, (ids % 9) / 4 - 1, share)})
    shops = pa.table({"key": [f"key {i}" for i in range(shops)], "name": gaps(r, np.array(names), share), "city": [f"city {i % 6}" for i in range(shops)]})
    pairs = [(a, b) for a in range(-5, 25) for b in range(0, 50, 2)]
    pairs = pa.table({"pa": pa.array([a for a, _ in pairs], pa.int64()), "pb": pa.array([b for _, b in pairs], pa.int32()), "cost": [a * 100 + b for a, b in pairs]})
    out = {}
    for name, t in (("lines", lines), ("parts", parts), ("shops", shops), ("pairs", pairs)):
        out[name] = folder / f"{name}.parquet"
        pq.write_table(t, out[name], row_group_size=30_000)
    return out


class Star:
    def __init__(self, pl, files):
        for name, path in files.items():
            setattr(self, name, pl.scan_parquet(path))


def both(pl, files, query):
    with IN_MEMORY.session():
        want = to_table(query(polars, Star(polars, files)).collect())
    # platelet counts in Int64, see tests/divergences.py.
    want = want.cast(pa.schema([pa.field(f.name, pa.int64() if f.type == pa.uint32() else f.type) for f in want.schema]))
    got = to_table(query(pl, Star(pl, files)).collect())
    compare(want, got, approx={f.name: 1e-9 for f in want.schema if pa.types.is_floating(f.type)})


QUERIES = {
    "inner": lambda pl, t: t.lines.join(t.parts, left_on="part", right_on="id"),
    "left": lambda pl, t: t.lines.join(t.parts, left_on="part", right_on="id", how="left"),
    "text key": lambda pl, t: t.lines.join(t.shops, left_on="shop", right_on="key"),
    "text key, left": lambda pl, t: t.lines.join(t.shops, left_on="shop", right_on="key", how="left"),
    "two keys": lambda pl, t: t.lines.join(t.pairs, left_on=["a", "b"], right_on=["pa", "pb"]),
    "two keys, left": lambda pl, t: t.lines.join(t.pairs, left_on=["a", "b"], right_on=["pa", "pb"], how="left"),
    "null keys": lambda pl, t: t.lines.join(t.parts.select(pl.when(pl.col("id") == 5).then(None).otherwise(pl.col("id")).alias("id"), "kind"), left_on="part", right_on="id", nulls_equal=True),
    "null keys, left": lambda pl, t: t.lines.join(t.parts.select(pl.when(pl.col("id") == 5).then(None).otherwise(pl.col("id")).alias("id"), "kind"), left_on="part", right_on="id", how="left", nulls_equal=True),
    "a filtered side": lambda pl, t: t.lines.join(t.parts.filter(pl.col("size") < 3), left_on="part", right_on="id").select("row", "kind", "size", "ok"),
    "a side of one row": lambda pl, t: t.lines.join(t.parts.filter(pl.col("id") == 7), left_on="part", right_on="id", how="left").select("row", "kind"),
    "a side without rows": lambda pl, t: t.lines.join(t.parts.filter(pl.col("id") < 0), left_on="part", right_on="id", how="left").select("row", "kind", "day", "f", "ok"),
    "a side without rows, inner": lambda pl, t: t.lines.join(t.parts.filter(pl.col("id") < 0), left_on="part", right_on="id").select("row", "kind"),
    "three joins": lambda pl, t: t.lines.join(t.parts, left_on="part", right_on="id").join(t.shops, left_on="shop", right_on="key", how="left").join(t.pairs, left_on=["a", "b"], right_on=["pa", "pb"], how="left"),
    "a join by what a join found": lambda pl, t: t.lines.join(t.parts, left_on="part", right_on="id").join(t.pairs.select("cost", other="pa").unique("cost"), left_on="size", right_on="cost", how="left"),
    "a filter on both": lambda pl, t: t.lines.join(t.parts, left_on="part", right_on="id").filter((pl.col("size") * 2 > pl.col("a")) | pl.col("kind").str.ends_with("3") | pl.col("ok")),
    "computed from both": lambda pl, t: t.lines.join(t.parts, left_on="part", right_on="id", how="left").with_columns(y=pl.col("x") * pl.col("f") + pl.col("size"), k=pl.col("kind").str.to_uppercase()),
    "groups by a text": lambda pl, t: t.lines.join(t.parts, left_on="part", right_on="id").group_by("kind").agg(pl.col("qty").sum(), pl.len(), pl.col("a").max(), pl.col("day").min()).sort("kind"),
    "groups by a text, left": lambda pl, t: t.lines.join(t.parts, left_on="part", right_on="id", how="left").group_by("kind").agg(pl.col("qty").sum(), pl.len()).sort("kind"),
    "groups by several": lambda pl, t: t.lines.join(t.parts, left_on="part", right_on="id").join(t.shops, left_on="shop", right_on="key").group_by("kind", "a", "name", "size", "city").agg(pl.col("qty").sum()),
    "groups by several of one": lambda pl, t: t.lines.join(t.shops, left_on="shop", right_on="key").group_by("name", "city").agg(pl.col("qty").mean(), pl.col("x").n_unique()),
    "groups by a picked side": lambda pl, t: t.lines.join(t.parts.sort("size", "id").head(1500), left_on="part", right_on="id").group_by("kind", "ok").agg(pl.col("qty").sum()),
    "held for a window": lambda pl, t: t.lines.join(t.parts, left_on="part", right_on="id").join(t.shops, left_on="shop", right_on="key", how="left").select("row", "kind", "size", "name", "city", total=pl.col("qty").sum().over("kind")).with_columns(more=pl.len().over("name")),
    "held for a slice": lambda pl, t: t.lines.join(t.shops, left_on="shop", right_on="key").select("name", "row", "city").slice(1_000, 70_000),
    "sorted": lambda pl, t: t.lines.join(t.shops, left_on="shop", right_on="key", how="left").select("name", "city", "x", "row").sort("name", "row"),
    "the smaller side on the left": lambda pl, t: t.parts.join(t.lines, left_on="id", right_on="part").group_by("kind").agg(pl.col("qty").sum(), pl.len()).sort("kind"),
    "a self join": lambda pl, t: t.lines.join(t.lines.filter(pl.col("row") % 5 == 0).select("row", again="x"), on="row", how="left").select("row", "again"),
    "running windows by the same keys": lambda pl, t: t.lines.sort("row").with_columns(one=pl.col("qty").cum_sum().over("a")).with_columns(two=(pl.col("one") * 7 % 101).cum_max().over("a")).with_columns(three=(pl.col("two") - pl.col("qty")).cum_sum().over("a")).select("row", "three"),
    "windows by the same keys": lambda pl, t: t.lines.sort("row").with_columns(one=pl.col("qty").sum().over("a")).with_columns(two=pl.col("b").max().over("a")).with_columns(three=pl.len().over("a")),
}


@pytest.mark.parametrize("query", QUERIES)
def test_streamed_joins(pl, files, query):
    both(pl, files, QUERIES[query])


def test_first_rows_of_a_scan(pl, files):
    """The bound that a sample gives must never lose a row, whatever the key has in it."""
    r = random.Random(4)
    for _ in range(40):
        by = r.choice(["x", "a", "shop", "part", "b"])
        down, last, n = r.random() < 0.5, r.random() < 0.5, r.choice([1, 2, 10, 1000, 20_000])
        few, joined = r.random() < 0.5, r.random() < 0.5

        def query(lib, t):
            f = t.lines
            if joined:
                f = f.join(t.shops, left_on="shop", right_on="key").rename({"shop": "s", "name": "shop"}) if by == "shop" else f.join(t.parts, left_on="part", right_on="id")
            if few:
                f = f.filter(lib.col("qty") == 7)
            return f.sort(by, "row", descending=[down, False], nulls_last=last).head(n)

        both(pl, files, query)


def test_first_rows_of_an_ordered_file(pl, tmp_path):
    """Where a few units have all the best rows, and where they are only in the middle."""
    n = 2_000_000
    up = np.arange(n)
    pq.write_table(pa.table({"up": up, "hill": -np.abs(up - 1_234_567), "same": np.zeros(n, "int64")}), tmp_path / "t.parquet", row_group_size=100_000)
    for by in ("up", "hill", "same"):
        for down in (False, True):
            want, got = (lib.scan_parquet(tmp_path / "t.parquet").sort(by, "up", descending=[down, False]).head(5).collect().rows() for lib in (polars, pl))
            assert got == want


@pytest.fixture(scope="module")
def long_file():
    """10M rows. It is 250 MB, too much for pytest, which keeps the folders of its last three runs."""
    r = np.random.default_rng(0)
    with tempfile.TemporaryDirectory(prefix="platelet-tests-") as folder:
        path = pathlib.Path(folder) / "lines.parquet"
        with pq.ParquetWriter(path, pa.schema([("k", pa.int64()), ("a", pa.float64()), ("b", pa.float64()), ("c", pa.float64())])) as w:
            for _ in range(10):
                w.write_table(pa.table({"k": r.integers(0, 1000, 1_000_000), "a": r.random(1_000_000), "b": r.random(1_000_000), "c": r.random(1_000_000)}))
        yield path


HELD = """
import platelet as pl
small = pl.DataFrame({"k": list(range(1000)), "name": [f"a name that is long {i % 10}" for i in range(1000)]})
lines = pl.scan_parquet(PATH)
pl.set_memory_limit(220_000_000)
"""


@pytest.mark.parametrize("query", [
    'lines.join(small, on="k").group_by("name").agg(pl.col("a").sum(), pl.col("b").sum(), pl.col("c").sum())',
    'lines.join(small, on="k", how="left").filter(pl.col("a") < 2).select(pl.col("a").sum(), pl.col("name").count())',
    'lines.join(small, on="k").join(small.rename({"name": "other"}), on="k").group_by("name", "other").len()',
    'lines.join(small, on="k").sort("a").head(10)',
    'lines.sort("c", descending=True).head(1000)',
])
def test_the_larger_side_is_not_held(pl, long_file, query):
    """The rows have 320 MB in memory, and the limit is below that."""
    try:
        pl.set_memory_limit(1 << 60)
    except pl.UnsupportedError:
        pytest.skip("a build for a sanitizer has no limit")
    pl.set_memory_limit(None)
    run(HELD.replace("PATH", repr(str(long_file))) + f"{query}.collect()\n")
