"""Frames that hold the same memory: which columns a result shares, that they outlive the frames they came from, and that they don't
keep more alive than they should."""

import gc
import random
import sys
import threading

import numpy as np
import pyarrow as pa
import pyarrow.compute as pc
import pytest

from harness import import_platelet
from test_engine import run


@pytest.fixture(scope="module")
def pl():
    return import_platelet()


def table(rows, seed=0):
    """Columns of every layout: whole bytes, bits, text within its view and beside it, each with and without nulls."""
    r = np.random.default_rng(seed)
    n = r.integers(0, 1000, rows)
    gone = r.random(rows) < 0.1
    text = pa.array([f"a text of some length {x}" for x in range(1000)])
    return pa.table({
        "id": np.arange(rows), "x": pa.array(r.random(rows), mask=gone), "small": pa.array(n.astype("int16")),
        "yes": pa.array(n % 3 == 0), "maybe": pa.array(n % 2 == 0, mask=gone), "day": pa.array(n.astype("int32")).cast(pa.date32()),
        "word": pc.cast(pa.array(n), pa.string()), "text": text.take(pa.array(n, mask=gone))})


def places(frame, name):
    """Where the values of a column lie, chunk by chunk."""
    chunks = [c for c in pa.table(frame)[name].chunks if len(c)]
    return [c.buffers()[1].address + c.offset * (16 if pa.types.is_string_view(c.type) else c.type.bit_width // 8) for c in chunks]


def same(frame, expected):
    got = pa.table(frame)
    got.validate(full=True)
    for c in got.itercolumns():  # a wrong count of nulls would mislead whoever trusts it
        assert c.null_count == sum(pc.sum(pc.is_null(k)).as_py() or 0 for k in c.chunks)
    assert got.cast(expected.schema).equals(expected)


def test_columns_that_stay_are_not_copied(pl):
    t = table(300_000)
    f = pl.from_arrow(t)
    assert places(f, "id")[0] == t["id"].chunk(0).buffers()[1].address
    g = f.with_columns(y=pl.col("id") * 2).rename({"x": "z"}).collect()
    for old, new in (("id", "id"), ("x", "z"), ("small", "small"), ("text", "text")):
        assert places(g, new) == places(f, old)
    same(g, t.rename_columns({"x": "z"}).append_column("y", pc.multiply(t["id"], 2)))
    # The left side of a join whose rows all stay, and a frame put after another.
    other = pl.DataFrame({"small": list(range(1000)), "name": [str(i) for i in range(1000)]}).select(pl.col("small").cast(pl.Int16), "name").collect()
    assert places(f.join(other, on="small", how="left").collect(), "text") == places(f, "text")
    g = g.rename({"z": "x"}).select(*t.column_names).collect()
    assert places(pl.concat([f, g]).collect(), "x") == places(f, "x") * 2


def test_few_rows_do_not_keep_many(pl):
    f = pl.from_arrow(table(300_000)).collect()
    first = places(f, "id")[0]
    assert places(f.slice(10, 200_000).collect(), "id")[0] == first + 80
    assert places(f.head(100).collect(), "id")[0] != first
    # Halves of halves don't count as half of what is in memory.
    half = f.head(150_000).collect()
    assert places(half, "id")[0] == first
    assert places(half.head(75_000).collect(), "id")[0] != first


def test_small_blocks_are_joined(pl):
    f = pl.concat([pl.DataFrame({"a": [i]}) for i in range(500)]).collect()
    assert len(places(f, "a")) == 1
    assert f.to_dict() == {"a": list(range(500))}


def test_text_is_not_repeated_in_many_blocks(pl):
    """Whoever writes a block writes all the text that comes with it."""
    f = pl.from_arrow(table(1_000_000)).collect()
    many = pl.concat([f.slice(i * 70_001, 70_001) for i in range(14)]).with_columns(y=pl.col("id") + 1).collect()
    chunks = pa.table(many)["text"].chunks
    assert sum(c.nbytes for c in chunks) < 3 * pa.table(f)["text"].nbytes


def test_results_outlive_their_sources(pl):
    t = table(400_000)
    f = pl.from_arrow(t)
    g = f.with_columns(y=pl.col("x") * 2).collect()
    h = g.select("y", "text", "maybe").slice(7, 390_000).collect()
    batches = pa.RecordBatchReader.from_stream(g.select("id", "yes").collect())
    want = pa.table({"y": pc.multiply(t["x"], 2), "text": t["text"], "maybe": t["maybe"]}).slice(7, 390_000)
    ids = t.select(["id", "yes"])
    want, ids = (pa.table([pa.concat_arrays(c.chunks) for c in x.itercolumns()], x.schema.names) for x in (want, ids))
    del f, g, t
    gc.collect()
    for i in range(20):  # what was freed gets written over
        pl.DataFrame({"n": np.full(500_000, i)}).with_columns(m=pl.col("n") * 3).collect()
    same(h, want)
    del h
    assert batches.read_all().equals(ids)


def test_arrow_gets_back_the_text_that_was_copied(pl):
    before = pa.total_allocated_bytes()
    t = table(200_000)
    text, rest = t["text"].nbytes + t["word"].nbytes, t.drop_columns(["text", "word"]).nbytes
    f = pl.from_arrow(t)
    del t
    assert pa.total_allocated_bytes() - before < rest * 1.2 + text / 10
    same(f, table(200_000))
    del f
    gc.collect()
    assert pa.total_allocated_bytes() - before < rest / 10


def test_what_a_query_frees_does_not_add_up(pl):
    """Memory that is kept for later must not raise the peak: with 5M groups it once did, from 390 MiB to 525."""
    code = """
import ctypes, os, numpy as np, platelet as pl
def used(at):
    b = (ctypes.c_uint64 * 64)()
    ctypes.CDLL(None).proc_pid_rusage(os.getpid(), 4, b)
    return b[at] >> 20
r = np.random.default_rng(5)
f = pl.DataFrame({"id": r.integers(0, 1 << 40, 4_000_000), "v": r.random(4_000_000)}).collect()
start = used(9)
out = f.group_by("id").agg(pl.col("v").sum(), pl.len()).collect()
assert out.height > 3_999_000
print(used(30) - start)  # the most since the process began
"""
    if sys.platform == "darwin":
        assert int(run(code)) < 280


def test_replacing_a_column_over_and_over_keeps_one(pl):
    """And an idle process gives back what it doesn't use."""
    code = """
import ctypes, struct, time, numpy as np, platelet as pl
def used():
    lib, buf, n = ctypes.CDLL(None), (ctypes.c_uint32 * 93)(), ctypes.c_uint32(93)
    lib.task_info(ctypes.c_uint32.in_dll(lib, "mach_task_self_").value, 22, buf, ctypes.byref(n))
    return struct.unpack_from("=QiiQQQQQQQQQQQQQQQQQ", bytes(buf))[19] >> 20
f = pl.DataFrame({"a": np.arange(1_000_000), "b": np.arange(1_000_000), "c": np.arange(1_000_000)})
start = used()
for i in range(200):
    f = f.with_columns((pl.col("ab"[i % 2]) + 1).alias("ab"[i % 2])).collect()
assert f.select(pl.col("a").max(), pl.col("b").max()).rows() == [(1_000_099, 1_000_099)]
time.sleep(2.5)
print(used() - start)
"""
    if sys.platform == "darwin":
        assert int(run(code)) < 60


def test_the_schema_without_the_data(pl, tmp_path):
    t = pa.table({"a": pa.array([1], pa.int16()), "é": ["x"], "t": pa.array([0], pa.timestamp("us", "Asia/Tokyo")), "d": pa.array([0], pa.duration("us"))})
    f = pl.from_arrow(t)
    want = pa.schema([("a", pa.int16()), ("é", pa.string_view()), ("t", pa.timestamp("us", "Asia/Tokyo")), ("d", pa.duration("us"))])
    assert pa.schema(f) == want == pa.table(f).schema
    # A frame that can't run has a schema all the same.
    f.select("a").write_parquet(tmp_path / "gone.parquet")
    g = pl.scan_parquet(tmp_path / "gone.parquet").with_columns(b=pl.col("a") / 2)
    (tmp_path / "gone.parquet").unlink()
    assert pa.schema(g) == pa.schema([("a", pa.int16()), ("b", pa.float64())])
    with pytest.raises(pl.UnsupportedError, match="look at .schema"):
        pl.from_arrow(pa.table({"l": [[1]]})).__arrow_c_schema__()


def test_a_requested_schema(pl):
    f = pl.from_arrow(pa.table({"a": [1, 2], "s": ["x", None]}))
    asked = pa.schema([("a", pa.int32()), ("s", pa.large_string())])
    assert pa.table(f, schema=asked).to_pydict() == {"a": [1, 2], "s": ["x", None]}
    assert f.__arrow_c_stream__(asked.__arrow_c_schema__()) is not None
    for wrong in (pa.schema([("a", pa.int64())]), pa.int64()):
        with pytest.raises(ValueError, match="requested schema has"):
            f.__arrow_c_stream__(wrong.__arrow_c_schema__())
    with pytest.raises(ValueError):
        f.__arrow_c_stream__(pa.table({"a": [1]}).__arrow_c_stream__())


def test_an_array_of_structs_is_a_table(pl):
    class Batch:
        """What has only the method for one array."""

        def __init__(self, array):
            self.array = array

        def __arrow_c_array__(self, requested_schema=None):
            return self.array.__arrow_c_array__(requested_schema)

    whole = pa.StructArray.from_arrays([pa.array([1, 2, 3]), pa.array(["a", None, "long enough for a heap"])], ["n", "s"])
    want = [{"n": 1, "s": "a"}, {"n": 2, "s": None}, {"n": 3, "s": "long enough for a heap"}]
    for make in (pl.from_arrow, pl.DataFrame):
        assert make(Batch(whole)).rows(named=True) == want
        assert make(Batch(whole.slice(1))).rows(named=True) == want[1:]
        assert make(Batch(pa.record_batch({"n": [1]}))).to_dict() == {"n": [1]}
    with pytest.raises(pl.UnsupportedError, match="null as a whole"):
        pl.from_arrow(Batch(pa.array([{"n": 1}, None])))
    with pytest.raises(pl.UnsupportedError, match="a single column"):
        pl.from_arrow(Batch(pa.array([1])))

    class Twice:
        def __init__(self):
            self.capsules = whole.__arrow_c_array__()

        def __arrow_c_array__(self):
            return self.capsules

    twice = Twice()
    f = pl.from_arrow(twice)
    with pytest.raises(ValueError, match="used already"):
        pl.from_arrow(twice)
    del twice
    gc.collect()
    assert f.rows(named=True) == want


def test_threads_that_drop_what_they_share(pl):
    t = table(300_000)
    f = pl.from_arrow(t)
    bad = []

    def work(seed):
        r, g = random.Random(seed), f
        for i in range(25):
            g = g.with_columns((pl.col("id") + 1).alias("id")).slice(0, 299_990 - i).collect()
            if r.random() < 0.3:
                g = f
        try:
            same(g.select("text"), t.select(["text"]).slice(0, g.height))
        except Exception as e:
            bad.append(e)

    threads = [threading.Thread(target=work, args=(i,)) for i in range(8)]
    [x.start() for x in threads]
    [x.join() for x in threads]
    assert not bad


@pytest.mark.parametrize("seed", range(12))
def test_random_edges(pl, seed):
    """Slices, frames put after one another and new columns, on tables whose chunks begin anywhere."""
    r = random.Random(seed)
    t = table(r.choice([1000, 140_000, 500_000]), seed)

    def chunks(t):
        cuts = sorted({0, t.num_rows, *(r.randrange(t.num_rows + 1) for _ in range(r.randrange(4)))})
        return pa.concat_tables([t.slice(a, b - a) for a, b in zip(cuts, cuts[1:])] or [t])

    t = chunks(t)
    f = pl.from_arrow(t)
    for step in range(8):
        what = r.randrange(5)
        if what == 0:
            a, n = r.randrange(t.num_rows // 3 + 1), r.randrange(t.num_rows // 2, t.num_rows + 1)
            f, t = f.slice(a, n), t.slice(a, n)
        elif what == 1 and t.num_rows < 1_500_000:
            more = table(r.choice([1, 5000, 200_000]), seed + step)
            if t.num_columns == 8:
                f, t = pl.concat([f, pl.from_arrow(chunks(more))]), pa.concat_tables([t, more])
        elif what == 2:
            f, t = f.with_columns((pl.col("id") + step).alias(f"n{step}")), t.append_column(f"n{step}", pc.add(t["id"], step))
        elif what == 3:
            f, t = f.with_columns((pl.col("id") * 2).alias("id")), t.set_column(0, "id", pc.multiply(t["id"], 2))
        else:
            f = f.filter(pl.col("small") != step)
            t = t.filter(pc.not_equal(t["small"], step))
        if r.random() < 0.7:
            f = f.collect()
            gc.collect()
    same(f, t)
    same(pl.from_arrow(f), t)


def test_children_that_moved_out_of_their_parent(pl):
    """The Arrow C data interface: a consumer may move children out, and then releases the parent at once."""
    t = table(1000)
    f = pl.from_arrow(pl.from_arrow(t.select(["id", "text", "x"])).select("id", "x", "text"))  # our own arrays, twice over
    same(f, t.select(["id", "x", "text"]))
    polars = pytest.importorskip("polars")
    g = pl.from_arrow(polars.DataFrame({"a": [1, 2, None], "s": ["x", None, "a text longer than a view"]}).lazy().collect())
    assert g.to_dict() == {"a": [1, 2, None], "s": ["x", None, "a text longer than a view"]}
