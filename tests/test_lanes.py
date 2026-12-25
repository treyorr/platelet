"""Values that operators read where they lie: every way in which a column can come to a key, a sum or a result must give the same rows."""

import numpy as np
import pyarrow as pa
import pyarrow.parquet as pq
import pytest

from harness import import_platelet

UNIT, BLOCK, BATCH = 262_144, 131_072, 16_384


@pytest.fixture(scope="module")
def pl():
    return import_platelet()


@pytest.mark.parametrize("text", [False, True], ids=["numbers", "text"])
@pytest.mark.parametrize("sizes", [(BLOCK, 300_000), (BLOCK, BLOCK, BLOCK + 1), (BLOCK, BLOCK, 5), (BLOCK, 5, BLOCK), (300_000,)], ids=str)
def test_picked_rows_of_blocks_of_any_size(pl, sizes, text):
    """Arrow's chunks are as long as they like. Only if all but a short last one have BLOCK rows does a row's number tell its block.
    Text behind offsets is copied, in blocks of our own."""
    n = sum(sizes)
    ids = np.arange(n)
    columns = {"x": ids * 2, "small": (ids % 100).astype("int8"), "gone": pa.array(ids, mask=ids % 7 == 0)}
    if text:
        columns["s"] = pa.array([f"{i}" if i % 3 else f"a longer text {i}" for i in range(n)])
    t = pa.table({"k": ids, **columns})
    ends = np.cumsum([0, *sizes])
    right = pl.from_arrow(pa.concat_tables([t.slice(a, b - a) for a, b in zip(ends, ends[1:])]))
    order = np.random.default_rng(1).permutation(n)
    for extra in ([], [n + 5]):  # with one that finds nothing, too
        left = pl.from_arrow(pa.table({"k": np.concatenate([order, extra]).astype("int64")}))
        got = pa.table(left.join(right, on="k", how="left").collect())
        want = t.take(pa.array([*order.tolist(), *(None for _ in extra)], pa.int64()))
        for name in columns:
            assert got[name].cast(t.schema.field(name).type).to_pylist() == want[name].to_pylist()


def test_plain_and_dictionary_pages_in_one_unit(pl, tmp_path):
    """Numbers that lie close together find their group in an array, and codes find it by hash. Neither may miss what the other opened."""
    n, r = 4 * UNIT, np.random.default_rng(0)
    i, odd = np.arange(n), r.integers(0, 50, n) * 2 + 1
    k = np.select([i < UNIT, i < 2 * UNIT, i < 3 * UNIT], [r.integers(0, 5000, n) * 2, odd, r.integers(0, 10_000, n)], odd)
    keep = i % 4 == 0  # four row groups in one unit, each with an encoding of its own
    path = str(tmp_path / "mixed.parquet")
    pq.write_table(pa.table({"k": k, "i": i, "h": i // 4 % 2}).filter(keep), path, row_group_size=UNIT // 4, use_dictionary=["k"], dictionary_pagesize_limit=1024, write_batch_size=256)
    meta = pq.ParquetFile(path).metadata
    # pyarrow gives a dictionary up when it gets too long, and goes on with plain pages.
    assert [meta.row_group(g).column(0).total_uncompressed_size > 65536 * 7 for g in range(meta.num_row_groups)] == [True, False, True, False]
    for keys, columns in ((["k"], [k]), (["k", "h"], [k, i // 4 % 2])):
        last, first, count = {}, {}, {}
        for row, key in zip(i[keep].tolist(), zip(*(c[keep].tolist() for c in columns))):
            first.setdefault(key, row)
            last[key] = row
            count[key] = count.get(key, 0) + 1
        got = pl.read_parquet(path).group_by(*keys).agg(pl.col("i").first().alias("first"), pl.col("i").last().alias("last"), pl.len()).collect().to_dict()
        assert list(zip(*(got[c] for c in keys))) == list(first)
        assert (got["first"], got["last"], got["len"]) == (list(first.values()), list(last.values()), list(count.values()))


@pytest.mark.parametrize("ty", ["uint8", "uint16", "uint32", "int8", "int16", "int32"])
def test_picked_keys_of_a_narrower_type(pl, ty):
    """What was picked from a table is in flight already. A key or a column that is widened for another frame is taken from there."""
    n = 40_000  # several batches, so that one batch could see what another left
    k = (np.random.default_rng(2).permutation(n) % 100).astype(ty)
    left = pl.from_arrow(pa.table({"k": k, "v": np.arange(n)})).sort("v", descending=True)
    right = pl.DataFrame({"k": list(range(0, 100, 3)), "w": list(range(0, 1000, 30))})
    rows = [(int(k[v]), v) for v in reversed(range(n))]
    got = left.join(right, on="k").collect().to_dict()
    assert list(zip(got["k"], got["v"], got["w"])) == [(key, v, key * 10) for key, v in rows if key % 3 == 0]
    assert pl.concat([left.select("k"), right.select("k")]).collect().to_dict()["k"] == [key for key, _ in rows] + list(range(0, 100, 3))


LOW, HIGH = -(2**63), 2**63 - 1
KEYS = {
    "at the least": (pa.int64(), [LOW, LOW + 1, LOW + 40]),
    "at the greatest": (pa.int64(), [HIGH, HIGH - 1, HIGH - 40]),
    "around zero": (pa.int64(), [-3, -1, 0, 2]),
    "from end to end": (pa.int64(), [LOW, -1, 0, HIGH]),
    "unsigned at zero": (pa.uint64(), [0, 1, 50]),
    "unsigned at the greatest": (pa.uint64(), [2**64 - 1, 2**64 - 2, 2**64 - 60]),
    "unsigned from end to end": (pa.uint64(), [0, 2**63, 2**64 - 1]),
    "just narrow enough": (pa.int64(), [-32_768, 32_767]),
    "just too wide": (pa.int64(), [-32_768, 32_768]),
    "small type": (pa.int8(), [-128, 0, 127]),
}


@pytest.mark.parametrize("nulls", [False, True], ids=["", "nulls"])
@pytest.mark.parametrize("late", [False, True], ids=["", "late"])
@pytest.mark.parametrize("name", KEYS)
def test_numbers_that_index_their_group(pl, name, late, nulls):
    """Keys at the ends of their type, and ones that leave the range which the first batch had."""
    ty, few = KEYS[name]
    r, n = np.random.default_rng(3), 3 * BATCH + 11
    keys = [few[x] for x in r.integers(0, len(few), n)]
    if late:
        far = {"i": [LOW, 77_777, HIGH], "u": [0, 77_777, 2**64 - 1]}[str(ty)[0]] if ty != pa.int8() else [5, -5]
        for at in (BATCH + 100, 2 * BATCH, n - 1):
            keys[at] = far[at % len(far)]
    if nulls:
        keys = [None if x < 0.1 else k for x, k in zip(r.random(n), keys)]
        keys[:BATCH] = [None] * BATCH if late else keys[:BATCH]  # a first batch that says nothing about the range
    f = pl.from_arrow(pa.table({"k": pa.array(keys, ty), "h": np.arange(n) % 2, "i": np.arange(n)}))
    for by in (["k"], ["k", "h"]):
        rows = list(zip(keys, (np.arange(n) % 2).tolist())) if len(by) == 2 else [(k,) for k in keys]
        want = {}
        for i, key in enumerate(rows):
            want.setdefault(key, []).append(i)
        got = f.group_by(*by).agg(pl.col("i").sum(), pl.len()).collect().to_dict()
        assert list(zip(*(got[c] for c in by))) == list(want)
        assert (got["i"], got["len"]) == ([sum(v) for v in want.values()], [len(v) for v in want.values()])
        assert f.unique(by, keep="last").collect().to_dict()["i"] == sorted(v[-1] for v in want.values())
        assert f.select(pl.col("i").min().over(*by)).collect().to_dict()["i"] == [want[key][0] for key in rows]


def test_text_at_the_end_of_its_buffer(pl):
    """Views of text behind offsets are read 12 bytes at a time, and nothing may be read past the end."""
    for ty in (pa.string(), pa.large_string()):
        for length in range(0, 30):
            for before in (0, 3, 20):
                values = ["x" * before, None, "é" * (length // 2) + "z" * (length % 2), "", None]
                for skip in range(3):
                    a = pa.array(values, ty)[skip:]
                    assert pl.from_arrow(pa.table({"s": a})).collect().to_dict()["s"] == values[skip:]


def test_long_keys_from_many_units(pl):
    """Keys that are longer than a view stay in the unit that brought them until the result is written."""
    n = 3 * UNIT
    i = np.arange(n)
    a, b = i * 7919 % 200_003, i % 5
    s = pa.array([None if x % 1000 == 0 else f"key number {x}" for x in a.tolist()])
    f = pl.from_arrow(pa.table({"s": s, "b": b, "i": i}))
    for by in (["s"], ["s", "b"], ["b", "s"]):
        want = {}
        columns = {"s": s.to_pylist(), "b": b.tolist()}
        for row, key in enumerate(zip(*(columns[c] for c in by))):
            total = want.setdefault(key, [0, row])
            total[0] += row
        got = f.group_by(*by).agg(pl.col("i").sum()).collect().to_dict()
        assert list(zip(*(got[c] for c in by))) == list(want)
        assert got["i"] == [total for total, _ in want.values()]
