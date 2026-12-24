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
import pyarrow as pa
import pyarrow.compute as pc
import pyarrow.parquet as pq
import pytest

from harness import import_platelet

SRC = str(Path(__file__).parent.parent / "src")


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
    out = pl.from_arrow(t).filter(pl.col("v") > .1).group_by(key).agg(pl.col("v").sum(), pl.len().alias("n"))
    for column in pa.table(out).columns:
        for chunk in column.chunks:
            for b in chunk.buffers():
                h.update(b or b"-")
print(h.hexdigest())
"""


def test_results_do_not_depend_on_the_hash_seed():
    """Not even their bytes. An empty seed is a random one."""
    assert len({run(GROUPS, PLATELET_HASH_SEED=seed) for seed in ("0", "1", "18446744073709551615", "")}) == 1


@pytest.mark.parametrize("chain", ["or", "alias"])
def test_the_deepest_expression_fits_half_of_a_small_stack(pl, chain):
    """Threads on macOS get 512 KiB. Half of it has to do."""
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

    before = threading.stack_size(256 * 1024)
    try:
        t = threading.Thread(target=work)
        t.start()
        t.join()
    finally:
        threading.stack_size(before)
    assert seen[:4] == [2] * 4 and "nested" in seen[-1]


def test_ctrl_c_stops_a_query():
    out = run("""
import os, signal, threading, time, numpy as np, platelet as pl, pyarrow as pa
f = pl.from_arrow(pa.table({"k": np.arange(12_000_000) * 7919}))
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
print(len(f.filter(pl.col("k") < 7919 * 5).collect()))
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
    n = 40_000
    f = pl.from_arrow(pa.table({f"column {i}": [i] for i in range(n)}))
    start = time.perf_counter()
    assert len(f.filter(*(pl.col(f"column {i}") >= 0 for i in range(0, n, 4))).collect().schema) == n
    out = f.group_by("column 7").agg(*(pl.col(f"column {i}").sum() for i in range(8, n)))
    assert pa.table(out)[f"column {n - 1}"].to_pylist() == [n - 1]
    assert time.perf_counter() - start < 5  # about 0.2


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
