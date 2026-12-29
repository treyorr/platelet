"""Packed multi-key Front: sort().head() must match a full sort, including sample misses, nulls and spill."""

import os
import random
import subprocess
import sys

import polars
import pyarrow as pa
import pyarrow.parquet as pq
import pytest

from compare import compare, to_table
from harness import import_platelet


@pytest.fixture(scope="module")
def pl():
    return import_platelet()


class Ordered:
    """Polars keeps row order among ties only when asked; Platelet always does."""

    def __init__(self, frame):
        self._f = frame

    def sort(self, *a, **k):
        return Ordered(self._f.sort(*a, maintain_order=True, **k))

    def head(self, n):
        return Ordered(self._f.head(n))

    def collect(self, **k):
        return self._f.collect(**k)


def both(pl, query, table):
    want = query(polars, Ordered(polars.from_arrow(table).lazy())).collect(engine="streaming")
    got = query(pl, pl.from_arrow(table)).collect()
    compare(to_table(want), to_table(got))


def frame_of(n=20_000):
    few = [i % 4 for i in range(n)]
    i = list(range(n))
    # The globally best later key sits off the sample stride of 16.
    i[17] = -1
    x = [None if j % 11 == 0 else float(j) for j in range(n)]
    s = [f"k{j % 7}" for j in range(n)]
    f = [float("nan") if j % 13 == 0 else j / n for j in range(n)]
    return pa.table({"few": few, "i": i, "id": list(range(n)), "x": x, "s": s, "f": f})


def test_packed_top_n_matches_a_full_sort(pl):
    table = frame_of()
    for down, last in ((False, False), (True, False), (False, True), (True, True)):
        both(pl, lambda lib, t, down=down, last=last: t.sort("few", "i", descending=down, nulls_last=last).head(10), table)
        both(pl, lambda lib, t, down=down, last=last: t.sort("few", "x", descending=[down, False], nulls_last=last).head(10), table)


def test_packed_top_n_text_float_and_nan(pl):
    table = frame_of()
    both(pl, lambda lib, t: t.sort("few", "s").head(10), table)
    both(pl, lambda lib, t: t.sort("f", "i").head(10), table)
    both(pl, lambda lib, t: t.sort("few", "i", "id").head(10), table)
    # Two wide keys fill the packed word, so the second is only a prefix.
    wide = pa.table({"a": list(range(20_000, 0, -1)), "b": [i * 1_000_003 for i in range(20_000)], "row": list(range(20_000))})
    both(pl, lambda lib, t: t.sort("a", "b").head(10), wide)
    both(pl, lambda lib, t: t.sort("f", "x").head(10), table)
    # A narrow first key leaves room, so the wide second key is packed as a prefix.
    mixed = pa.table({"few": [i % 4 for i in range(20_000)], "wide": [(i * 1_000_003) - 10_000_000_000 for i in range(20_000)], "row": list(range(20_000))})
    both(pl, lambda lib, t: t.sort("few", "wide").head(10), mixed)
    # 200k rows, float key with NaN, second key unique: the packed word fills.
    n = 200_000
    x = [float("nan") if i % 17 == 0 else (i % 1000) / 1000 for i in range(n)]
    scan = pa.table({"x": x, "row": list(range(n)), "few": [i % 5 for i in range(n)]})
    both(pl, lambda lib, t: t.sort("x", "row").head(1000), scan)


def test_packed_top_n_is_the_same_on_disk(pl, tmp_path):
    table = frame_of()
    path = tmp_path / "t.parquet"
    pq.write_table(table, path)
    query = lambda lib, t: t.sort("few", "id").head(10)
    try:
        pl.set_memory_limit(32 << 20)
    except pl.UnsupportedError:
        pytest.skip("a build for a sanitizer has no limit")
    try:
        compare(to_table(query(pl, pl.scan_parquet(path)).collect()), to_table(pl.DataFrame(table).sort("few", "id").head(10).collect()))
    finally:
        pl.set_memory_limit(None)
    both(pl, query, table)


def test_packed_top_n_does_not_depend_on_threads(pl, tmp_path):
    path = tmp_path / "t.parquet"
    pq.write_table(frame_of(), path)
    script = (
        "import sys; sys.path.insert(0, sys.argv[1]); from harness import import_platelet; pl = import_platelet(); "
        "print(pl.scan_parquet(sys.argv[2]).sort('few', 'i').head(10).rows())"
    )
    tests = os.path.dirname(__file__)
    seen = set()
    for threads in ("1", "3", "10"):
        done = subprocess.run([sys.executable, "-c", script, tests, str(path)], capture_output=True, text=True,
                              env={**os.environ, "BLOOD_THREADS": threads})
        assert done.returncode == 0, done.stderr
        seen.add(done.stdout)
    assert len(seen) == 1
    both(pl, lambda lib, t: t.sort("few", "i").head(10), pq.read_table(path))


def test_values_that_the_sample_missed_keep_their_order(pl):
    """The sample is every 16th row. All values below its range share a code, so the next key must not order them, or it drops the least ones."""
    n = 20_000
    seen = [i % 16 == 0 for i in range(n)]
    below = [1000 if s else -i for i, s in enumerate(seen)]
    above = [0 if s else i for i, s in enumerate(seen)]
    table = pa.table({"below": below, "above": above, "up": list(range(n)), "down": [-i for i in range(n)], "one": [7] * n,
                      "holes": [None if s else -i for i, s in enumerate(seen)]})
    for last in (False, True):
        both(pl, lambda lib, t: t.sort("below", "up", nulls_last=last).head(10), table)
        both(pl, lambda lib, t: t.sort("above", "down", descending=[True, False], nulls_last=last).head(10), table)
        # and the same for a key in the middle
        both(pl, lambda lib, t: t.sort("one", "below", "up", nulls_last=last).head(10), table)
        both(pl, lambda lib, t: t.sort("one", "above", "down", descending=[False, True, False], nulls_last=last).head(10), table)
        both(pl, lambda lib, t: t.sort("holes", "up", nulls_last=last).head(10), table)


def test_a_key_that_does_not_fit_leaves_the_keys_before_it_alone(pl):
    """`a` takes 3 bits and `b` 62, one too many. The rows with the least `a` have a high `b`: its low bits must not spill into `a`."""
    n = 20_000
    a, b = [1] * n, list(range(n))
    b[0] = 2**62 - 8
    a[16], b[16] = 0, 2**61 + 2**60 + 100  # the sample must see both values of `a`, or 0 has no code of its own
    for k in range(5):
        a[1000 * k + 17], b[1000 * k + 17] = 0, 2**61 + 2**60 + k
    both(pl, lambda lib, t: t.sort("a", "b").head(10), pa.table({"a": a, "b": b}))


def test_many_ties_over_several_units(pl):
    """So many rows are kept that what the workers hand over rests. With PLATELET_STRICT_REST=1, a write to it after that ends the process."""
    n = 400_000
    table = pa.table({"a": [0] * n, "s": ["k"] * n, "i": [n - i for i in range(n)], "one": [1] * n})
    for by in (["a", "one"], ["s", "one"], ["a", "i"], ["s", "i"], ["a"], ["s"]):
        for down in (False, True):
            both(pl, lambda lib, t: t.sort(by, descending=down).head(10), table)


def test_packed_top_n_of_random_keys(pl):
    """Keys whose values at the places of the sample come from another range than the rest, with nulls, in all directions."""
    for seed in range(60):
        r = random.Random(seed)
        n = r.choice([4096, 20_000])
        columns = {"row": list(range(n))}
        for name in ("a", "b", "c"):
            wide, apart, holes = r.choice([2, 60, 10**6, 2**62]), r.random() < 0.6, r.choice([0, 0, 0.01, 0.5])
            fixed = r.choice([-wide, 0, wide])
            values = [fixed if apart and i % 16 == 0 else r.randint(-wide, wide) for i in range(n)]
            columns[name] = [None if holes and r.random() < holes else float(v) if name == "b" else v for v in values]
        by, down, last = r.sample(["a", "b", "c"], r.choice([2, 3])), [r.random() < 0.5 for _ in range(3)], r.random() < 0.5
        most = r.choice([1, 10, 60])
        both(pl, lambda lib, t: t.sort(by, descending=down[:len(by)], nulls_last=last).head(most), pa.table(columns))
