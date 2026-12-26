"""Parquet files of every type, encoding, codec and page layout, damaged ones, and which row groups a filter reads."""

import datetime as dt
import random
import subprocess
import sys
from pathlib import Path

import numpy as np
import polars
import pyarrow as pa
import pyarrow.parquet as pq
import pytest

from compare import compare, normalise, to_table
from frames import shaped
from harness import import_platelet

pl = import_platelet()

N = 5000
RNG = np.random.default_rng(7)


def nulls(values, type, share=0.2):
    return pa.array(values, type, mask=RNG.random(len(values)) < share)


def everything() -> pa.Table:
    """Every type we have, with and without nulls, and the units that become microseconds."""
    whole = shaped("1025")["t"]
    big = RNG.integers(-(2**63), 2**63 - 1, N)
    columns = {
        **{name: pa.concat_arrays([c.combine_chunks()] * 5)[:N] for name, c in zip(whole.column_names, whole.columns)},
        "i64": pa.array(big), "u64 big": pa.array(big.astype("u8")), "u32 big": pa.array(RNG.integers(0, 2**32, N), pa.uint32()),
        "i32 required": pa.array(RNG.integers(-(2**31), 2**31, N), pa.int32()), "rising": pa.array(np.arange(N) * 1000),
        "i8 all": pa.array(RNG.integers(-128, 128, N), pa.int8()), "u16 all": nulls(RNG.integers(0, 65536, N), pa.uint16()),
        "one": pa.array([1] * N), "bool": pa.array(RNG.random(N) < 0.5), "true": nulls(np.full(N, True), pa.bool_()),
        "paths": pa.array([f"/a/rather/long/path/{i // 10}/{'é' * (i % 7)}" for i in range(N)]),
        "ms": nulls(RNG.integers(-(10**12), 10**12, N), pa.timestamp("ms")), "ns": nulls(RNG.integers(-(10**14), 10**14, N) * 1000, pa.timestamp("ns")),
        "zone": nulls(RNG.integers(0, 10**15, N), pa.timestamp("us", "America/New_York")), "utc ms": nulls(RNG.integers(0, 10**12, N), pa.timestamp("ms", "UTC")),
        "dur s": nulls(RNG.integers(-(10**9), 10**9, N), pa.duration("s")), "dur ms": nulls(RNG.integers(-(10**9), 10**9, N), pa.duration("ms")),
        "dur ns": nulls(RNG.integers(-(10**9), 10**9, N) * 1000, pa.duration("ns")),
    }
    return pa.table(columns)


TABLE = everything()


def in_micros(table):
    """What platelet makes of a table: all times count microseconds."""
    types = [pa.timestamp("us", t.tz) if pa.types.is_timestamp(t) else pa.duration("us") if pa.types.is_duration(t) else t for t in table.schema.types]
    return normalise(table.cast(pa.schema(list(zip(table.column_names, types)))))


def read(path):
    return to_table(pl.read_parquet(path).collect())


INTS = ("i", "i32", "i32 required", "i64", "u64 big", "u32 big", "rising", "one", "i8 all", "u16 all", "d", "ts", "ns", "ms", "dur s")
TEXTS = ("s", "paths")
ENCODINGS = {
    "default": {},
    "plain": {"use_dictionary": False},
    "delta": {"use_dictionary": False, "column_encoding": {**dict.fromkeys(INTS, "DELTA_BINARY_PACKED"), **dict.fromkeys(TEXTS, "DELTA_BYTE_ARRAY")}},
    "delta length": {"use_dictionary": False, "column_encoding": dict.fromkeys(TEXTS, "DELTA_LENGTH_BYTE_ARRAY")},
    "split": {"use_dictionary": False, "column_encoding": dict.fromkeys((*INTS, "f", "x", "f32"), "BYTE_STREAM_SPLIT")},
    "boolean runs": {"use_dictionary": False, "column_encoding": dict.fromkeys(("b", "bool", "true"), "RLE")},
}


@pytest.mark.parametrize("pages", ["1.0", "2.0"])
@pytest.mark.parametrize("encoding", ENCODINGS)
@pytest.mark.parametrize("size", [100, 1 << 20])
def test_every_type_and_encoding(tmp_path, encoding, pages, size):
    path = tmp_path / "f.parquet"
    pq.write_table(TABLE, path, data_page_version=pages, data_page_size=size, write_batch_size=min(size, 1024), row_group_size=1700, **ENCODINGS[encoding])
    compare(in_micros(TABLE), read(path))


# Files with few row groups have their pages opened before the scan, and units are cut inside pages.
MANY = pa.concat_tables([TABLE] * 9).combine_chunks().append_column("at", pa.array(np.arange(9 * N)))


@pytest.mark.parametrize("pages", ["1.0", "2.0"])
@pytest.mark.parametrize("encoding", ENCODINGS)
@pytest.mark.parametrize("groups", [17_000, 10**6])
def test_units_that_share_pages(tmp_path, encoding, pages, groups):
    path = tmp_path / "f.parquet"
    pq.write_table(MANY, path, data_page_version=pages, data_page_size=1 << 16, row_group_size=groups, **ENCODINGS[encoding])
    want = in_micros(MANY)
    compare(want, read(path))
    # A test of one column first, whose rows decide which pages of the others are opened.
    for low, high in ((0, 60_000), (20_000, 20_010), (16_383, 33_000), (44_990, 10**9)):
        got = pl.read_parquet(path).filter((pl.col("at") >= low) & (pl.col("at") < high)).collect()
        compare(want[low:high], to_table(got))


@pytest.mark.parametrize("pages", ["1.0", "2.0"])
@pytest.mark.parametrize("codec", ["none", "snappy", "gzip", "zstd", "lz4", "brotli"])
def test_every_codec(tmp_path, codec, pages):
    path = tmp_path / "f.parquet"
    pq.write_table(TABLE, path, compression=codec, data_page_version=pages)
    compare(in_micros(TABLE), read(path))


@pytest.mark.parametrize("level", [-7, 1, 3, 9, 19, 22])
def test_zstd_of_every_level(tmp_path, level):
    """Levels differ in the kinds of blocks, tables and distances they use. Pages of a megabyte have several blocks."""
    rng = np.random.default_rng(level + 7)
    n = 300_000
    words = [f"{w} {w * 7 % 1000:x}" for w in range(3000)]
    table = pa.table({
        "noise": rng.integers(-(2**63), 2**63 - 1, n),
        "near": np.cumsum(rng.integers(0, 9, n)),
        "price": rng.integers(0, 10**6, n) / 100,
        "same": np.full(n, 7),
        "period": np.tile(np.arange(13), n // 13 + 1)[:n],
        "flag": pa.array(rng.random(n) < 0.02),
        "text": [words[i] for i in rng.zipf(1.3, n) % 3000],
    })
    path = tmp_path / "f.parquet"
    pq.write_table(table, path, compression="zstd", compression_level=level, use_dictionary=False, row_group_size=n)
    compare(in_micros(table), read(path))


@pytest.mark.parametrize("codec", ["uncompressed", "snappy", "gzip", "zstd", "lz4", "brotli"])
def test_files_of_polars(tmp_path, codec):
    path = tmp_path / "f.parquet"
    frame = polars.from_arrow(TABLE.drop_columns(["dur s"]))
    frame.write_parquet(path, compression=codec, row_group_size=1700)
    compare(in_micros(frame.to_arrow()), read(path))


def test_int96_and_files_without_an_arrow_schema(tmp_path):
    path = tmp_path / "f.parquet"
    t = TABLE.select(["ns", "s", "i8 all", "zone"])
    pq.write_table(t, path, use_deprecated_int96_timestamps=True, store_schema=False)
    want = in_micros(t.set_column(3, "zone", t["zone"].cast(pa.timestamp("us", "UTC"))))
    got = read(path)
    # INT96 has no place for a time zone.
    compare(want.set_column(3, "zone", want["zone"].cast(pa.timestamp("us"))), got)


@pytest.mark.parametrize("dictionary", [True, False])
def test_nanoseconds_that_would_be_lost(tmp_path, dictionary):
    path = tmp_path / "f.parquet"
    # Written with a dictionary that has an entry no row uses, and a null in place of the row that did.
    a = pa.array([1000, 1001, 3000] * 10).cast(pa.timestamp("ns"))
    if dictionary:
        a = pa.DictionaryArray.from_arrays(pa.array([0, None, 2] * 10, pa.int32()), a[:3])
        pq.write_table(pa.table({"a": a}), path)
        assert read(path)["a"].cast(pa.int64()).to_pylist() == [1, None, 3] * 10
        a = pa.DictionaryArray.from_arrays(pa.array([0, 1, 2] * 10, pa.int32()), a.dictionary)
    pq.write_table(pa.table({"a": a, "b": range(30)}), path, use_dictionary=dictionary)
    with pytest.raises(pl.CastError, match='"a"'):
        pl.read_parquet(path).collect()
    pq.write_table(pa.table({"a": pa.array([2**62], pa.timestamp("ms"))}), path)
    with pytest.raises(pl.CastError, match='"a"'):
        pl.read_parquet(path).collect()


def test_what_we_have_no_type_for_is_named(tmp_path):
    path = tmp_path / "f.parquet"
    pq.write_table(pa.table({"t": pa.array([dt.time(1)]), "x": pa.array([b"a"]), "n": pa.nulls(1), "h": pa.array([1.5], pa.float16()), "a": [1]}), path)
    shown = [str(t) for t in pl.read_parquet(path).schema.values()]
    assert shown == ["Time", "Binary", "Null", "Float16", "Int64"]
    with pytest.raises(pl.UnsupportedError, match='"t"'):
        pl.read_parquet(path).collect()


# --- Row groups that a filter rules out


OPS = {"==": lambda a, b: a == b, "!=": lambda a, b: a != b, "<": lambda a, b: a < b, "<=": lambda a, b: a <= b, ">": lambda a, b: a > b, ">=": lambda a, b: a >= b}


def spread_out(kind):
    """Ten groups of 10 rows, each with its own range, one of them all null."""
    nan, inf = float("nan"), float("inf")
    if kind == "int":
        values = [i // 10 * 100 + i % 10 for i in range(100)]
        return values, [0, 5, 105, 109, 110, 300, 909, -1, 2000]
    if kind == "float":
        values = [i // 10 * 10.0 + i % 10 for i in range(100)]
        values[3], values[45], values[60:70] = nan, nan, [nan] * 10
        values[20:30] = [-0.0] * 10
        values[30:40] = [0.0] * 10
        values[99] = inf
        return values, [0.0, -0.0, nan, inf, -inf, 45.0, 44.0, 19.5]
    long = "x" * 100
    values = [f"{'abcdefghij'[i // 10]}{long}{i % 10}" for i in range(100)]
    return [*values[:95], "日本" * 60, "é", "", "\U0010ffff" * 30, "z"], ["a", "b" + long, "b" + long + "0", "b" + long + "9", "j", "日本" * 60, "", "\U0010ffff" * 30]


@pytest.mark.parametrize("kind", ["int", "float", "text"])
@pytest.mark.parametrize("writer", ["pyarrow", "polars", "no statistics"])
def test_skipping_never_changes_a_result(tmp_path, kind, writer):
    values, literals = spread_out(kind)
    values[70:80] = [None] * 10
    values[11] = None
    path = tmp_path / "f.parquet"
    t = pa.table({"a": values, "i": range(100)})
    if writer == "polars":
        polars.from_arrow(t).write_parquet(path, row_group_size=10)
    else:
        pq.write_table(t, path, row_group_size=10, write_statistics=writer == "pyarrow")
    whole = tmp_path / "whole.parquet"
    pq.write_table(t, whole, write_statistics=False)
    for literal in literals:
        for name, op in OPS.items():
            got = to_table(pl.read_parquet(path).filter(op(pl.col("a"), literal)).collect())
            want = to_table(pl.read_parquet(whole).filter(op(pl.col("a"), literal)).collect())
            assert got["i"].to_pylist() == want["i"].to_pylist(), (name, literal)


@pytest.mark.parametrize("kind, op, literal, groups", [
    ("int", "==", 305, [3]), ("int", "<", 100, [0]), ("int", "<=", 100, [0, 1]), ("int", ">", 809, [9]), ("int", ">=", 809, [8, 9]), ("int", "==", 50, []),
    ("text", "==", "c" + "x" * 100 + "4", [2, 9]), ("text", "<", "b", [0, 9]), # Group 6 holds nothing but NaN, for which writers leave the statistics out.
    ("float", "<", 5.0, [0, 2, 3, 6]), ("float", "==", 85.0, [6, 8]),
])
def test_a_filter_reads_only_what_it_needs(tmp_path, kind, op, literal, groups):
    """The pages of all other groups are overwritten, so reading one would fail or give wrong rows."""
    values, _ = spread_out(kind)
    values[70:80] = [None] * 10
    path = tmp_path / "f.parquet"
    pq.write_table(pa.table({"a": values, "i": range(100)}), path, row_group_size=10, compression="none")
    want = to_table(pl.read_parquet(path).filter(OPS[op](pl.col("a"), literal)).collect())
    data = bytearray(path.read_bytes())
    meta = pq.read_metadata(path)
    for g in set(range(10)) - set(groups):
        for c in range(2):
            m = meta.row_group(g).column(c)
            start = min(m.data_page_offset, m.dictionary_page_offset or m.data_page_offset)
            data[start : start + m.total_compressed_size] = b"\xff" * m.total_compressed_size
    path.write_bytes(data)
    compare(want, to_table(pl.read_parquet(path).filter(OPS[op](pl.col("a"), literal)).collect()))


# --- Damage

DAMAGE = """
import random, sys, tempfile
from pathlib import Path
sys.path[:0] = [{tests!r}]
from harness import import_platelet
pl = import_platelet()
good, path = Path(sys.argv[1]).read_bytes(), Path(sys.argv[2])
rng = random.Random(int(sys.argv[3]))
outcomes = {{"read": 0, "refused": 0}}
for _ in range(int(sys.argv[4])):
    b = bytearray(good)
    how = rng.random()
    if how < .15:
        b = b[: rng.randrange(len(b))]
    elif how < .3:
        at = rng.randrange(len(b))
        del b[at : at + rng.randrange(1, 40)]
    elif how < .4:
        at = rng.randrange(len(b))
        b[at:at] = rng.randbytes(rng.randrange(1, 20))
    else:
        for _ in range(rng.choice((1, 1, 2, 8))):
            b[rng.randrange(4, len(b))] = rng.choice((0, 1, 0x7f, 0x80, 0xff, rng.randrange(256)))
    path.write_bytes(b)
    try:
        f = pl.read_parquet(path)
        f.collect()
        outcomes["read"] += 1
    except (pl.ParseError, pl.UnsupportedError, pl.CastError, pl.DuplicateColumnError) as e:
        outcomes["refused"] += 1
        assert path.name in str(e) or isinstance(e, (pl.UnsupportedError, pl.DuplicateColumnError)), str(e)
print(outcomes["read"], outcomes["refused"])
"""

SMALL = {
    "plain": (["i", "x", "s", "b", "f32", "i8", "d", "ts"], {"use_dictionary": False, "compression": "none"}),
    "dictionary": (["i", "x", "s", "f32", "u8", "ns", "dur ms"], {"compression": "none"}),
    "delta": (["i", "i32", "paths", "s", "u8"], {"use_dictionary": False, "compression": "none", "column_encoding": {
        "i": "DELTA_BINARY_PACKED", "i32": "DELTA_BINARY_PACKED", "u8": "DELTA_BINARY_PACKED", "paths": "DELTA_BYTE_ARRAY", "s": "DELTA_LENGTH_BYTE_ARRAY"}}),
    "split": (["i", "f", "f32"], {"use_dictionary": False, "compression": "none", "column_encoding": "BYTE_STREAM_SPLIT"}),
    "boolean runs": (["b", "bool", "true"], {"use_dictionary": False, "compression": "none", "column_encoding": "RLE", "data_page_version": "2.0"}),
    "int96": (["ns", "i"], {"use_deprecated_int96_timestamps": True, "store_schema": False, "compression": "none"}),
    **{codec: (["i", "s", "b"], {"compression": codec}) for codec in ("snappy", "gzip", "zstd", "lz4", "brotli")},
}


@pytest.mark.parametrize("rows", [200, 40_000])
@pytest.mark.parametrize("name", SMALL)
def test_damaged_files_fail_with_a_typed_error(tmp_path, name, rows):
    """In a process of its own, so that a crash is a failure and not the end of the suite."""
    columns, options = SMALL[name]
    good = tmp_path / "good.parquet"
    # The larger ones have small pages, so that the damage hits their headers too, and they are opened before the scan.
    pq.write_table(MANY.select(columns)[:rows], good, **options, **({} if rows == 200 else {"data_page_size": 2000, "write_batch_size": 200}))
    times = 400 if rows == 200 else 100
    code = DAMAGE.format(tests=str(Path(__file__).parent))
    done = subprocess.run([sys.executable, "-c", code, str(good), str(tmp_path / "bad.parquet"), str(random.Random(name).randrange(10**6)), str(times)],
                          capture_output=True, text=True, timeout=120)
    assert done.returncode == 0, (done.returncode, done.stderr[-3000:])
    read_, refused = map(int, done.stdout.split())
    assert refused > (100 if rows == 200 else 10)


@pytest.mark.parametrize("step", [1, -1])
def test_keys_that_are_numbers_in_one_row_group_and_codes_in_the_next(tmp_path, step):
    """Both are in one unit. The groups that were found by their number have to be found again in a dictionary, or `last` is wrong. They are few,
    because a larger index would be built anew. Keys that ascend at first have no index at all until then."""
    few = np.arange(300) % 40 + 280
    keys = np.concatenate([np.arange(300)[::step], few, np.arange(300)[::step], few + 10]).astype("u2")
    polars.DataFrame({"k": keys, "i": np.arange(len(keys))}).write_parquet(tmp_path / "x.parquet", row_group_size=300)
    meta = pq.read_metadata(tmp_path / "x.parquet")
    assert [meta.row_group(i).column(0).has_dictionary_page for i in range(4)] == [False, True, False, True]
    values, first, counts = np.unique(keys, return_index=True, return_counts=True)
    order = np.argsort(first)
    last = {k: i for i, k in enumerate(keys.tolist())}
    got = pl.scan_parquet(tmp_path / "x.parquet").group_by("k").agg(pl.len(), pl.col("i").last()).rows()
    assert got == [(k, n, last[k]) for k, n in zip(values[order].tolist(), counts[order].tolist())]


def test_a_test_is_done_once_per_entry_of_a_dictionary(tmp_path):
    """With the same result as row by row: from a file without dictionaries, and from a frame."""
    r = np.random.default_rng(11)
    n = 60_000
    # The row groups have dictionaries of their own, one of them none, and one more entries than a batch has rows.
    words = [f"{a} {b}" for a in ("red", "green", "Blue", "") for b in ("cat", "dog", "12", "x" * 20)]
    text = np.array(words, object)[r.integers(0, len(words), n)]
    text[20_000:40_000] = [f"red {i % 9000}" for i in range(20_000)]
    text[50_000:] = [f"cat number {i}" for i in range(10_000)]
    gone = r.random(n) < 0.1
    gone[:10_000] = False
    days = np.datetime64("2024-01-01") + r.integers(0, 60, n)
    t = pa.table({
        "id": np.arange(n), "s": pa.array(text, pa.string(), mask=gone), "n": pa.array(r.integers(-5, 40, n), mask=gone), "f": pa.array(r.integers(0, 9, n) / 4),
        "d": pa.array(days, mask=gone), "other": r.integers(0, 5, n)})
    pq.write_table(t, tmp_path / "coded.parquet", row_group_size=10_000, use_dictionary=["s", "n", "f", "d"], dictionary_pagesize_limit=1 << 20)
    pq.write_table(t, tmp_path / "plain.parquet", row_group_size=10_000, use_dictionary=False)
    s, num, f, d, other = (pl.col(c) for c in ("s", "n", "f", "d", "other"))
    late = other + 0 < 1  # a test that runs before, row by row
    tests = {
        "contains": [s.str.contains("ca")], "regex": [~s.str.contains("^(red|Blue).*[a-z]$")], "nothing": [s.str.contains("no such text")],
        "null passes": [s.is_null() | s.str.contains("dog")], "only nulls": [s.str.to_lowercase().is_null()], "filled": [s.fill_null("cat").str.starts_with("cat")],
        "twice": [s.str.contains("cat"), ~s.str.starts_with("red")], "in": [num.is_in([1, 2, 30])], "sum": [(num * 2 + 1) % 3 == 1], "round": [f.round(0) == 1],
        "month": [d.dt.month() == 2], "weekday": [d.dt.weekday().is_null() | (d.dt.weekday() > 5)], "when": [pl.when(num > 3).then(num < 9).otherwise(num.is_null())],
        "after another": [late, s.str.contains("cat")], "before another": [s.str.contains("cat"), num.is_in([3, 4, 5]), late], "two columns": [s.str.contains("cat") | (num == 3)],
        "same column again": [s.str.to_uppercase().str.contains("CAT"), s.str.len_chars() > 8],
    }
    frame = pl.from_arrow(t)
    for name, some in tests.items():
        def result(source, some=some):
            for test in some:
                source = source.filter(test)
            return to_table(source.with_columns(up=s.str.to_uppercase()).collect())

        want = result(frame)
        assert (0 < want.num_rows < n) == (name != "nothing"), name
        for file in ("coded", "plain"):
            assert result(pl.scan_parquet(tmp_path / f"{file}.parquet")).equals(want), (name, file)


def test_an_entry_of_a_dictionary_that_no_row_has_left_may_fail(tmp_path):
    n = 30_000
    t = pa.table({"kind": pa.array(np.arange(n) % 3), "s": pa.array([("1", "2", "bad")[i % 3] for i in range(n)])})
    pq.write_table(t, tmp_path / "f.parquet", use_dictionary=["s"])
    f, number = pl.scan_parquet(tmp_path / "f.parquet"), pl.col("s").cast(pl.Int64)
    assert f.filter(pl.col("kind") < 2).filter(number + 0 == 2).collect().height == n // 3
    with pytest.raises(pl.CastError, match='cannot cast "bad"'):
        f.filter(number + 0 == 2).collect()
