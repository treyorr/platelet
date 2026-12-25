"""What only the engine's own insides can break: hash seeds, nesting, Ctrl-C, files that change, wide tables."""

import errno
import os
import subprocess
import sys
import threading
import time
from functools import reduce
from operator import or_
from pathlib import Path

import numpy as np
import polars
import pyarrow as pa
import pyarrow.compute as pc
import pyarrow.parquet as pq
import pytest

from harness import import_platelet

SRC = str(Path(import_platelet().__file__).parent.parent)  # the engine under test, which mutate.py keeps elsewhere


@pytest.fixture(scope="module")
def pl():
    return import_platelet()


def run(code, **env):
    done = subprocess.run([sys.executable, "-c", code], env={**os.environ, "PYTHONPATH": SRC, **env}, capture_output=True, text=True, timeout=60)
    assert done.returncode == 0, done.stderr[-2000:]
    return done.stdout.strip()


GROUPS = """
import hashlib, numpy as np, platelet as pl, pyarrow as pa
r, h = np.random.default_rng(3), hashlib.sha256()
k = r.integers(0, 200_000, 900_000)
t = pa.table({"k": k, "s": pa.array([f"a longer key {x}" if x % 3 else str(x) for x in k.tolist()]), "v": r.random(len(k))})
for key in ("k", "s"):
    f = pl.from_arrow(t)
    groups = f.filter(pl.col("v") > .1).group_by(key).agg(pl.col("v").sum(), pl.len().alias("n"))
    joined = f.join(f.filter(pl.col("v") > .8), on=key, how="full")
    for out in (groups, joined):
        for column in pa.table(out).columns:
            for chunk in column.chunks:
                for b in chunk.buffers():
                    h.update(b or b"-")
print(h.hexdigest())
"""


def test_results_do_not_depend_on_the_hash_seed():
    """Not even their bytes. An empty seed is a random one."""
    assert len({run(GROUPS, PLATELET_HASH_SEED=seed) for seed in ("0", "1", "18446744073709551615", "")}) == 1


# Half of what a thread gets on macOS, 512 KiB. Linux gives 8 MiB, and takes what it keeps for a thread itself from that.
SMALL_STACK = 256 * 1024 if sys.platform == "darwin" else 512 * 1024


@pytest.mark.parametrize("chain", ["or", "alias"])
def test_the_deepest_expression_fits_half_of_a_small_stack(pl, chain):
    f = pl.from_arrow(pa.table({"a": [1, 2]}))

    def nested(depth):
        e = pl.col("a") > 0
        return reduce(or_, [e] * depth, e) if chain == "or" else reduce(lambda x, _: x.alias("x"), range(depth), e)

    seen = []

    def work():
        for depth in (50, 100, 150, 197, 198, 199, 200, 201, 1000):
            try:
                seen.append(len(f.filter(nested(depth)).group_by("a").agg(pl.len())))
            except pl.UnsupportedError as e:
                seen.append(str(e))

    before = threading.stack_size(SMALL_STACK)
    try:
        t = threading.Thread(target=work)
        t.start()
        t.join()
    finally:
        threading.stack_size(before)
    assert seen[:4] == [2] * 4 and "nested" in seen[-1]


@pytest.mark.parametrize("step", [lambda pl, f, g: f.join(g, on="k"), lambda pl, f, g: pl.concat([f.head(0), g])], ids=["join", "concat"])
def test_the_deepest_frames_within_frames_fit_half_of_a_small_stack(pl, step):
    """Each one is in the right side of the next."""
    f = pl.from_arrow(pa.table({"k": [1, 2, 2], "a": [1, 2, 3]}))
    seen = []

    def work():
        for depth in (30, 60, 90, 1000):
            g = f.select("k").head(2)
            try:
                for _ in range(depth):
                    g = step(pl, f.select("k").head(2), g)
                g = f.join(g, on="k", how="left")
                assert g.explain().count("frame: ") == depth + 2
                seen.append(g.rows())
            except pl.UnsupportedError as e:
                seen.append(str(e))

    before = threading.stack_size(SMALL_STACK)
    try:
        t = threading.Thread(target=work)
        t.start()
        t.join()
    finally:
        threading.stack_size(before)
    assert seen[:3] == [[(1, 1), (2, 2), (2, 3)]] * 3 and "nested" in seen[3]


@pytest.mark.parametrize("query", [
    lambda pl, f: f.join(f, on="k"),
    lambda pl, f: f.join(f, on="k", how="left"),
    lambda pl, f: f.join(f, on="k", how="full"),
    lambda pl, f: f.join(f, on="s"),
    lambda pl, f: f.join(f.rename({"k": "k2", "s": "s2"}), how="cross"),
])
def test_a_join_with_too_many_rows_fails_before_it_takes_memory(pl, query):
    f = pl.from_arrow(pa.table({"k": np.zeros(70_000, "i8"), "s": ["one key for all of them"] * 70_000}))
    start = time.perf_counter()
    with pytest.raises(pl.UnsupportedError, match="4900000000|70000 with 70000"):
        query(pl, f).collect()
    assert time.perf_counter() - start < 2  # the row numbers alone would be 40 GB


def test_the_columns_of_a_join_that_nobody_wants_are_not_read(pl, tmp_path):
    """The file has a column that can't be read, on either side."""
    for name in ("l", "r"):
        pq.write_table(pa.table({"k": [1, 2], name: [3, 4], f"bad_{name}": pa.array([[1], [2]])}), tmp_path / name)
    l, r = pl.scan_parquet(tmp_path / "l"), pl.scan_parquet(tmp_path / "r")
    for how in ("inner", "left", "full"):
        assert l.join(r, on="k", how=how).select("l", "r").rows() == [(3, 3), (4, 4)]
    with pytest.raises(pl.UnsupportedError, match="bad_r"):
        l.drop("bad_l").join(r, on="k").collect()
    assert l.join(r, on="k", how="semi").select("l").rows() == [(3,), (4,)]


def test_explain_shows_what_a_join_reads(pl):
    f = pl.from_arrow(pa.table({"k": [1], "s": ["a"], "x": [1]}))
    g = f.join(f.rename({"x": "y"}).with_columns((pl.col("y") + 1).alias("z")), on=["k", "s"], how="left", validate="m:1").select("x", "z")
    assert g.explain().splitlines() == [
        "frame: all 3 columns",
        'join left on "k" = "k", "s" = "s", validate m:1  [holds all rows]',
        "    frame: all 3 columns",
        '    rename "x", "y"',
        '    with_columns ("y" + 1) as z',
        'select "x", "z"']
    assert "frame: 1 of 3 columns (k)" in f.join(f, on="k", how="semi").explain()
    assert 'join cross  [' in f.join(f.select("x").rename({"x": "y"}), how="cross").explain()


def test_filters_move_below_joins(pl):
    f = pl.from_arrow(pa.table({"k": [1], "a": [1], "b": [1.0]}))
    g = f.join(f.rename({"a": "c", "b": "d"}).sort("c"), on="k").filter(pl.col("a") > 1, pl.col("d") < 2, pl.col("a") != pl.col("c"))
    assert g.explain().splitlines() == [
        "frame: all 3 columns",
        'filter ("a" > 1)',
        'join inner on "k" = "k"  [holds all rows]',
        "    frame: all 3 columns",
        '    rename "a", "c", "b", "d"',
        '    filter ("d" < 2)',
        '    sort "c"  [holds all rows]',
        'filter ("a" != "c")']
    # A division by zero must not be met by rows that weren't there before, and validate sees all rows.
    late = f.join(f, on="k", validate="1:1").filter(pl.col("a") > 1, pl.col("a_right") // pl.col("a") > 1).explain().splitlines()
    assert late[0].startswith("frame") and late[1].startswith("join") and late[-1].startswith("filter"), late


def test_what_a_plan_has_in_common_runs_once(pl, tmp_path):
    f = pl.from_arrow(pa.table({"k": [1, 1, 2], "a": [1, 2, 3], "b": [4, 5, 6], "c": [7, 8, 9]}))
    g = f.sort("a").with_columns(d=pl.col("b") + 1)
    q = g.group_by("k").agg(pl.col("a").max()).join(g.filter(pl.col("d") > 0).select("k", "d"), on="k")
    assert q.explain().splitlines() == [
        "frame: 3 of 4 columns (k, a, b)",
        'sort "a"  [holds all rows]',
        'with_columns ("b" + 1) as d',
        "share 1  [holds all rows]",
        'group_by "k", -> "a".max()  [holds one row per group]',
        'join inner on "k" = "k"  [holds all rows]',
        "    shared 1: 2 of 5 columns (k, d)",
        '    filter ("d" > 0)',
        '    select "k", "d"']
    assert q.rows() == [(1, 2, 5), (1, 2, 6), (2, 3, 7)]
    # Files whose names are as long as each other aren't the same.
    for name, value in (("x", 1), ("y", 2)):
        pq.write_table(pa.table({"v": [value]}), tmp_path / f"{name}.parquet")
    x, y = (pl.scan_parquet(tmp_path / f"{name}.parquet").sort("v") for name in "xy")
    assert pl.concat([x, y, x]).rows() == [(1,), (2,), (1,)]


@pytest.mark.parametrize("n", [1000, 5_000_000])
def test_a_filtered_file_is_kept_if_few_rows_are_left(pl, tmp_path, n):
    k = np.arange(n)
    pq.write_table(pa.table({"k": k, "a": k % 7, "b": k % 5, "c": k % 3}), tmp_path / "t.parquet")
    few = pl.scan_parquet(tmp_path / "t.parquet").filter(pl.col("a") > 2)
    q = few.group_by("b").agg(pl.col("a").max(), pl.len()).join(few.filter(pl.col("c") == 1).group_by("b").agg(d=pl.col("k").sum()), on="b").sort("b")
    assert "share 1  [holds all rows if they are few]" in q.explain() and "    shared 1: 3 of 4 columns (k, b, c)" in q.explain()
    left = k % 7 > 2
    assert q.rows() == [(b, 6, int((left & (k % 5 == b)).sum()), int(k[left & (k % 5 == b) & (k % 3 == 1)].sum())) for b in range(5)]


def test_validate_sees_rows_that_match_nothing(pl):
    few = pl.from_arrow(pa.table({"k": [1, 2, 3, 4], "a": [1, 1, 1, 9]})).filter(pl.col("a") > 8)
    twice = pl.from_arrow(pa.table({"k": [4, 5, 5, 6, 7, 8], "b": [1, 1, 1, 1, 1, 1]})).filter(pl.col("b") > 0)
    for how in ("inner", "left"):
        assert few.join(twice, on="k", how=how).rows() == [(4, 9, 1)]
        with pytest.raises(pl.PlateletError, match="on the right have the same"):
            few.join(twice, on="k", how=how, validate="m:1").collect()
        with pytest.raises(pl.PlateletError, match="on the left have the same"):
            twice.join(few, on="k", how=how, validate="1:m").collect()


def test_ctrl_c_stops_a_query():
    out = run("""
import os, signal, threading, time, numpy as np, platelet as pl, pyarrow as pa
f = pl.from_arrow(pa.table({"k": np.arange(12_000_000) * 7919 % 12_000_017}))
def press():
    time.sleep(.08)
    global at
    at = time.perf_counter()
    os.kill(os.getpid(), signal.SIGINT)
threading.Thread(target=press).start()
try:
    f.group_by("k").agg(pl.len()).collect()
    print("finished")
except KeyboardInterrupt:
    print(time.perf_counter() - at)
print(len(f.filter(pl.col("k") < 5).collect()))
""", BLOOD_THREADS="1")
    late, after = out.split()
    assert float(late) < 0.3 and after == "5"  # about 0.05 when the machine is idle


def test_a_file_that_changed_after_the_scan_is_noticed(pl, tmp_path):
    path = tmp_path / "f.parquet"
    pq.write_table(pa.table({"a": [1, 2], "b": ["x", "y"]}), path)
    f = pl.scan_parquet(path)
    pq.write_table(pa.table({"a": [1, 2, 3], "b": ["x", "y", "z"]}), path)
    assert len(f.collect()) == 3  # other rows, same columns
    for other in ({"a": [1.5], "b": ["x"]}, {"b": ["x"], "a": [1]}, {"a": [1]}):
        pq.write_table(pa.table(other), path)
        with pytest.raises(pl.ParseError, match="changed after it was scanned"):
            f.collect()
    path.unlink()
    with pytest.raises(FileNotFoundError):
        f.collect()


def test_os_errors_say_which_and_where(pl, tmp_path):
    with pytest.raises(FileNotFoundError) as e:
        pl.scan_parquet(tmp_path / "none")
    assert (e.value.errno, e.value.filename) == (errno.ENOENT, str(tmp_path / "none"))
    with pytest.raises(IsADirectoryError) as e:
        pl.scan_parquet(tmp_path)
    assert (e.value.errno, e.value.filename) == (errno.EISDIR, str(tmp_path))


@pytest.mark.parametrize("call, error", [
    (lambda pl: pl.col(5), TypeError),
    (lambda pl: pl.col("a").alias(5), TypeError),
    (lambda pl: pl.scan_parquet(5), TypeError),
    (lambda pl: pl.from_arrow(5), TypeError),
    (lambda pl: pl.scan_parquet("a\0b"), ValueError),
    (lambda pl: pl.col("\ud800"), ValueError),
    (lambda pl: pl.col("a").alias("\ud800"), ValueError),
])
def test_wrong_arguments(pl, call, error):
    with pytest.raises(error) as e:
        call(pl)
    assert type(e.value) is error and len(str(e.value)) > 20


def test_work_grows_with_the_number_of_columns_and_not_its_square(pl):
    def work(n):
        f = pl.from_arrow(pa.table({f"column {i}": [i] for i in range(n)}))
        # The processor's time, because other tests run beside this one.
        start = time.process_time()
        assert len(f.filter(*(pl.col(f"column {i}") >= 0 for i in range(0, n, 4))).collect().schema) == n
        out = f.group_by("column 7").agg(*(pl.col(f"column {i}").sum() for i in range(8, n)))
        assert pa.table(out)[f"column {n - 1}"].to_pylist() == [n - 1]
        return time.process_time() - start

    # 8 times as many columns take 8 times as long, or 17 where they no longer fit the caches, and 64 if work grew with the square.
    few, many = (min(work(n) for _ in range(3)) for n in (5_000, 40_000))
    assert many < 32 * few


@pytest.mark.parametrize("page", [1, 999, 300_000, 1 << 40])
def test_groups_larger_than_a_unit_with_pages_of_any_size(pl, tmp_path, page):
    n = 5_000 if page == 1 else 700_000
    r = np.random.default_rng(5)
    t = pa.table({"k": r.integers(0, 50, n), "v": pa.array(r.integers(0, 9, n), mask=r.random(n) < .1), "s": pa.array([str(x) * 9 for x in r.integers(0, 99, n)])})
    path = tmp_path / "f.parquet"
    pq.write_table(t, path, row_group_size=n, max_rows_per_page=min(page, 1 << 30), data_page_size=1 << 30, use_dictionary=["s"], write_batch_size=min(page, 1024))
    want = t.filter(pc.not_equal(t["k"], 3))
    got = pa.table(pl.scan_parquet(path).filter(pl.col("k") != 3).collect())
    assert got.cast(want.schema).combine_chunks().equals(want.combine_chunks())


@pytest.mark.parametrize("groups", ["one", "few", "many", "one of many is large", "no keys"])
def test_different_values_of_groups(pl, groups):
    n = 700_000
    r = np.random.default_rng(6)
    keys = {"one": lambda: np.zeros(n, int), "few": lambda: r.integers(0, 20, n), "many": lambda: r.integers(0, 90_000, n), "no keys": lambda: np.zeros(n, int),
            "one of many is large": lambda: np.where(r.random(n) < .5, 7, r.integers(0, 90_000, n))}[groups]()
    floats = np.array([0.0, -0.0, np.nan, -np.nan, 1.5, -1.5])[r.integers(0, 6, n)]
    t = pa.table({
        "k": pa.array(keys, mask=keys == 3), "l": pa.array([None if k % 5 == 4 else f"group {k % 11}" for k in keys.tolist()]),
        "i": pa.array(r.integers(-9, 9, n) * 2**59, mask=r.random(n) < .1), "large": r.integers(0, 2**62, n) // 2**44, "x": pa.array(floats, mask=r.random(n) < .1),
        "s": pa.array([f"text {x}, long enough for a heap" if x > 5 else str(x) for x in r.integers(0, 40, n).tolist()]), "b": r.random(n) < .5,
    })
    values = ["i", "large", "x", "s", "b"]
    by = [] if groups == "no keys" else ["k", "l"]
    f, g = pl.from_arrow(t), polars.from_arrow(t)
    # Alone, and beside something that is computed as rows come by.
    for more in ([], ["i"]):
        mine = [pl.col(c).n_unique() for c in values] + [pl.col(c).count().alias("n") for c in more]
        theirs = [polars.col(c).n_unique().cast(polars.Int64) for c in values] + [polars.col(c).count().cast(polars.Int64).alias("n") for c in more]
        got = pa.table((f.group_by(*by).agg(*mine) if by else f.select(*mine)).collect())
        want = (g.group_by(*by, maintain_order=True).agg(*theirs) if by else g.select(*theirs)).to_arrow()
        assert got.cast(want.schema).combine_chunks().equals(want.combine_chunks())


@pytest.mark.parametrize("type", [pa.int64(), pa.int32(), pa.uint64(), pa.date32()])
@pytest.mark.parametrize("gap", [0, 1_000_003, 500_000_000])
def test_semi_and_anti_joins_with_keys_in_clusters(pl, type, gap):
    """Each part of the keys that lie close to each other becomes a bitmap of its own. Those are put together, or, if they lie too far apart, undone."""
    n = 100_000
    rng = np.random.default_rng(gap)
    low = 0 if type == pa.uint64() else -70_000
    there = np.concatenate([rng.integers(low, low + 40_000, n) + k * gap for k in range(3)])
    asked = np.concatenate([rng.integers(low - 100, low + 40_100, 500).clip(low) + k * gap for k in range(4)])
    if type in (pa.int32(), pa.date32()):
        there, asked = there.astype("i4"), asked.astype("i4")
    left = pa.table({"k": pa.array(asked).cast(type), "row": np.arange(len(asked))})
    right = pa.table({"k": pa.array(there).cast(type)})
    found = np.isin(asked, there)
    assert 0 < found.sum() < len(asked)
    for how, rows in (("semi", found), ("anti", ~found)):
        got = pl.from_arrow(left).join(pl.from_arrow(right), on="k", how=how)
        assert pa.table(got.collect())["row"].to_pylist() == np.flatnonzero(rows).tolist()


def rising_keys(name, n, rng):
    """Keys that ascend all the way, most of the way or in each part only. A unit of `n` rows in memory has 65,536 to 131,072 of them."""
    steps = np.cumsum(rng.integers(0, 3, n)) - n // 2
    long = np.repeat(np.arange(n // 50_000 + 1), 50_000)[:n]
    parts = np.arange(n) // 65_536
    return {
        "ascends": lambda: steps,
        "a group spans units": lambda: np.repeat(np.arange(9) * 7, n // 9 + 1)[:n],
        "one group": lambda: np.full(n, -3),
        "many small and few long": lambda: np.sort(np.where(rng.random(n) < 0.5, long * 1_000_000, steps)),
        "descends": lambda: -steps,
        "breaks once": lambda: np.concatenate([steps[: n - 7], steps[:7]]),
        "breaks in the first batch": lambda: np.concatenate([steps[100:200], steps[:100], steps[200:]]),
        "each unit starts again": lambda: np.arange(n) % 65_536 // 2,
        "each batch starts again": lambda: np.arange(n) % 16_384 * 5,
        "units overlap by one group": lambda: np.arange(n) // 2 - parts * 2,
        "shuffled in each unit": lambda: np.concatenate([rng.permutation(p) for p in np.array_split(steps, np.arange(65_536, n, 65_536))]),
        "parts out of order": lambda: np.concatenate([steps[parts == p] for p in rng.permutation(parts[-1] + 1)]),
        "ends of the range": lambda: np.sort(np.concatenate([np.repeat([-(2**63), 2**63 - 1, -1, 0], 100), rng.integers(-(2**63), 2**63 - 1, n - 400)])),
    }[name]()


@pytest.mark.parametrize("shape", ["ascends", "a group spans units", "one group", "many small and few long", "descends", "breaks once", "breaks in the first batch",
                                   "each unit starts again", "each batch starts again", "units overlap by one group", "shuffled in each unit", "parts out of order", "ends of the range"])
@pytest.mark.parametrize("form", ["memory", "file", "nulls", "float", "unsigned", "date"])
def test_groups_of_keys_that_ascend(pl, tmp_path, shape, form):
    """Units whose keys lie in ranges of their own aren't combined, but for the group where one ends and the next begins."""
    n = 700_000
    rng = np.random.default_rng(len(shape))
    k = rising_keys(shape, n, rng)
    if form == "float":
        k = k.astype("f8") / 4
    elif form == "unsigned":
        k = k.astype("u8")
    elif form == "date":
        k = pa.array((k % 2**31).astype("i4")).cast(pa.date32())
    v = rng.integers(-(2**40), 2**40, n)
    t = pa.table({"k": pa.array(k, mask=(np.arange(n) % 100_003 == 5) if form == "nulls" else None), "v": pa.array(v, mask=rng.random(n) < 0.1),
                  "f": pa.array(rng.integers(0, 1000, n) / 8), "s": pa.array([f"text number {x}" for x in (v % 1000).tolist()])})
    if form == "file":
        pq.write_table(t, tmp_path / "t.parquet", row_group_size=100_000)
    ours = pl.scan_parquet(tmp_path / "t.parquet") if form == "file" else pl.from_arrow(t).lazy()
    aggs = lambda x: [x.len().alias("n"), *[getattr(x.col("v"), f)().alias(f) for f in ("sum", "min", "max", "mean", "count", "first", "last", "std")],  # noqa: E731
                      x.col("f").sum().alias("fs"), x.col("f").max().alias("fm")]
    text = lambda x: [x.col("s").min().alias("least"), x.col("v").sum().alias("sum")]  # noqa: E731
    for some in (aggs, text):
        got = pa.table(ours.group_by("k").agg(*some(pl)).collect())
        want = polars.from_arrow(t).group_by("k", maintain_order=True).agg(*some(polars)).to_arrow()
        assert got["k"].cast(want["k"].type).combine_chunks().equals(want["k"].combine_chunks())
        for c in want.column_names[1:]:
            if c in ("mean", "std"):
                np.testing.assert_allclose(got[c].to_numpy(), want[c].to_numpy(), rtol=1e-9)
            else:
                assert got[c].cast(want[c].type).combine_chunks().equals(want[c].combine_chunks()), c


def test_keys_that_ascend_in_each_batch_of_a_lone_unit(pl):
    """A unit that is alone is not combined with anything, so a group that it opened twice would stay."""
    k = np.arange(32_768) % 16_384
    got = pa.table(pl.from_arrow(pa.table({"k": k})).group_by("k").agg(pl.len().alias("n")).collect())
    assert got["k"].to_pylist() == list(range(16_384)) and set(got["n"].to_pylist()) == {2}
