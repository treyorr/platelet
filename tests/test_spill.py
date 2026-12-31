"""What doesn't fit the memory goes to a file, and nobody can tell from the results. `--spill` runs the whole suite so."""

import os
import sys
import threading

import numpy as np
import pyarrow as pa
import pyarrow.parquet as pq
import pytest

from harness import import_platelet
from test_engine import run

MB = 1_000_000
ROWS = 1_500_000


@pytest.fixture(scope="module")
def pl():
    pl = import_platelet()
    try:
        pl.set_memory_limit(1 << 60)
    except pl.UnsupportedError:
        pytest.skip("a build for a sanitizer has no limit")
    return pl


@pytest.fixture(autouse=True)
def usual(pl):
    yield
    pl.set_memory_limit(None)


@pytest.fixture(scope="module")
def tables(pl):
    """Arrow has the memory of these, so it doesn't count."""
    r = np.random.default_rng(5)
    words = np.array([f"{'long ' * (i % 6)}word {i}" for i in range(50_000)])
    left = pa.table({
        "row": np.arange(ROWS),
        "key": r.integers(0, 1 << 50, ROWS),
        "id": r.integers(0, ROWS, ROWS),
        "few": r.integers(0, 40, ROWS),
        "x": pa.array(np.where(r.random(ROWS) < 0.01, -0.0, r.normal(size=ROWS)), mask=r.random(ROWS) < 0.05),
        "text": pa.array(words[r.integers(0, len(words), ROWS)], mask=r.random(ROWS) < 0.02),
        "day": pa.array(r.integers(0, 20_000, ROWS).astype("int32"), pa.date32()),
    })
    right = pa.table({"id": r.integers(0, ROWS, ROWS // 2), "y": r.random(ROWS // 2), "name": words[r.integers(0, len(words), ROWS // 2)]})
    return pl.DataFrame(left), pl.DataFrame(right)


QUERIES = {
    "sort": lambda pl, f, g: f.sort("key"),
    "sort by text": lambda pl, f, g: f.sort("text", "x", descending=[False, True]),
    "sort by few": lambda pl, f, g: f.sort("few", "day"),
    "groups": lambda pl, f, g: f.group_by("id", maintain_order=True).agg(pl.col("x").sum(), pl.len(), pl.col("day").max(), low=pl.col("x").min()),
    "groups by text": lambda pl, f, g: f.group_by("text", maintain_order=True).agg(pl.col("x").mean(), pl.col("key").n_unique()),
    "groups by several": lambda pl, f, g: f.group_by("text", "few", "day", maintain_order=True).agg(pl.col("x").sum(), pl.col("row").first()),
    "median": lambda pl, f, g: f.group_by("few", maintain_order=True).agg(pl.col("x").median(), pl.col("key").quantile(0.9)),
    "join": lambda pl, f, g: f.join(g, on="id"),
    "left join": lambda pl, f, g: f.join(g, on="id", how="left"),
    "full join": lambda pl, f, g: f.select("id", "row").join(g, on="id", how="full"),
    "join by text": lambda pl, f, g: f.select("text", "row").join(g.unique("name"), left_on="text", right_on="name"),
    "join and sort": lambda pl, f, g: f.join(g, on="id").sort("y", "row").select("row", "name", "y"),
    "windows": lambda pl, f, g: f.select("row", a=pl.col("x").sum().over("id"), b=pl.col("x").cum_sum().over("few"), c=pl.col("key").rank("min").over("few"), d=pl.col("text").shift(1).over("few")),
    "unique": lambda pl, f, g: f.unique(["id", "few"]),
    "tail of a filter": lambda pl, f, g: f.filter(pl.col("few") > 3).tail(900_000),
    "twice": lambda pl, f, g: pl.concat([f.sort("key"), f.sort("day")]),
}


def table(frame):
    """What the frame holds, to the last bit: floats as integers."""
    t = pa.table(frame).combine_chunks()
    bits = [c.combine_chunks().view(pa.int64()) if pa.types.is_floating(c.type) else c for c in t.columns]
    return pa.table(bits, names=t.column_names)


def spilled():
    from platelet import _engine

    return _engine.spilled()


@pytest.mark.parametrize("name", QUERIES)
def test_the_limit_changes_no_bit(pl, tables, name):
    query = QUERIES[name](pl, *tables)
    want = table(query.collect())
    spilled()
    for limit in (120 * MB, 60 * MB):
        pl.set_memory_limit(limit)
        assert table(query.collect()).equals(want), limit
    assert spilled() > 5 * MB
    # What is in the file can be used like anything else, by several queries at once.
    held = query.collect()
    got = [None] * 4

    def work(i):
        got[i] = held.select(pl.len(), rows=pl.col(held.columns[0]).count()).collect().rows()

    threads = [threading.Thread(target=work, args=[i]) for i in range(4)]
    [t.start() for t in threads]
    [t.join() for t in threads]
    assert got == [[(want.num_rows, want.num_rows - want.column(0).null_count)]] * 4


KEYS = {
    "whole": lambda r, n: pa.array(r.integers(-n, n, n) * 1_000_003, mask=r.random(n) < 0.002),
    "short text": lambda r, n: pa.array([f"k{i}" for i in r.integers(0, 2 * n, n)], mask=r.random(n) < 0.002),
    "long text": lambda r, n: pa.array([f"{'long ' * (i % 6)}key {i}" for i in r.integers(0, 2 * n, n)], mask=r.random(n) < 0.002),
}


@pytest.mark.parametrize("key", [*KEYS, "several"])
def test_joins_whose_index_has_no_room(pl, key):
    """The keys of both sides are dealt to shards then. All kinds of joins find the same rows in the same order."""
    from platelet import _engine

    r = np.random.default_rng(9)

    def side(n, name, twice):
        made = {key: KEYS[key](r, n)} if key in KEYS else {"a": pa.array(r.integers(0, 600, n) * 1_000_003, mask=r.random(n) < 0.002), "b": [f"some long text {i}" for i in r.integers(0, 600, n)]}
        t = pa.table({**made, name: np.arange(n)})
        return pl.DataFrame(t if twice else pa.table(pl.DataFrame(t).unique([*made]).collect()))

    on = [key] if key in KEYS else ["a", "b"]
    for f, g in ((side(300_000, "x", True), side(90_000, "y", True)), (side(20_000, "x", False), side(300_000, "y", True)), (side(20_000, "x", True), side(300_000, "y", False))):
        # A row that both sides have, whatever the draw.
        both = f.head(5_000).join(g.head(5_000), how="cross", suffix="_").head(1).select(*on)
        queries = [f.join(g, on=on, how=how, nulls_equal=equal) for how in ("inner", "left", "full", "semi", "anti") for equal in (False, True)]
        queries += [f.join(both, on=on, how="inner"), f.join(g, on=on).group_by("x").agg(pl.len(), pl.col("y").sum()).sort("x")]
        want = [table(q.collect()) for q in queries]
        checked = [_fails(pl, f, g, on, how) for how in ("1:m", "m:1")]
        _engine.set_budget(1)
        try:
            for q, w in zip(queries, want):
                assert table(q.collect()).equals(w), q.explain()
            assert [_fails(pl, f, g, on, how) for how in ("1:m", "m:1")] == checked
        finally:
            _engine.set_budget(0)
    assert want[0].num_rows > 100


def _fails(pl, f, g, on, validate):
    try:
        return f.join(g, on=on, validate=validate).collect().height
    except pl.PlateletError as e:
        return str(e)


def test_files_from_what_is_in_a_file(pl, tables, tmp_path):
    f, g = tables
    query = f.join(g, on="id").sort("key", "y")
    query.write_parquet(tmp_path / "all.parquet")

    pl.set_memory_limit(60 * MB)
    spilled()
    query.write_parquet(tmp_path / "little.parquet")
    assert spilled() > 5 * MB
    assert pq.read_table(tmp_path / "all.parquet").equals(pq.read_table(tmp_path / "little.parquet"))


def test_the_file_has_no_name(pl, tables, tmp_path):
    f, _ = tables
    want = table(f.sort("key").collect())
    pl.set_memory_limit(60 * MB, spill=tmp_path)
    spilled()
    held = f.sort("key").collect()
    assert spilled() > 5 * MB and list(tmp_path.iterdir()) == []
    # What went to the old file is read from there.
    pl.set_memory_limit(60 * MB)
    assert table(held).equals(want)


def test_no_file_if_nobody_wants_one(pl, tables):
    f, _ = tables
    pl.set_memory_limit(40 * MB, spill=False)
    spilled()
    with pytest.raises(pl.MemoryLimitError, match="see set_memory_limit"):
        f.sort("key").collect()
    assert spilled() == 0


def test_a_folder_that_takes_no_file(pl, tables, tmp_path):
    for wrong in (tmp_path / "none", __file__):
        with pytest.raises(NotADirectoryError, match="can't spill to a folder"):
            pl.set_memory_limit(None, spill=wrong)
    with pytest.raises(TypeError):
        pl.set_memory_limit(None, spill=3)


@pytest.mark.skipif(sys.platform == "win32", reason="Windows has no limit on the size of a file that a process writes")
def test_a_folder_whose_files_must_be_short_takes_none(pl, tables, tmp_path):
    """It is as good as none."""
    import resource

    pl.set_memory_limit(None, spill=False)
    before = resource.getrlimit(resource.RLIMIT_FSIZE)
    resource.setrlimit(resource.RLIMIT_FSIZE, (1 << 20, before[1]))
    try:
        pl.set_memory_limit(40 * MB, spill=tmp_path)
        with pytest.raises(pl.MemoryLimitError):
            tables[0].sort("key").collect()
    finally:
        resource.setrlimit(resource.RLIMIT_FSIZE, before)


def test_analyze_says_what_went_to_disk(pl, tables):
    f, _ = tables
    query = f.sort("key").group_by("id").agg(pl.col("x").sum())
    assert "written to disk" not in query.explain(analyze=True)
    pl.set_memory_limit(60 * MB)
    line = next(line for line in query.explain(analyze=True).splitlines() if "sort" in line)
    assert int(line.split(" MB written to disk")[0].split()[-1]) > 5


@pytest.mark.skipif(sys.platform == "win32", reason="Windows has no fork")
def test_a_child_of_fork_reads_what_its_parent_spilled():
    code = """
import os, numpy as np, platelet as pl
from platelet import _engine
f = pl.DataFrame({"a": np.random.default_rng(1).integers(0, 1 << 40, 3_000_000)})
pl.set_memory_limit(60_000_000)
held = f.sort("a").collect()
want = held.select(pl.col("a").sum()).rows()
assert _engine.spilled() > 5_000_000
child = os.fork()
if not child:
    good = pl.DataFrame({"a": [1]}).rows() == [(1,)] and held.to_numpy()[:, 0].sum() == want[0][0]
    del held
    os._exit(0 if good else 1)
assert os.waitstatus_to_exitcode(os.waitpid(child, 0)[1]) == 0
print(held.select(pl.col("a").sum()).rows() == want)
"""
    assert run(code).strip() == "True"


def test_the_folder_from_the_environment(tmp_path):
    code = """
import numpy as np, platelet as pl
from platelet import _engine
f = pl.DataFrame({"a": np.random.default_rng(1).integers(0, 1 << 40, 3_000_000)})
try:
    print(f.sort("a").collect().height, _engine.spilled() > 5_000_000)
except MemoryError as e:
    print(type(e).__name__)
"""
    small = {"PLATELET_MEMORY_LIMIT": "40000000"}
    assert run(code, **small).strip() == run(code, **small, PLATELET_SPILL=str(tmp_path)).strip() == "3000000 True"
    assert run(code, **small, PLATELET_SPILL="off").strip() == "MemoryLimitError"
    assert run(code).strip() == "3000000 False"
