"""What only the engine's own insides can break: hash seeds, nesting, Ctrl-C, files that change, wide tables."""

import errno
import os
import re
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
                assert g.explain().count("frame: ") == depth + 2 and g.explain(analyze=True).count("frame: ") == depth + 2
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
        'join left on "k" = "k", "s" = "s", validate m:1  [holds the right side, or both if its keys repeat]',
        "    frame: all 3 columns",
        '    rename "x", "y"',
        '    with_columns ("y" + 1) as z',
        'select "x", "z"']
    assert "frame: 1 of 3 columns (k)" in f.join(f, on="k", how="semi").explain()
    assert 'join cross  [' in f.join(f.select("x").rename({"x": "y"}), how="cross").explain()


def _analyzed(q):
    """What `explain(analyze=True)` measured: for each line the milliseconds, rows and MiB, or None, and the step."""
    head, *lines, total = q.explain(analyze=True).splitlines()
    at = [head.index(w) + len(w) for w in ("ms", "rows", "MiB")]
    number = lambda text: float(text.replace(",", "")) if text.strip() else None
    out = [(number(x[:at[0]]), number(x[at[0]:at[1]]), number(x[at[1]:at[2]]), x[at[2] + 2:]) for x in lines]
    assert total.endswith("in all") and abs(number(total[:at[0]]) - sum(x[0] or 0 for x in out)) < 0.1 * len(out)
    return out


def test_analyze_counts_the_rows_of_each_step(pl, tmp_path):
    n = 300_000
    k = np.arange(n)
    pq.write_table(pa.table({"k": k % 1000, "a": k % 7, "b": k}), tmp_path / "t.parquet", row_group_size=100_000)
    few = pl.from_arrow(pa.table({"k": [1, 2, 3, 3], "x": [1, 2, 3, 4]}))
    q = (
        pl.scan_parquet(tmp_path / "t.parquet").filter(pl.col("a") > 2).filter(pl.col("b") * 2 >= 100_000).with_columns(c=pl.col("b") + 1)
        .group_by("k").agg(pl.col("c").sum()).join(few.filter(pl.col("x") > 1).select("k"), on="k").sort("k").head(2)
    )
    left = (k % 7 > 2) & (k >= 50_000)
    lines = _analyzed(q)
    # With --spill there is more to say.
    assert [re.sub(r", \d+ MB written to disk$", "", x[3]) for x in lines] == [*q.explain().splitlines(), "collect"]
    assert [x[1] for x in lines] == [n, None, left.sum(), left.sum(), 1000, 3, 4, 3, 3, 3, 2, 2], lines
    assert all(x[0] is not None for x in lines if x[3].startswith(("group_by", "join", "sort", "collect")))


def test_analyze_fails_like_the_query(pl):
    f = pl.from_arrow(pa.table({"a": [2**63 - 1]})).select(pl.col("a") + 1)
    with pytest.raises(pl.OverflowError):
        f.explain(analyze=True)
    texts = pl.from_arrow(pa.table({"s": ["a\nb", "c"]})).filter(pl.col("s") == "a\nb")
    assert [x[1] for x in _analyzed(texts)] == [2, 1, 1]


def test_filters_move_below_joins(pl):
    f = pl.from_arrow(pa.table({"k": [1], "a": [1], "b": [1.0]}))
    g = f.join(f.rename({"a": "c", "b": "d"}).sort("c"), on="k").filter(pl.col("a") > 1, pl.col("d") < 2, pl.col("a") != pl.col("c"))
    assert g.explain().splitlines() == [
        "frame: all 3 columns",
        'filter ("a" > 1)',
        'join inner on "k" = "k"  [holds the smaller side, or both if its keys repeat]',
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
        'join inner on "k" = "k"  [holds the smaller side, or both if its keys repeat]',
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


@pytest.mark.parametrize("how", ["inner", "left", "full", "semi", "anti"])
def test_joins_by_several_integers_of_any_range(pl, how):
    """Such keys become one number if there is one for each combination, and it must not be the same for two."""
    n, rng = 20_000, np.random.default_rng(5)
    top = 2**63 - 1
    small = rng.integers(-3, 4, n)
    ranges = {
        "few": (small, rng.integers(0, 200, n)),
        "the ends of Int64": (np.where(small > 0, top - small, -top + small), rng.integers(0, 3, n)),
        "a high start": (top - 200 + rng.integers(0, 200, n), -top + rng.integers(0, 100, n)),
        "as many as fit": (rng.integers(0, 2, n) * (2**31 - 2), rng.integers(0, 2, n) * (2**32 - 3) + rng.integers(0, 2, n)),
        "one more": (rng.integers(0, 2, n) * (2**31 - 1), rng.integers(0, 2, n) * (2**32 - 1) + rng.integers(0, 2, n)),
        "UInt64": (np.uint64(2**64 - 1) - rng.integers(0, 50, n).astype("u8"), rng.integers(0, 40, n)),
        "days": (rng.integers(-30, 30, n).astype("M8[D]"), rng.integers(0, 200, n).astype("i1")),
    }
    for name, (a, b) in ranges.items():
        gone = [rng.random(n) < 0.05 for _ in range(4)]
        t = pa.table({"a": pa.array(a, mask=gone[0]), "b": pa.array(b, mask=gone[1]), "x": np.arange(n)})
        u = pa.table({"a": pa.array(np.roll(a, 7), mask=gone[2]), "b": pa.array(np.roll(b, 7), mask=gone[3]), "y": np.arange(n)})
        for left, right in ((t.slice(0, 900), u), (t, u.slice(0, 900)), (t.slice(0, 2500), u.slice(0, 18_000))):
            for equal in (False, True):
                ours = pa.table(pl.from_arrow(left).join(pl.from_arrow(right), on=["a", "b"], how=how, nulls_equal=equal))
                theirs = polars.from_arrow(left).join(polars.from_arrow(right), on=["a", "b"], how=how, nulls_equal=equal, maintain_order="left_right")
                assert polars.from_arrow(ours).equals(theirs), (name, equal)


def test_validate_with_a_smaller_left_side(pl):
    n = 200_000
    one = pl.DataFrame({"k": range(50_000), "a": range(50_000)})
    many = pl.DataFrame({"k": [i % 60_000 for i in range(n)], "b": range(n)})
    assert len(one.join(many, on="k", validate="1:m").collect()) == sum(i % 60_000 < 50_000 for i in range(n))
    twice = pl.concat([one, one.filter(pl.col("k") == 49_999)])
    with pytest.raises(pl.PlateletError, match="on the left have the same"):
        twice.join(many, on="k", validate="1:m").collect()
    with pytest.raises(pl.PlateletError, match="on the right have the same"):
        one.join(many, on="k", validate="1:1").collect()
    assert twice.join(many, on="k").select(pl.len()).item() == len(one.join(many, on="k").collect()) + 3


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
    if os.name == "nt":  # kill ends the process there, whatever signal is named
        signal.raise_signal(signal.SIGINT)
    else:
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
    with pytest.raises(FileNotFoundError) as e:
        pl.scan_parquet(tmp_path)  # a folder is a source, but this one is empty
    assert (e.value.errno, e.value.filename) == (errno.ENOENT, str(tmp_path))
    with pytest.raises(IsADirectoryError) as e:
        pl.scan_csv(tmp_path)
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


@pytest.fixture(scope="module")
def snowflake(tmp_path_factory):
    """Lines that refer to suppliers and to orders, which refer to nations and customers. Some keys are null or refer to nothing."""
    d = tmp_path_factory.mktemp("snowflake")
    rng = np.random.default_rng(5)
    n = 60_000
    maybe = lambda k, m: pa.array(k, mask=rng.random(m) < 0.02)  # noqa: E731
    tables = {
        "lines": pa.table({"line": np.arange(n), "supp": maybe(rng.integers(0, 2100, n), n), "ord": maybe(rng.integers(0, 7000, n), n), "q": rng.integers(0, 50, n)}),
        "suppliers": pa.table({"s_id": pa.array([None, None, *range(2000), 7, 8]), "s_nat": maybe(rng.integers(0, 27, 2004), 2004), "s_x": rng.integers(0, 9, 2004)}),
        "orders": pa.table({"o_id": np.arange(6000), "o_cust": maybe(rng.integers(0, 500, 6000), 6000), "q": rng.integers(0, 50, 6000)}),
        "customers": pa.table({"c_id": np.arange(480), "c_nat": maybe(rng.integers(0, 27, 480), 480)}),
        "nations": pa.table({"n_id": pa.array([None, *range(25), 3]), "name": [f"nation {i % 9}" for i in range(27)], "region": [i % 5 for i in range(27)]}),
    }
    for name, t in tables.items():
        pq.write_table(t, d / f"{name}.parquet", row_group_size=20_000)
    return d


def some_nations(x, t):
    return t("nations").filter(x.col("name") == "nation 3")


SNOWFLAKES = {
    "a dimension of a dimension": lambda x, t: t("lines").join(t("suppliers"), left_on="supp", right_on="s_id").join(some_nations(x, t), left_on="s_nat", right_on="n_id"),
    "a second dimension": lambda x, t: t("lines").join(t("suppliers"), left_on="supp", right_on="s_id").join(
        t("orders").filter(x.col("q") == 7), left_on="ord", right_on="o_id"),
    "three deep": lambda x, t: t("lines").join(t("orders"), left_on="ord", right_on="o_id").join(t("customers"), left_on="o_cust", right_on="c_id").join(
        some_nations(x, t), left_on="c_nat", right_on="n_id"),
    "semi": lambda x, t: t("lines").join(t("suppliers"), left_on="supp", right_on="s_id").join(some_nations(x, t), left_on="s_nat", right_on="n_id", how="semi"),
    "anti": lambda x, t: t("lines").join(t("suppliers"), left_on="supp", right_on="s_id").join(some_nations(x, t), left_on="s_nat", right_on="n_id", how="anti"),
    "left": lambda x, t: t("lines").join(t("suppliers"), left_on="supp", right_on="s_id").join(some_nations(x, t), left_on="s_nat", right_on="n_id", how="left"),
    "left first": lambda x, t: t("lines").join(t("suppliers"), left_on="supp", right_on="s_id", how="left").join(some_nations(x, t), left_on="s_nat", right_on="n_id"),
    "full first": lambda x, t: t("lines").join(t("suppliers"), left_on="supp", right_on="s_id", how="full").join(some_nations(x, t), left_on="s_nat", right_on="n_id"),
    "nulls are equal": lambda x, t: t("lines").join(t("suppliers"), left_on="supp", right_on="s_id", nulls_equal=True).join(
        t("nations").filter(x.col("region") == 0), left_on="s_nat", right_on="n_id", nulls_equal=True),
    "renamed": lambda x, t: t("lines").join(t("suppliers"), left_on="supp", right_on="s_id").rename({"s_nat": "z"}).with_columns(s_nat=x.col("line") % 25, y=x.col("z")).drop("z")
        .join(some_nations(x, t), left_on="y", right_on="n_id"),
    "the same name on both sides": lambda x, t: t("lines").join(t("orders"), left_on="ord", right_on="o_id").join(
        t("nations").filter(x.col("region") == 2), left_on="q_right", right_on="n_id"),
    "a computed key": lambda x, t: t("lines").join(t("suppliers"), left_on="supp", right_on="s_id").with_columns(s_nat=x.col("s_nat") + 1).join(
        some_nations(x, t), left_on="s_nat", right_on="n_id"),
    "a window between": lambda x, t: t("lines").join(t("suppliers"), left_on="supp", right_on="s_id").with_columns(w=x.col("q").sum().over("s_nat")).join(
        some_nations(x, t), left_on="s_nat", right_on="n_id"),
    "a slice between": lambda x, t: t("lines").join(t("suppliers"), left_on="supp", right_on="s_id").sort("line", "s_x").head(5000).join(some_nations(x, t), left_on="s_nat", right_on="n_id"),
    "groups between": lambda x, t: t("lines").join(t("suppliers"), left_on="supp", right_on="s_id").group_by("s_nat").agg(x.col("q").sum()).join(
        some_nations(x, t), left_on="s_nat", right_on="n_id"),
    "a sort between": lambda x, t: t("lines").join(t("suppliers"), left_on="supp", right_on="s_id").sort("q", "s_x").join(some_nations(x, t), left_on="s_nat", right_on="n_id"),
    "kept for later": lambda x, t: (lambda f: f.join(some_nations(x, t), left_on="s_nat", right_on="n_id").join(
        f.group_by("s_x").agg(x.col("line").count().alias("n")), on="s_x"))(t("lines").join(t("suppliers"), left_on="supp", right_on="s_id")),
    "the same frame twice": lambda x, t: t("lines").join(t("suppliers"), left_on="supp", right_on="s_id").join(some_nations(x, t), left_on="s_nat", right_on="n_id").join(
        t("orders"), left_on="ord", right_on="o_id").join(t("customers"), left_on="o_cust", right_on="c_id").join(some_nations(x, t), left_on="c_nat", right_on="n_id", suffix="_c"),
    "more rows on the right": lambda x, t: t("suppliers").join(t("lines"), left_on="s_id", right_on="supp").join(some_nations(x, t), left_on="s_nat", right_on="n_id"),
}


@pytest.mark.parametrize("name", SNOWFLAKES)
@pytest.mark.parametrize("source", ["files", "memory"])
def test_later_joins_leave_rows_out_of_earlier_ones(pl, snowflake, name, source):
    """What a later join would drop anyway isn't held, and nothing else is missing. The left side keeps its order."""
    def rows(x):
        read = x.scan_parquet if source == "files" else (lambda path: x.read_parquet(path).lazy())
        return pa.table(SNOWFLAKES[name](x, lambda t: read(snowflake / f"{t}.parquet")).collect())

    got, want = rows(pl), rows(polars)
    assert 0 < len(want) == len(got) and got.column_names == want.column_names
    if name not in ("a sort between", "groups between", "more rows on the right"):
        lines = got["line"].drop_null().to_pylist()
        assert lines == sorted(lines)
    key = lambda row: [(v is None, v) for v in row]  # noqa: E731
    mine, theirs = (sorted(zip(*(c.to_pylist() for c in t.columns)), key=key) for t in (got, want))
    assert mine == theirs


TEXTS = ["special requests", "requests special", "specialrequests", "specialXrequest", "a special deal about requests", "special\nrequests", "special\nspecial requests",
         "special a\nb requests\nspecial c requests", "requests", "special", "", "short", "x" * 13, "ends with spec", "ial requests start here", "special\r requests",
         "spécial requests — 日本語", "日本語 special 日本語 requests 日本語", "sspecial requestss", "special special special special", "specialspecialrequests\n", None]
PATTERNS = ["special.*requests", "special", "requests", "s.*s", ".*special.*", "special.*", ".*", "", "a.*a.*a", "special.*.*requests", "special.*?requests", "日.*本", "l\nr", "special\n",
            "special.requests", "^special", "requests$", "special.+requests", "a b.*c", "ss.*s", "special.*special.*special", "\\.", "no such text.*special"]


@pytest.mark.parametrize("pattern", PATTERNS)
@pytest.mark.parametrize("shape", ["dense", "sparse", "picked", "codes", "mostly short"])
def test_contains_finds_what_polars_finds(pl, tmp_path, pattern, shape):
    """The search runs over the texts of a batch at once. It must not see a match that begins in one row and ends in the next."""
    rng = np.random.default_rng(11)
    n = 5000
    texts = TEXTS if shape != "mostly short" else [t[:11] if t and i % 7 else t for i, t in enumerate(TEXTS * 7)]
    unique = shape not in ("codes",)
    s = [None if (t := texts[i]) is None else (f"{t}{k:05}" if unique and k % 3 == 0 else f"{k:05}{t}" if unique and k % 3 == 1 else t) for k, i in enumerate(rng.integers(0, len(texts), n))]
    path = tmp_path / "t.parquet"
    pq.write_table(pa.table({"i": np.arange(n), "s": pa.array(s, pa.large_string()), "o": rng.permutation(n)}), path, use_dictionary=shape == "codes", row_group_size=3000)

    def rows(x):
        f = x.scan_parquet(path)
        if shape == "sparse":
            f = f.filter(x.col("i") % 9 == 0)
        if shape == "picked":
            f = f.sort("o")
        out = f.with_columns(hit=x.col("s").str.contains(pattern), plain=x.col("s").str.contains(pattern, literal=True))
        return pa.table(out.select("i", "hit", "plain").sort("i").collect()).to_pydict(), pa.table(f.filter(x.col("s").str.contains(pattern)).select("i").sort("i").collect())["i"].to_pylist()

    assert rows(pl) == rows(polars)


@pytest.mark.parametrize("letters", ["ab", "abc\n", "aé€", "special qut"])
def test_contains_finds_what_python_finds(pl, letters):
    """Literals of every length, in texts that lie one after another, with hits at every place in a block and across the ends of texts."""
    import random
    r = random.Random(letters)
    texts = ["".join(r.choices(letters, k=r.choice([3, 13, 14, 40, 64, 65, 130]))) for _ in range(3000)]
    long = [t if len(t.encode()) > 12 else t + "a" * 13 for t in texts]
    holes = [None if r.random() < 0.3 else t for t in texts]
    for rows in (texts, long, holes, long[:1], long[:2]):
        f = pl.DataFrame({"i": list(range(len(rows))), "s": rows})
        parts = [t for t in rows if t]
        for size in [1, 2, 3, 4, 5, 7, 8, 9, 12, 13, 15, 16, 17, 24, 40]:
            for _ in range(3):
                t = r.choice(parts)
                at = r.randrange(max(len(t) - size, 0) + 1)
                literal = t[at:at + size]
                for g, want in ((f, rows), (f.filter(pl.col("i") % 3 != 0), [t for i, t in enumerate(rows) if i % 3])):
                    got = pa.table(g.select(hit=pl.col("s").str.contains(literal, literal=True)).collect())["hit"].to_pylist()
                    assert got == [None if t is None else literal in t for t in want], (literal, size)



@pytest.mark.parametrize("nulls", [False, True])
@pytest.mark.parametrize("ty", ["int", "float", "text", "date"])
def test_counting_what_a_join_found(pl, nulls, ty):
    """A count only has to know which rows found something, unless someone reads the values too."""
    rng = np.random.default_rng(3)
    n = 40_000
    v = rng.integers(0, 1000, n)
    values = {"int": pa.array(v), "float": pa.array(np.where(v == 5, np.nan, v / 2)), "text": pa.array([f"value {x}" for x in v]), "date": pa.array(v.astype("int32"), pa.date32())}[ty]
    if nulls:
        values = pa.array(values.to_pylist(), values.type, mask=rng.random(n) < 0.1)
    left, right = pa.table({"k": rng.integers(0, 9000, 30_000), "g": rng.integers(0, 50, 30_000)}), pa.table({"k": rng.integers(0, 7000, n), "v": values})

    def rows(x):
        f = x.from_arrow(left).lazy().join(x.from_arrow(right).lazy(), on="k", how="left")
        v = x.col("v")
        asks = {"alone": [v.count().alias("c")], "with rows": [v.count().alias("c"), x.len().alias("n")], "with values": [v.count().alias("c"), v.min().alias("m")],
                "nulls": [v.is_null().sum().alias("c")], "computed": [(v == v).count().alias("c"), v.count().alias("d")]}
        out = [pa.table(f.group_by("g").agg(*a).sort("g").collect()).to_pydict() for a in asks.values()]
        return [*out, pa.table(f.select(v.count()).collect()).to_pydict(), pa.table(f.filter(v.is_not_null()).group_by("g").agg(v.count()).sort("g").collect()).to_pydict()]

    assert repr(rows(pl)) == repr(rows(polars))  # NaN isn't equal to itself


@pytest.fixture(scope="module")
def star():
    """Sales of 90,000 rows that refer to 3,000 shops and 40 makers. Shops with the same name differ in other columns, and some names are null."""
    rng = np.random.default_rng(8)
    n = 90_000
    i = np.arange(3000)
    return {
        "sales": pa.table({"shop": rng.integers(0, 3100, n), "maker": pa.array(rng.integers(0, 40, n), mask=rng.random(n) < 0.05), "v": rng.integers(-9, 99, n), "x": rng.random(n), "day": rng.integers(0, 5, n)}),
        "shops": pa.table({"shop": i, "name": pa.array([f"the shop with the number {k % 700}" for k in i], mask=i % 11 == 0), "city": pa.array([f"c{k % 13}" for k in i]),
                           "year": i % 7 + 2000, "month": pa.array(i % 12, mask=i % 5 == 0), "size": np.where(i % 2 == 1, 1.5, np.where(i % 3 == 0, -0.0, 0.0)), "open": i % 4 == 0}),
        "makers": pa.table({"maker": np.arange(40), "brand": [f"brand {k % 9}" for k in range(40)]}),
    }


STAR_KEYS = [["name"], ["city"], ["name", "city"], ["year", "month"], ["name", "day"], ["day", "name", "year"], ["brand"], ["brand", "name", "day", "city"], ["name", "size"], ["city", "open"], ["year", "month", "day"],
             ["name", "shop"]]


@pytest.mark.parametrize("keys", STAR_KEYS, ids="-".join)
@pytest.mark.parametrize("how", ["inner", "left", "filtered"])
def test_groups_by_columns_of_joined_tables(pl, star, keys, how):
    """Keys from one side of a join are compared once for each of its rows. Groups, their order, and what they show are as if nothing was joined."""
    def rows(x):
        t = {k: x.from_arrow(v).lazy() for k, v in star.items()}
        kind = "left" if how == "left" else "inner"
        order = {"maintain_order": "left"} if x is polars else {}
        f = t["sales"].join(t["shops"], on="shop", how=kind, **order).join(t["makers"], on="maker", how=kind, **order)
        if how == "filtered":
            f = f.filter(x.col("v") != 3)
        v = x.col("v")
        out = []
        for asks in ([v.sum().alias("s"), x.len().alias("n"), v.filter(x.col("day") == 1).count().alias("f")], [v.median().alias("m")], [v.n_unique().alias("u"), x.col("name").first().alias("first"), v.max().alias("top")]):
            g = pa.table(f.group_by(*keys, maintain_order=True).agg(*asks).collect() if x is polars else f.group_by(*keys).agg(*asks).collect())
            out.append(repr(g.to_pydict()))
        g = f.group_by(*keys).agg(v.sum().alias("s")).filter(x.col("s") > 50)
        g = g.with_columns(maker=x.col("s") % 40).join(t["makers"], on="maker") if "brand" not in keys else g
        out.append(repr(sorted(map(repr, pa.table(g.collect()).to_pylist()))))
        return out

    # Which zero Polars shows is an ambiguity, see tests/divergences.py. It has to be the one that comes without a join.
    signless = lambda parts: [p.replace("-0.0", "0.0") for p in parts]  # noqa: E731
    got = rows(pl)
    assert signless(got) == signless(rows(polars))
    if "size" in keys and how == "inner":
        t = {k: pl.from_arrow(v).lazy() for k, v in star.items()}
        joined = pl.from_arrow(pa.table(t["sales"].join(t["shops"], on="shop").join(t["makers"], on="maker").collect())).lazy()
        want = pa.table(joined.group_by(*keys).agg(pl.col("v").median().alias("m")).collect())
        assert "-0.0" in got[1] and got[1] == repr(want.to_pydict())


@pytest.mark.parametrize("different", [40, 9_000, 400_000], ids=["few", "some", "nearly all"])
@pytest.mark.parametrize("keys", [["text"], ["a", "b"], ["b", "text", "day"], ["zero", "text", "a"], ["b", "open"]], ids="-".join)
@pytest.mark.parametrize("how", ["whole", "sliced", "filtered", "joined"])
def test_groups_of_rows_in_memory_show_their_first_row(pl, different, keys, how):
    """Several keys, or texts, come from the first row of each group. Rows lie in blocks of any size, and more than one unit has them."""
    rng = np.random.default_rng(different)
    n = 420_000
    i = rng.integers(0, different, n)
    t = pa.table({"text": pa.array([f"no {k}" if k % 3 else f"a text that is number {k}" for k in i], mask=i % 13 == 0), "a": pa.array(i * 7 - 90, mask=i % 17 == 0), "b": pa.array((i % 911).astype("int16")),
                  "day": pa.array((i % 50).astype("int32"), pa.date32()), "zero": np.where(np.arange(n) % 2 == 1, -0.0, 0.0), "open": i % 4 == 0, "v": rng.integers(-9, 99, n)})
    cuts = [0, 3, 90_000, 90_001, 250_000, n]
    t = pa.concat_tables([t.slice(a, b - a) for a, b in zip(cuts, cuts[1:])])
    side = pa.table({"b": np.arange(900).astype("int16"), "w": np.arange(900) % 77})

    def rows(x):
        f = x.from_arrow(t).lazy()
        if how == "sliced":
            f = f.slice(77_777, 300_000)
        if how == "filtered":
            f = f.filter(x.col("v") % 5 != 0)
        if how == "joined":
            f = f.join(x.from_arrow(side).lazy(), on="b", **({"maintain_order": "left"} if x is polars else {}))
        g = f.group_by(*keys, **({"maintain_order": True} if x is polars else {})).agg(x.col("v").sum().alias("s"), x.len().alias("n"), x.col("a").max().alias("top"), x.col("zero").first().alias("first"))
        later = g.filter(x.col("s") > 50).select(*reversed(keys), "n")
        return [pa.table(q.collect()).to_pydict() for q in (g, later)]

    got, want = rows(pl), rows(polars)
    if "zero" in keys:
        # Which zero Polars shows is an ambiguity, see tests/divergences.py. Zeros of both signs are equal here.
        assert repr(got[0]["zero"]) == repr(got[0]["first"])
    del want[0]["first"], got[0]["first"]
    # The lists are too long for pytest to say what differs.
    assert [a == b for a, b in zip(got, want)] == [True, True]


@pytest.mark.parametrize("type", [pa.int64(), pa.int16(), pa.uint32(), pa.uint64(), pa.date32()], ids=str)
@pytest.mark.parametrize("span, n", [(9_000, 70_000), (20_000, 400_000), (30_000, 1_100_000)])
@pytest.mark.parametrize("nulls", [False, True])
def test_groups_of_integers_that_lie_close_together(pl, type, span, n, nulls):
    """Every unit has a slot for each number that a key can be. Groups, their order and every aggregate are as in Polars."""
    rng = np.random.default_rng(span + n)
    k = rng.integers(0, span, n)
    k[k % 7 == 3] //= 2  # some numbers never occur
    low = {pa.int64(): -(2**63) + 5, pa.int16(): -4_000, pa.uint32(): 2**32 - span, pa.uint64(): 2**64 - span, pa.date32(): -100}[type]
    k = k.astype("uint64") + np.uint64(low) if type == pa.uint64() else k + low
    late = np.arange(n) > n // 2
    t = pa.table({"k": pa.array(k.astype(type.to_pandas_dtype()) if type != pa.date32() else k.astype("int32"), type if type != pa.date32() else pa.int32(), mask=k % 97 == 5 if nulls else None),
                  "i": rng.integers(-(2**40), 2**40, n), "small": pa.array(rng.integers(-9, 99, n), mask=late & (k % 5 == 0)), "f": pa.array(rng.integers(-99, 99, n) / 4, mask=k % 11 == 1),
                  "u": pa.array(rng.integers(0, 250, n).astype("uint8"))})
    t = t.set_column(0, "k", t["k"].cast(type))

    def rows(x):
        c = x.col
        asks = [c("i").sum().alias("a"), c("small").sum().alias("b"), c("small").count().alias("c"), c("small").mean().alias("d"), x.len().alias("e"), c("f").sum().alias("g"), c("f").min().alias("h"), c("f").max().alias("i"),
                c("small").min().alias("j"), c("i").max().alias("l"), c("u").min().alias("m"), c("u").max().alias("n"), c("small").first().alias("o"), c("small").last().alias("p"), c("u").sum().alias("q"), c("f").count().alias("r")]
        out = []
        # Many aggregates take more room than the slots may have, so they also come a few at a time.
        for part in [asks[i:i + 2] for i in range(0, len(asks), 2)] + [asks]:
            g = x.from_arrow(t).lazy().group_by("k", **({"maintain_order": True} if x is polars else {})).agg(*part)
            out.append(pa.table(g.collect()).to_pydict())
        return out

    assert [a == b for a, b in zip(rows(pl), rows(polars), strict=True)] == [True] * 9


def test_a_spread_of_close_integers_is_that_of_polars(pl):
    rng = np.random.default_rng(3)
    t = pa.table({"k": rng.integers(0, 12_000, 400_000), "f": rng.random(400_000)})
    got, want = (pa.table(x.from_arrow(t).lazy().group_by("k").agg(x.col("f").std().alias("s"), x.col("f").sum().alias("t")).sort("k").collect()) for x in (pl, polars))
    assert got["k"].equals(want["k"])
    for c in "st":
        np.testing.assert_allclose(got[c].to_numpy(), want[c].to_numpy(), rtol=1e-12)


@pytest.mark.parametrize("late", [16_383, 16_384, 30_000, 299_999])
def test_the_last_of_close_integers_comes_late(pl, late):
    """All numbers but one have a row after the first batch of each unit."""
    k = np.arange(300_000) * 7 % 10_000
    k[late] = 10_000
    t = pa.table({"k": k, "v": np.arange(300_000)})
    got, want = (pa.table(x.from_arrow(t).lazy().group_by("k").agg(x.col("v").sum(), x.len().alias("n")).sort("k").collect()).to_pydict() for x in (pl, polars))
    assert got == want


@pytest.mark.parametrize("nulls", [False, True])
@pytest.mark.parametrize("span, n", [(9_000, 70_000), (40_000, 700_000)])
def test_windows_over_integers_that_lie_close_together(pl, span, n, nulls):
    """Rows are numbered by their group with a slot for each number a key can be."""
    rng = np.random.default_rng(n)
    k = rng.integers(0, span, n)
    k[k % 7 == 3] //= 2
    t = pa.table({"k": pa.array(k.astype("int32") - 5_000, mask=k % 97 == 5 if nulls else None), "v": rng.permutation(n), "w": rng.integers(0, 9, n)})

    def rows(x):
        c, f = x.col, x.from_arrow(t).lazy()
        keep = {"maintain_order": True} if x is polars else {}
        return [pa.table(q.collect()).to_pydict() for q in (
            f.select("k", c("v").rank("ordinal").over("k").alias("r"), c("v").max().over("k").alias("m"), c("v").shift(1).over("k").alias("s")),
            f.group_by("k", **keep).agg(c("v").median().alias("m"), c("w").n_unique().alias("u")),
            f.unique(subset=["k"], keep="first", **keep), f.unique(subset=["k"], keep="last", **keep), f.unique(subset=["k"], keep="none", **keep))]

    assert [a == b for a, b in zip(rows(pl), rows(polars), strict=True)] == [True] * 5


@pytest.mark.parametrize("twins", ["none", "far", "near", "null", "odd", "filtered"])
def test_several_keys_that_seldom_repeat(pl, twins):
    """Rows are grouped by a hash of their keys, and rows that share one are compared afterwards."""
    n = 1_200_000
    rng = np.random.default_rng(len(twins))
    a, b, f = rng.integers(0, 1000, n), rng.permutation(n), rng.integers(0, 50, n) / 4
    s = np.array([f"t{i}" for i in range(300)] + [f"a text of more than twelve bytes {i}" for i in range(300)], dtype=object)[rng.integers(0, 600, n)]
    # The rows with keys that another row has too: in another unit, or close by.
    to = rng.choice(np.arange(n // 2, n), 300, replace=False)
    of = {"near": to - 7}.get(twins, to - n // 2)
    null = np.zeros(n, dtype=bool)
    if twins != "none":
        for x in (a, b, f, s): x[to] = x[of]
    if twins == "null":
        null[to] = null[of] = True
        null[to[:50]] = False
    if twins == "odd":
        f[of], f[to] = 0.0, -0.0
        f[of[:100]], f[to[:100]] = np.nan, -np.nan
    t = pa.table({"a": a, "b": pa.array(b, mask=null), "f": pa.array(f, from_pandas=False), "s": pa.array(s, pa.string()), "v": rng.normal(0, 1, n).round(3), "w": np.arange(n)})

    def rows(x):
        c, q = x.col, x.from_arrow(t).lazy()
        if twins == "filtered": q = q.filter(c("w") % 5 != 3)
        keep = {"maintain_order": True} if x is polars else {}
        q = q.group_by("a", "b", "f", "s", **keep).agg(c("w").sum(), x.len().alias("n"), c("v").max().alias("m"), c("w").first().alias("first"), c("w").last().alias("last"))
        return pa.table(q.collect()).combine_chunks()

    got, want = rows(pl), rows(polars)
    assert got.num_rows == want.num_rows and (got.num_rows < n) == (twins != "none")
    assert [k for k in want.column_names if got[k].to_pylist() != want[k].to_pylist() and not (k == "f" and np.array_equal(got[k].to_numpy(), want[k].to_numpy(), equal_nan=True))] == []


@pytest.mark.parametrize("text", [False, True], ids=["all move along", "a text stays"])
@pytest.mark.parametrize("down", [False, True])
@pytest.mark.parametrize("form", ["even", "odd floats", "odd late", "close together", "few", "two scales", "clusters", "ints", "single", "nulls", "two keys"])
def test_long_sorts_move_columns_along(pl, form, down, text):
    """The numbers that rows are sorted by are turned back into the key, but for floats that are equal to others with other bits. Rows that are equal stay in order."""
    n = 600_000
    rng = np.random.default_rng(n)
    v = rng.normal(0, 1e3, n)
    odd = np.array([-0.0, 0.0, np.nan, -np.nan, np.inf, -np.inf])
    if form == "odd floats": v[::7] = odd[rng.integers(0, 6, len(v[::7]))]
    elif form == "odd late": v[[40_000, 300_000, n - 3, n - 1]] = -0.0
    elif form == "close together": v = np.where(rng.random(n) < 0.999, 1 + rng.integers(0, 10**6, n) * 2.0**-52, v * 1e300)
    elif form == "few": v = rng.integers(0, 3, n) / 2
    elif form == "two scales": v = np.where(rng.random(n) < 0.5, rng.integers(0, 2**20, n), 2.0**1000 + rng.integers(0, 2**20, n) * 2.0**960)
    elif form == "clusters": v = rng.integers(0, 14, n) * 2**40 + rng.integers(0, 2**20, n)
    elif form == "ints": v = rng.integers(-(2**63), 2**63 - 1, n)
    elif form == "single": v = v.astype(np.float32)
    mask = rng.random(n) < 0.1 if form == "nulls" else None
    t = pa.table({"v": pa.array(v, mask=mask, from_pandas=False), "row": np.arange(n), "w": rng.integers(0, 9, n, dtype=np.int32)} | ({"s": pa.array(np.arange(n).astype(str))} if text else {}))
    by = ["v", "w"] if form == "two keys" else ["v"]
    got = pa.table(pl.from_arrow(t).lazy().sort(by, descending=down).collect()).combine_chunks()

    # NaN is the largest number, and null comes first.
    rank = np.where(np.isnan(v), np.inf, v) + 0.0 if v.dtype.kind == "f" else v
    rank = np.unique(rank, return_inverse=True)[1] * 2 + (np.isnan(v) if v.dtype.kind == "f" else 0)
    rank = -rank if down else rank
    if mask is not None: rank[mask] = -(2**62)
    w = t["w"].to_numpy().astype(np.int64)
    order = np.lexsort((-w if down else w, rank)) if form == "two keys" else np.argsort(rank, kind="stable")
    assert np.array_equal(got["row"].to_numpy(), order)
    want = t.take(pa.array(order)).combine_chunks()
    bits = {"v": lambda c: c.fill_null(0).to_numpy(zero_copy_only=False).tobytes(), "s": lambda c: c.to_pylist()}
    assert [c for c in t.column_names if bits.get(c, lambda x: x)(got[c].combine_chunks()) != bits.get(c, lambda x: x)(want[c].combine_chunks())] == []
    assert got["v"].null_count == want["v"].null_count


@pytest.mark.parametrize("n", [3_000, 400_000])
def test_joins_whose_order_nobody_sees(pl, n):
    """A small left side is joined in the order of the large right one, if a group_by and a sort by its keys follow. Whoever can tell gets the left side's order."""
    rng = np.random.default_rng(n)
    few = n // 10
    left = pa.table({"k": rng.permutation(few * 2)[:few], "a": rng.integers(0, 9, few), "z": np.where(rng.random(few) < 0.5, 0.0, -0.0)})
    right = pa.table({"k": rng.integers(0, few * 2, n), "b": rng.integers(0, 7, n), "v": rng.integers(0, 1000, n), "f": rng.normal(0, 1, n).round(3)})

    def results(x):
        c = x.col
        keep, group = ({"maintain_order": "left_right"}, {"maintain_order": True}) if x is polars else ({}, {})
        j = x.from_arrow(left).lazy().join(x.from_arrow(right).lazy(), on="k", how="inner", **keep)
        total = [c("v").sum().alias("s"), x.len().alias("n"), c("v").max().alias("m")]
        ends = [c("v").first().alias("first"), c("k").last().alias("last")]
        s = {"maintain_order": True} if x is polars else {}
        hidden = [
            j.group_by("a", "b", **group).agg(*total).sort("b", "a", **s),
            j.filter(c("v") > 100).with_columns((c("v") + c("a")).alias("w")).group_by("a", **group).agg(*total, c("w").min(), c("f").mean()).sort("a", **s),
            j.group_by(c("a").alias("x"), "b", **group).agg(*total).rename({"b": "y"}).select(c("y").alias("q"), "x", "s").sort("x", "q", descending=[True, False], **s),
            j.select(c("v").sum(), c("b").n_unique()),
        ]
        seen = [
            j, j.group_by("a", "b", **group).agg(*total), j.group_by("a", "b", **group).agg(*total).sort("b", **s), j.group_by("a", "b", **group).agg(*total, *ends).sort("a", "b", **s),
            j.group_by("a", "b", **group).agg(*total).with_columns((c("a") % 2).alias("a")).sort("a", "b", **s), j.group_by("a", "b", **group).agg(*total).slice(3, 5).sort("a", "b", **s),
            j.slice(5, n // 20).group_by("a", **group).agg(*total).sort("a", **s), j.with_columns(c("v").cum_sum().alias("v")).group_by("a", **group).agg(*total).sort("a", **s),
            j.unique(subset=["a"], keep="first", **s).group_by("a", **group).agg(*total).sort("a", **s), j.sort("b", **s).group_by("a", **group).agg(*ends).sort("a", **s),
            j.select(c("v").first(), c("k").last()),
        ]
        return [pa.table(q.collect()) for q in hidden + seen]

    got, want = results(pl), results(polars)
    for a, b in zip(got, want, strict=True):
        assert a.column_names == b.column_names and a.num_rows == b.num_rows
    assert [i for i, (a, b) in enumerate(zip(got, want)) if any(not np.allclose(a[x].to_numpy(), b[x].to_numpy(), rtol=1e-9, atol=1e-9) for x in a.column_names)] == []

    # Both zeros are one group, which shows the one of its first row. Which one Polars shows depends on its threads.
    j = pl.from_arrow(left).lazy().join(pl.from_arrow(right).lazy(), on="k")
    first = np.isin(left["k"].to_numpy(), right["k"].to_numpy()).argmax()
    shown = pa.table(j.group_by("z").agg(pl.len()).sort("z").collect())["z"].to_numpy()
    assert np.signbit(shown).tolist() == [np.signbit(left["z"].to_numpy()[first])]


@pytest.mark.parametrize("how", ["inner", "left"])
@pytest.mark.parametrize("cuts", [[], [1_000_003, 1_010_000, 1_010_001, 3_000_000]], ids=["one block", "blocks of any length"])
def test_rows_picked_from_all_over_a_long_table(pl, how, cuts):
    """Picks in no order from columns longer than the caches are sorted by region first. Regions don't stop where the blocks of a table do."""
    rng = np.random.default_rng(len(cuts))
    n, long = 1_300_000, 4_300_000
    key = rng.permutation(long + long // 10)[:long]
    texts = pa.array([f"t{i}" for i in range(500)] + ["a text of more than twelve bytes, " + "x" * (i % 40) for i in range(500)])
    right = pa.table({"k": key, "i": np.arange(long), "f": key / 8, "s": texts.take(pa.array(key % 1000)), "d": pa.array(key % 9999, pa.int32()), "b": key % 3 == 0, "n": pa.array(key, mask=key % 7 == 0)})
    if cuts:
        ends = [0, *cuts, long]
        right = pa.concat_tables([right.slice(a, b - a) for a, b in zip(ends, ends[1:])])
    left = pa.table({"k": rng.integers(0, long + long // 10, n), "row": np.arange(n)})
    got = pa.table(pl.from_arrow(left).lazy().join(pl.from_arrow(right).lazy(), on="k", how=how).collect()).combine_chunks()

    place = np.full(long + long // 10, -1)
    place[key] = np.arange(long)
    at = place[left["k"].to_numpy()]
    if how == "inner":
        left, at = left.filter(pa.array(at >= 0)), at[at >= 0]
    want = right.take(pa.array(at, mask=at < 0))
    assert got["row"].equals(left["row"])
    assert [c for c in ("i", "f", "s", "d", "b", "n") if not got[c].cast(want[c].type).combine_chunks().equals(want[c].combine_chunks())] == []


def test_four_bytes_picked_from_all_over_a_long_table(pl):
    long, n = 8_500_000, 2_200_000
    rng = np.random.default_rng(5)
    key = rng.permutation(long).astype(np.int32)
    asked = rng.integers(0, long, n, dtype=np.int32)
    right = pa.table({"k": key, "i": pa.array(np.arange(long), pa.int32()), "f": pa.array(np.arange(long), pa.float32())})
    got = pa.table(pl.from_arrow(pa.table({"k": asked})).lazy().join(pl.from_arrow(right).lazy(), on="k").collect())
    place = np.empty(long, np.int32)
    place[key] = np.arange(long)
    assert np.array_equal(got["i"].to_numpy(), place[asked]) and np.array_equal(got["f"].to_numpy(), place[asked].astype(np.float32))


def test_products_at_the_edge_of_32_bits(pl):
    """Small integers are multiplied several at a time. One that doesn't fit 32 bits is enough for the slow way, wherever it is."""
    edge = [2**31 - 1, 2**31, -(2**31), -(2**31) - 1, 2**32 - 1, 2**32, -(2**32), 0, 1, -1]
    for at in (0, 70, 999):
        for x in edge:
            for y in (3, -3, 2**30, -(2**30)):
                a, b = np.arange(1000) - 500, np.arange(1000) % 7 - 3
                a[at], b[at] = x, y
                t = pl.from_arrow(pa.table({"a": a, "b": b, "u": np.abs(a).astype(np.uint64), "w": np.abs(b).astype(np.uint64)}))
                c = pl.col
                got = pa.table(t.select((c("a") * c("b")).alias("p"), (c("b") * c("a")).alias("q"), (c("a") * y).alias("r"), (y * c("b")).alias("s"), (c("u") * c("w")).alias("t")))
                want = [a * b, b * a, a * y, y * b, np.abs(a).astype(np.uint64) * np.abs(b).astype(np.uint64)]
                assert [np.array_equal(got[i].to_numpy(), w) for i, w in enumerate(want)] == [True] * 5, (at, x, y)


@pytest.mark.parametrize("groups", [3, 200, 600, 5000])
def test_few_groups_of_texts(pl, groups):
    """With few groups a key is compared with the last one that had its place, which says nothing about long texts, and never finds the null key."""
    rng = np.random.default_rng(groups)
    names = [None, "", "a", "a" * 12, "a" * 13, "b" + "a" * 12, "a" * 12 + "b"] + [f"{'long and ' * (i % 3)}{i}" for i in range(groups)]
    k = pa.array([names[i] for i in rng.integers(0, len(names), 60_000)])
    t = pa.table({"k": k, "n": pa.array(rng.integers(0, groups, 60_000) * 2**40, mask=rng.random(60_000) < 0.1), "v": rng.integers(-99, 99, 60_000) / 8})
    for by in (["k"], ["n"], ["k", "n"]):
        got, want = (pa.table(x.from_arrow(t).lazy().group_by(by, **({"maintain_order": True} if x is polars else {})).agg(x.col("v").sum(), x.len().alias("c")).collect()).to_pydict() for x in (pl, polars))
        assert [c for c in want if got[c] != want[c]] == []


@pytest.mark.parametrize("keys", [["a", "b"], ["a"], ["b", "d"], ["long"], ["wide"]], ids="-".join)
@pytest.mark.parametrize("late", ["never", "a few", "many", "all different"])
def test_groups_that_workers_keep_from_unit_to_unit(pl, tmp_path, keys, late):
    """Without floats a worker has one table for all its units, until these are too different. The order of the groups doesn't show who had which unit."""
    rng = np.random.default_rng(3)
    n, half = 1_200_000, 700_000
    a, b, wide = rng.integers(0, 40, n), rng.integers(0, 30, n), rng.integers(0, 900, n) * 1_000_003
    if late == "a few":
        rows = half + rng.choice(n - half, 60, replace=False)
        a[rows], b[rows], wide[rows] = rng.integers(40, 90, 60), rng.integers(30, 60, 60), rng.integers(0, 50, 60) - 60
    elif late == "many":
        a[half:] += rng.integers(0, 400, n - half)
        wide[half:] += rng.integers(0, 9, n - half)
    elif late == "all different":
        a[half:], wide[half:] = np.arange(half, n), np.arange(half, n) * 77
    big = rng.integers(-9, 9, n)
    big[half:] *= 2**48
    t = pa.table({"a": pa.array([f"a{i}" for i in a], mask=a == 41), "b": pa.array(b, mask=(b == 7) & (np.arange(n) > half)), "d": pa.array(b % 7, pa.int32()), "wide": wide,
                  "long": [f"a text that has no room beside its length, {i}" for i in a], "v": pa.array(rng.integers(-99, 99, n), mask=(b == 3) & (np.arange(n) % 5 == 0)), "big": big})
    # Row groups are units, which have dictionaries of their own.
    pq.write_table(t, tmp_path / "t.parquet", row_group_size=15_000)

    def rows(x, only):
        c = x.col
        f = x.scan_parquet(tmp_path / "t.parquet")
        if only: f = f.filter(c("v") > 90)
        aggs = [c("v").sum().alias("s"), (c("big") // 16).sum().alias("t"), c("v").count().alias("c"), x.len().alias("n"), c("v").min().alias("l"), c("big").max().alias("m")]
        return pa.table(f.group_by(keys, **({"maintain_order": True} if x is polars else {})).agg(*aggs).collect()).to_pydict()

    for only in (False, True):
        got, want = rows(pl, only), rows(polars, only)
        assert [k for k in want if got[k] != want[k]] == []


@pytest.mark.parametrize("nulls", [False, True])
@pytest.mark.parametrize("late", [0, 300, 40_000], ids=["all known", "some come late", "many come late"])
@pytest.mark.parametrize("form", ["short", "long", "sparse", "float"])
def test_groups_of_keys_that_some_rows_tell(pl, form, late, nulls):
    """A look at some rows finds the keys, of which all units then share a table. Keys that come later belong to the units that have them, and to more than one."""
    rng = np.random.default_rng(late)
    n = 1_300_000
    k = rng.integers(0, 9_000, n)
    if late:
        rows = np.flatnonzero((np.arange(n) > n // 2) & (rng.random(n) < 0.05))
        k[rows] = 10_000 + rng.integers(0, late, len(rows))
    values = {"short": lambda: pa.array([f"k{i}" for i in range(50_000)]), "long": lambda: pa.array([f"a key that is long, {i}" for i in range(50_000)]),
              "sparse": lambda: pa.array(np.arange(50_000) * 1_000_003 - 7), "float": lambda: pa.array(np.where(np.arange(50_000) == 9, np.nan, np.arange(50_000) / 8 - 1))}[form]()
    t = pa.table({"k": values.take(pa.array(k, mask=k % 97 == 5 if nulls else None)), "i": rng.integers(-(2**40), 2**40, n), "small": pa.array(rng.integers(-9, 99, n), mask=(np.arange(n) > n // 2) & (k % 5 == 0)),
                  "f": pa.array(rng.integers(-99, 99, n) / 4, mask=k % 11 == 1)})

    def rows(x):
        c = x.col
        asks = ([c("i").sum().alias("a"), c("small").count().alias("c"), x.len().alias("e")], [c("small").sum().alias("b"), c("f").min().alias("h")], [c("small").last().alias("p"), c("f").sum().alias("g")], [c("i").max().alias("l"), c("f").max().alias("i")])
        # NaN isn't equal to itself, but its text is.
        return [repr(pa.table(x.from_arrow(t).lazy().group_by("k", **({"maintain_order": True} if x is polars else {})).agg(*a).collect()).to_pydict()) for a in asks]

    assert [a == b for a, b in zip(rows(pl), rows(polars), strict=True)] == [True] * 4
