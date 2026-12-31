"""The memory limit, and what a process gives back."""

import functools
import gc
import sys
import threading

import numpy as np
import pyarrow as pa
import pytest

from harness import import_platelet
from test_engine import run

MB = 1_000_000


@pytest.fixture(scope="module")
def pl():
    return import_platelet()


@pytest.fixture
def limit(pl):
    try:
        pl.set_memory_limit(1 << 60)
    except pl.UnsupportedError:
        pytest.skip("a build for a sanitizer has no limit")
    yield functools.partial(pl.set_memory_limit, spill=False)
    pl.set_memory_limit(None)


def in_use():
    from platelet import _engine

    gc.collect()  # a traceback may hold the frame of another test
    return _engine.in_use()


def big(pl):
    """A frame of 32 MB, and a query that needs more than 100 MB."""
    r = np.random.default_rng(3)
    f = pl.DataFrame({"id": r.integers(0, 1 << 40, 2_000_000), "v": r.integers(0, 100, 2_000_000)}).collect()
    return f, f.group_by("id", maintain_order=True).agg(pl.col("v").sum())


def test_a_query_over_the_limit_stops_and_leaves_nothing(pl, limit):
    f, query = big(pl)
    want = query.collect().rows()
    before = in_use()
    for bytes in (1, 40 * MB, 60 * MB, 80 * MB):
        limit(bytes)
        with pytest.raises(pl.MemoryLimitError, match=f"MB were in use when the query stopped, and the limit is {bytes // MB} MB") as e:
            query.collect()
        assert isinstance(e.value, MemoryError) and isinstance(e.value, pl.PlateletError)
        assert abs(in_use() - before) < 3 * MB
    limit(1000 * MB)
    assert query.collect().rows() == want
    # Every frame that is alive counts, whatever the query needs itself.
    held = f.with_columns(w=pl.col("v") + 1).collect()
    small = held.select(pl.col("w").sum())
    limit(10 * MB)
    with pytest.raises(pl.MemoryLimitError):
        small.collect()
    limit(None)
    assert small.collect().height == 1


def test_analyze_says_how_much_memory_was_in_use(pl, limit):
    f = pl.from_arrow(pa.table({"a": np.random.default_rng(1).random(4_000_000)}))
    before, during = ({x.split()[3]: float(x.split()[2]) for x in q.explain(analyze=True).splitlines() if len(x.split()) > 3 and x[0:1] != "m"} for q in (f.head(1), f.sort("a")))
    assert before["collect"] + 30 < during["sort"] < before["collect"] + 400


def test_a_file_stays_as_it_was(pl, limit, tmp_path):
    _, query = big(pl)
    path = tmp_path / "out.parquet"
    pl.DataFrame({"a": [1]}).write_parquet(path)
    limit(60 * MB)
    with pytest.raises(pl.MemoryLimitError):
        query.write_parquet(path)
    assert [p.name for p in tmp_path.iterdir()] == ["out.parquet"]
    assert pl.read_parquet(path).rows() == [(1,)]


def test_queries_at_the_same_time_share_the_limit(pl, limit):
    """One that is stopped makes room for the others, so not all of them stop, wherever they were called."""
    _, query = big(pl)
    want = query.collect().rows()
    before = in_use()
    need = next(n for n in range(40, 1000, 20) if not _stops(pl, limit, n * MB, query))
    limit((need + 20) * MB)
    got = []

    def work():
        for _ in range(4):
            try:
                got.append(query.collect().rows() == want)
            except pl.MemoryLimitError:
                got.append(None)

    threads = [threading.Thread(target=work) for _ in range(4)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    assert len(got) == 16 and False not in got and True in got
    assert abs(in_use() - before) < 3 * MB


def _stops(pl, limit, bytes, query):
    limit(bytes)
    try:
        query.collect()
    except pl.MemoryLimitError:
        return True
    return False


def test_what_is_not_a_limit(pl, limit):
    for wrong in (0, -1):
        with pytest.raises(ValueError, match="more than 0 bytes"):
            pl.set_memory_limit(wrong)
    for wrong in ("2GB", 1.5):
        with pytest.raises(TypeError):
            pl.set_memory_limit(wrong)
    with pytest.raises(OverflowError):
        pl.set_memory_limit(1 << 70)


def test_the_limit_from_the_environment(limit):
    code = """
import numpy as np, platelet as pl
f = pl.DataFrame({"a": np.arange(1_000_000)})
try:
    print(f.with_columns(b=pl.col("a") + 1).collect().height)
except MemoryError as e:
    print(type(e).__name__)
"""
    assert run(code, PLATELET_MEMORY_LIMIT="1000000", PLATELET_SPILL="off").strip() == "MemoryLimitError"
    assert run(code, PLATELET_MEMORY_LIMIT="1000000000").strip() == run(code, PLATELET_MEMORY_LIMIT="").strip() == "1000000"
    for wrong in ("2GB", "0", "-5"):
        with pytest.raises(AssertionError, match="PLATELET_MEMORY_LIMIT must be a number of bytes, not"):
            run(code, PLATELET_MEMORY_LIMIT=wrong)


# What the process has in use now, in MB, as the system counts it.
USED = """
import ctypes, struct, subprocess, sys, time, numpy as np, platelet as pl
def used():
    if sys.platform == "linux":
        return int(open("/proc/self/status").read().split("RssAnon:")[1].split()[0]) // 1000
    if sys.platform == "win32":  # the private bytes: the ninth size after two DWORDs in PROCESS_MEMORY_COUNTERS_EX
        k, counters = ctypes.WinDLL("kernel32"), (ctypes.c_size_t * 10)()
        k.GetCurrentProcess.restype = ctypes.c_void_p
        assert k.K32GetProcessMemoryInfo(ctypes.c_void_p(k.GetCurrentProcess()), counters, ctypes.sizeof(counters))
        return counters[9] // 1_000_000
    lib, buf, n = ctypes.CDLL(None), (ctypes.c_uint32 * 93)(), ctypes.c_uint32(93)
    lib.task_info(ctypes.c_uint32.in_dll(lib, "mach_task_self_").value, 22, buf, ctypes.byref(n))
    return struct.unpack_from("=QiiQQQQQQQQQQQQQQQQQ", bytes(buf))[19] // 1_000_000
part = pl.DataFrame({"a": np.arange(100_000)})
def query(rows):  # NumPy's memory isn't ours to give back, so there is little of it
    f = pl.concat([part] * (rows // 100_000)).with_columns(b=pl.col("a") + 1, c=pl.col("a") * 2).collect()
    assert f.height == rows
query(100_000)
start = used()
"""


@pytest.mark.skipif(sys.platform == "win32", reason="Windows has no fork")
def test_memory_goes_back_after_a_fork(limit):
    """The pages were the child's too, and then macOS takes them back in name only."""
    out = run(USED + """
query(10_000_000)
most = used() - start
subprocess.run([sys.executable, "-c", ""], preexec_fn=lambda: None)
time.sleep(2.5)
print(most, used() - start)
""")
    most, after = map(int, out.split())
    assert most > 150 and after < 40


def test_memory_goes_back_while_other_queries_run(limit):
    out = run(USED + """
query(10_000_000)
most = used() - start
end = time.time() + 12.5
while time.time() < end:
    query(200_000)
    time.sleep(0.1)
print(most, used() - start)
""")
    most, after = map(int, out.split())
    assert most > 150 and after < 60


def test_memory_that_is_kept_is_within_the_limit(limit):
    out = run(USED + """
query(10_000_000)
most = used() - start
pl.set_memory_limit(50_000_000)
now = used() - start
query(200_000)
print(most, now)
""")
    most, after = map(int, out.split())
    assert most > 150 and after < 70
