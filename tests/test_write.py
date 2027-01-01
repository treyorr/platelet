"""Files that platelet writes, read back by pyarrow, Polars and platelet itself."""

import datetime as dt
import os
import random
import stat
import subprocess
import sys

import numpy as np
import polars
import pyarrow as pa
import pyarrow.parquet as pq
import pytest

from compare import compare, normalise, to_table
from harness import import_platelet
from test_parquet import TABLE as WHOLE, in_micros

pl = import_platelet()
TABLE = in_micros(WHOLE)

CODECS = ["zstd", "snappy", "gzip", "lz4", "uncompressed"]


def frame(table):
    return pl.from_arrow(table)


def check_parquet(table, path, **options):
    """All three readers find the table that was written."""
    frame(table).write_parquet(path, **options)
    want = in_micros(table)
    compare(want, normalise(pq.read_table(path)))
    compare(want, normalise(polars.read_parquet(path).to_arrow()))
    compare(want, to_table(pl.read_parquet(path).collect()))
    return pq.ParquetFile(path)


@pytest.mark.parametrize("codec", CODECS)
def test_every_type_and_codec(tmp_path, codec):
    file = check_parquet(TABLE, tmp_path / "x.parquet", compression=codec)
    names = {"zstd": "ZSTD", "snappy": "SNAPPY", "gzip": "GZIP", "lz4": "LZ4", "uncompressed": "UNCOMPRESSED"}
    assert {file.metadata.row_group(0).column(i).compression for i in range(TABLE.num_columns)} == {names[codec]}
    assert file.schema_arrow.field("zone").type.tz == "America/New_York"


@pytest.mark.parametrize("codec", ["lz4", "zstd", "snappy"])
def test_numbers_and_texts_of_every_shape(tmp_path, codec):
    """Matches of any length, any number of bytes between them, and far apart, as another library reads them."""
    rng = np.random.default_rng(7)
    rows = 90_000
    noise = rng.integers(0, 2**62, rows)
    gaps = [bytes(rng.integers(33, 127, i % 40).astype("u1")).decode() + "the same end of a text, of which some is left out"[: 4 + i % 45] for i in range(rows)]
    check_parquet(pa.table({
        "near": noise % 200_000, "far": rng.integers(0, 9000, rows) * 104_729, "sums": np.cumsum(noise % 1000), "prices": (noise % 10_000_000) / 100, "round": np.round(rng.normal(size=rows), 2),
        "half": np.where(np.arange(rows) % 9000 < 4000, noise, 5), "high": (noise % 30_000) << 40, "noise": noise, "small": (noise % 100_000).astype("i4"), "f32": (noise % 70_000 / 8).astype("f4"),
        "gaps": gaps, "numbered": [f"Customer#{x:09d}" for x in noise % 10**9],
    }), tmp_path / "x.parquet", compression=codec)


def test_types_without_the_arrow_schema(tmp_path):
    """What a reader makes of the file that doesn't know Arrow's own schema."""
    frame(TABLE).write_parquet(tmp_path / "x.parquet")
    read = {f.name: f for f in map(pq.ParquetFile(tmp_path / "x.parquet").schema.column, range(TABLE.num_columns))}
    types = {name: str(c.logical_type) for name, c in read.items()}
    assert types["paths"] == "String" and types["i8 all"] == "Int(bitWidth=8, isSigned=true)" and types["u64 big"] == "Int(bitWidth=64, isSigned=false)"
    assert "isAdjustedToUTC=true, timeUnit=microseconds" in types["zone"] and "isAdjustedToUTC=false" in types["ms"]


@pytest.mark.parametrize("rows", [1, 7, 8, 9, 63, 64, 65, 65535, 65536, 65537, 300_000])
def test_every_size(tmp_path, rows):
    rng = np.random.default_rng(rows)
    some = rng.random(rows) < 0.3
    runs = (np.arange(rows) // 50) % 3
    check_parquet(pa.table({
        "few": pa.array(rng.integers(0, 5, rows)), "few nulls": pa.array(rng.integers(0, 300, rows), mask=some), "runs": pa.array(runs, mask=runs == 1),
        "many": pa.array(rng.integers(0, 2**60, rows)), "one": pa.array(["the same text"] * rows), "none": pa.array([None] * rows, pa.string()),
        "bool": pa.array(rng.random(rows) < 0.5, mask=some), "text": pa.array([f"{i} is a number" for i in range(rows)], mask=some),
        "f32": pa.array(rng.random(rows).astype("f4"), mask=some), "i8": pa.array(rng.integers(-128, 128, rows).astype("i1"), mask=some),
    }), tmp_path / "x.parquet")


@pytest.mark.parametrize("seed", range(24))
def test_numbers_of_every_shape(tmp_path, seed):
    """Pages of numbers have a zstd encoder of our own, so libzstd has to read what it makes."""
    rng = np.random.default_rng(seed)
    rows = [1, 5, 30, 1000, 20_000, 70_000, 200_000, 300_000][seed % 8]
    columns = {}
    for i, kind in enumerate(["i4", "i8", "f4", "f8", "u4", "u8"]):
        high = int(rng.choice([2, 300, 70_000, 2**31 - 1]))
        whole = rng.integers(0, high, rows)
        shape = [
            whole, np.sort(whole), rng.random(rows) * high, np.round(rng.random(rows) * high, 2), np.arange(rows) * 3, rng.normal(0, 1, rows) * high / 9,
            np.repeat(whole, 50)[:rows], np.tile(whole[:97], rows // 97 + 1)[:rows], np.where(rng.random(rows) < 0.01, whole, 7),
        ][(seed + i * 2) % 9]
        with np.errstate(all="ignore"):
            values = np.asarray(shape).astype(kind)
        columns[kind] = pa.array(values, mask=rng.random(rows) < rng.choice([0, 0.1, 0.9]))
    check_parquet(pa.table(columns), tmp_path / "x.parquet")


def test_statistics(tmp_path):
    nan, inf = float("nan"), float("inf")
    columns = {
        "i": pa.array([3, None, -5]), "u": pa.array([1, 2**64 - 1, 2], pa.uint64()), "i8": pa.array([-128, 127, 0], pa.int8()),
        "f": [1.5, -inf, None], "nan": [1.0, nan, 2.0], "zeros": [0.0, 0.0, 0.0], "minus": [-0.0, -0.0, -1.0], "s": ["b", "é", "a"],
        "long": ["x" * 1000, "a", "b"], "b": [True, None, True], "none": pa.array([None] * 3, pa.int64()), "d": [dt.date(1969, 1, 1), dt.date(2024, 1, 1), None],
    }
    frame(pa.table(columns)).write_parquet(tmp_path / "x.parquet")
    group = pq.ParquetFile(tmp_path / "x.parquet").metadata.row_group(0)
    stats = {group.column(i).path_in_schema: group.column(i).statistics for i in range(group.num_columns)}
    limits = {k: (s.min, s.max) if s.has_min_max else None for k, s in stats.items()}
    assert limits == {
        "i": (-5, 3), "u": (1, 2**64 - 1), "i8": (-128, 127), "f": (-inf, 1.5), "nan": None, "zeros": (-0.0, 0.0), "minus": (-1.0, 0.0),
        "s": ("a", "é"), "long": None, "b": (True, True), "none": None, "d": (dt.date(1969, 1, 1), dt.date(2024, 1, 1)),
    }
    assert str(limits["zeros"][0]) == "-0.0" and str(limits["minus"][1]) == "0.0"
    assert [stats[k].null_count for k in ("i", "u", "none")] == [1, 0, 3]


def test_dictionaries_where_they_pay(tmp_path):
    n = 100_000
    file = check_parquet(pa.table({"few": pa.array(np.arange(n) % 1000), "id": pa.array(np.arange(n)), "word": [f"word number {i % 50}" for i in range(n)],
                                   "late": pa.array(np.where(np.arange(n) < 50_000, 1, np.arange(n)))}), tmp_path / "x.parquet")
    group = file.metadata.row_group(0)
    assert [group.column(i).has_dictionary_page for i in range(4)] == [True, False, True, True]


@pytest.mark.parametrize("codec", ["zstd", "uncompressed"])
def test_which_columns_get_a_dictionary(tmp_path, codec):
    n = 150_000
    rng = np.random.default_rng(3)
    few, many = rng.integers(0, 10_000, n), rng.permutation(n)
    columns = {
        "ten thousand": (few * 1_000_003, True),
        "ten thousand near": (few, True),
        "different": (many * 1_000_003, False),
        "sorted fours": (np.arange(n) // 4 * 1_000_003, codec == "uncompressed"),
        "sorted fours near": (np.arange(n) // 4, codec == "uncompressed"),
        "sorted hundreds": (np.arange(n) // 100 * 1_000_003, True),
        "texts": (np.char.add("a text of the number ", few.astype(str)), True),
        "different texts": (np.char.add("a text of the number ", many.astype(str)), False),
    }
    table = pa.table({name: pa.array(values.tolist()) for name, (values, _) in columns.items()})
    pl.from_arrow(table).write_parquet(tmp_path / "x.parquet", compression=codec)
    group = pq.read_metadata(tmp_path / "x.parquet").row_group(0)
    assert group.num_rows == n
    assert {name: group.column(i).has_dictionary_page for i, name in enumerate(columns)} == {name: has for name, (_, has) in columns.items()}
    compare(normalise(table), normalise(pq.read_table(tmp_path / "x.parquet")))


def test_long_texts_that_share_their_bytes_and_that_do_not(tmp_path):
    """The writer takes rows with the same bytes for the same text, and has to look where they differ. A text begins as others of its length do."""
    rng = np.random.default_rng(4)
    n = 200_000
    words = [f"word {i:03} of a few" for i in range(300)] + ["short", "", "twelve bytes", "thirteen byte"]
    s = pa.array([None if x < 0.1 else words[i] for x, i in zip(rng.random(n), rng.integers(0, len(words), n))], pa.large_string())
    table = pa.table({"s": s, "i": np.arange(n)})
    pq.write_table(table, tmp_path / "codes.parquet", row_group_size=70_000)
    pq.write_table(table, tmp_path / "plain.parquet", row_group_size=70_000, use_dictionary=False)
    for kind in "codes", "plain":
        scan = pl.scan_parquet(tmp_path / f"{kind}.parquet")
        for name, query, want in (
            ("all", scan, table),
            ("some", scan.filter(pl.col("i") % 3 == 1), table.filter(pa.array(np.arange(n) % 3 == 1))),
            ("few", scan.filter(pl.col("i") % 701 == 1), table.filter(pa.array(np.arange(n) % 701 == 1))),
        ):
            compare(want, to_table(query.collect()))
            query.sink_parquet(tmp_path / "out.parquet")
            compare(want, normalise(pq.read_table(tmp_path / "out.parquet")))
            assert pq.read_metadata(tmp_path / "out.parquet").row_group(0).column(0).has_dictionary_page


def test_a_query_streams_into_a_file(tmp_path):
    n = 2_000_000
    table = pa.table({"i": np.arange(n), "k": np.arange(n) % 100, "s": pa.array([f"text {i % 1000}" for i in range(n)])})
    pq.write_table(table, tmp_path / "in.parquet")
    scan = pl.read_parquet(tmp_path / "in.parquet")
    for name, keep in {"many": table["k"].to_numpy() < 90, "few": table["k"].to_numpy() == 7, "none": np.zeros(n, bool)}.items():
        kept = scan.filter({"many": pl.col("k") < 90, "few": pl.col("k") == 7, "none": pl.col("k") < 0}[name])
        kept.write_parquet(tmp_path / "out.parquet")
        compare(normalise(table.filter(pa.array(keep))), normalise(pq.read_table(tmp_path / "out.parquet")))
        groups = pq.ParquetFile(tmp_path / "out.parquet").metadata.num_row_groups
        assert groups <= {"many": 9, "few": 1, "none": 0}[name]
        kept.write_csv(tmp_path / "out.csv")
        if name != "none":
            compare(normalise(table.filter(pa.array(keep))), to_table(pl.read_csv(tmp_path / "out.csv").collect()))
    grouped = scan.group_by("k").agg(pl.col("i").sum())
    grouped.write_parquet(tmp_path / "groups.parquet")
    compare(to_table(grouped.collect()), normalise(pq.read_table(tmp_path / "groups.parquet")))


def test_the_same_bytes_with_any_number_of_threads(tmp_path):
    n = 700_000
    pq.write_table(pa.table({"i": np.arange(n), "k": np.arange(n) % 100, "s": [f"text {i % 1000}" for i in range(n)]}), tmp_path / "in.parquet")
    code = """
import sys
sys.path.insert(0, sys.argv[1])
from harness import import_platelet
pl = import_platelet()
scan = pl.read_parquet(sys.argv[2])
scan.write_parquet(sys.argv[3] + ".parquet")
scan.filter(pl.col("k") < 3).write_csv(sys.argv[3] + ".csv")
"""
    runs = [subprocess.run([sys.executable, "-c", code, os.path.dirname(__file__), str(tmp_path / "in.parquet"), str(tmp_path / threads)],
                           env={**os.environ, "BLOOD_THREADS": threads}, capture_output=True, text=True) for threads in ("1", "3", "10")]
    assert all(r.returncode == 0 for r in runs), runs
    for kind in ("parquet", "csv"):
        assert len({(tmp_path / f"{threads}.{kind}").read_bytes() for threads in ("1", "3", "10")}) == 1


@pytest.mark.skipif(sys.platform != "darwin", reason="only macOS measures it: Linux counts what the test itself had before the process began, and Windows has no resource module")
@pytest.mark.parametrize("write", ["sink_parquet", "sink_csv"])
def test_a_result_does_not_have_to_fit_in_memory(tmp_path, write):
    n = 1_000_000
    t = pa.table({"i": np.random.default_rng(1).integers(0, 1 << 60, n), "x": np.random.default_rng(2).random(n)})
    pq.write_table(t, tmp_path / "in.parquet")
    code = """
import resource, sys
sys.path.insert(0, sys.argv[1])
from harness import import_platelet
pl = import_platelet()
getattr(pl.scan_parquet([sys.argv[2]] * int(sys.argv[4])), sys.argv[5])(sys.argv[3])
print(resource.getrusage(resource.RUSAGE_SELF).ru_maxrss)
"""

    def peak(times):
        done = subprocess.run([sys.executable, "-c", code, os.path.dirname(__file__), str(tmp_path / "in.parquet"), str(tmp_path / "out"), str(times), write],
                              capture_output=True, text=True, env={**os.environ, "BLOOD_THREADS": "3"})
        assert done.returncode == 0, done.stderr
        return int(done.stdout)

    few, many = peak(2), peak(16)
    size = (tmp_path / "out").stat().st_size
    assert size > 220_000_000 and many < few + size / 5
    read = pl.scan_parquet if write == "sink_parquet" else pl.scan_csv
    assert read(tmp_path / "out").select(pl.len(), lo=pl.col("i").min(), hi=pl.col("i").max()).rows() == [(16 * n, t["i"].to_numpy().min(), t["i"].to_numpy().max())]


def test_small_and_large_units_in_turn(tmp_path):
    """Some units leave enough rows for a row group of their own, some few, some none, and all rows stay in order."""
    n = 5_000_000
    unit = np.arange(n) // 262_144
    share = np.array([1, 0.1, 0, 0.3, 0.01, 1, 0.2, 0.2, 0.2, 0.2, 0.2, 1, 0, 0, 0.05, 1, 1, 0.1, 0.1, 0.1])
    keep = np.random.default_rng(4).random(n) < share[unit]
    f = pl.from_arrow(pa.table({"i": np.arange(n), "keep": keep})).filter(pl.col("keep")).select("i", s=pl.col("i").cast(pl.String))
    f.sink_parquet(tmp_path / "x.parquet")
    back = pq.read_table(tmp_path / "x.parquet")
    assert (back["i"].to_numpy() == np.arange(n)[keep]).all() and back["s"].to_pylist()[::9999] == [str(i) for i in np.arange(n)[keep][::9999]]
    meta = pq.read_metadata(tmp_path / "x.parquet")
    sizes = [meta.row_group(i).num_rows for i in range(meta.num_row_groups)]
    assert max(sizes) <= 262_144 and len(sizes) < 16
    f.sink_csv(tmp_path / "x.csv")
    assert to_table(pl.read_csv(tmp_path / "x.csv").select("i"))["i"].to_numpy().tolist() == back["i"].to_numpy().tolist()


def failing(tmp_path):
    """A query that fails only after some of its units are done."""
    (tmp_path / "bad.csv").write_text("a\n" + "1\n" * 5_000_000 + "x\n" + "1\n" * 5_000_000)
    return pl.read_csv(tmp_path / "bad.csv")


@pytest.mark.parametrize("write", ["write_parquet", "write_csv"])
def test_a_failure_leaves_the_old_file(tmp_path, write):
    out = tmp_path / "here" / "out"
    out.parent.mkdir()
    query = failing(tmp_path)
    for old in (None, b"old"):
        if old:
            out.write_bytes(old)
        with pytest.raises(pl.ParseError):
            getattr(query, write)(out)
        assert [p.name for p in out.parent.iterdir()] == (["out"] if old else [])
        assert not old or out.read_bytes() == old
    for path, error in {tmp_path / "missing" / "x": FileNotFoundError, out.parent: IsADirectoryError}.items():
        with pytest.raises(error):
            getattr(frame(pa.table({"a": [1]})), write)(path)
    assert [p.name for p in out.parent.iterdir()] == ["out"]


def test_a_file_can_replace_the_one_it_is_made_from(tmp_path):
    path, link = tmp_path / "x.parquet", tmp_path / "link.parquet"
    pq.write_table(pa.table({"a": np.arange(1000)}), path)
    path.chmod(0o640)
    link.symlink_to(path)
    pl.read_parquet(link).filter(pl.col("a") < 10).write_parquet(link)
    assert pq.read_table(path)["a"].to_pylist() == list(range(10))
    # Windows has no mode bits to keep.
    assert link.is_symlink() and (sys.platform == "win32" or stat.S_IMODE(path.stat().st_mode) == 0o640)
    assert len(list(tmp_path.iterdir())) == 2


def test_names_of_codecs(tmp_path):
    one = frame(pa.table({"a": [1]}))
    with pytest.raises(pl.UnsupportedError, match="brotli"):
        one.write_parquet(tmp_path / "x", compression="brotli")
    with pytest.raises(ValueError, match="compression"):
        one.write_parquet(tmp_path / "x", compression="best")
    with pytest.raises(ValueError, match="separator"):
        one.write_csv(tmp_path / "x", separator=";;")
    assert not list(tmp_path.iterdir())


# --- CSV -----------------------------------------------------------------------------------------


def same_csv(table, tmp_path, **options):
    frame(table).write_csv(tmp_path / "x.csv", **options)
    assert (tmp_path / "x.csv").read_bytes().decode() == polars.from_arrow(table).write_csv(**options)


def test_csv_floats(tmp_path):
    rng = random.Random(2)
    edges = [m * 10.0**e for e in range(-330, 309) for m in (1.0, 1.5, 9.999999, -1.2345678901234567)]
    bits = np.random.default_rng(2).integers(0, 2**64, 50_000, dtype="u8")
    short = [round(rng.uniform(-1000, 1000), rng.randrange(8)) * 10.0 ** rng.randrange(-9, 14) for _ in range(50_000)]
    doubles = pa.array([*edges, 0.0, -0.0, *short, None], pa.float64())
    same_csv(pa.table({"a": pa.concat_arrays([doubles, pa.array(bits.view("f8"))])}), tmp_path)
    with np.errstate(over="ignore"):
        singles = np.array([*edges, 0.0, -0.0, *short]).astype("f4")
    same_csv(pa.table({"a": pa.concat_arrays([pa.array(singles), pa.array((bits >> 32).astype("u4").view("f4"))])}), tmp_path)


def test_csv_times(tmp_path):
    rng = np.random.default_rng(3)
    days = pa.array([*rng.integers(-3_000_000, 3_000_000, 2000), 0, -1, -719529, 2932897, None], pa.int32())
    times = pa.array([*rng.integers(-(2**61), 2**61, 2000), *rng.integers(-(10**15), 10**16, 2000), 0, -1, None], pa.int64())
    same_csv(pa.table({"d": days.cast(pa.date32())}), tmp_path)
    same_csv(pa.table({"t": times.cast(pa.timestamp("us")), "utc": times.cast(pa.timestamp("us", "UTC"))}), tmp_path)


def test_csv_texts_and_separators(tmp_path):
    texts = ["", "a,b", 'q"q', "n\nn", "r\rr", " sp ", None, "é", "-", "1", "true", "\t", "a;b", "longer than twelve bytes", "longer, than twelve bytes", 'longer "than" twelve']
    table = pa.table({"s": texts, "a;b": texts[::-1], "n": range(16), 'q"': [True, None] * 8, "x,y": pa.array([2**64 - 1] * 16, pa.uint64())})
    for separator in ",;\t| ":
        same_csv(table, tmp_path, separator=separator)
        if separator != "\t":
            again = to_table(pl.read_csv(tmp_path / "x.csv", separator=separator).collect())
            assert again["s"].to_pylist() == texts
    same_csv(table, tmp_path, include_header=False)
    same_csv(table.slice(0, 0), tmp_path)


def test_csv_texts_of_every_length(tmp_path):
    """Text is searched 16 bytes at a time, and up to twelve bytes lie in the column itself."""
    texts = [x[:at] + odd + x[at + 1:] for n in [1, 2, 11, 12, 13, 15, 16, 17, 31, 32, 33, 40] for x in ["x" * n] for at in {0, n // 2, n - 1} for odd in 'x,"\n\r']
    same_csv(pa.table({"s": texts, "n": range(len(texts)), "t": texts[::-1]}), tmp_path)


def test_numbers_that_hold_the_separator_are_quoted(tmp_path):
    table = pa.table({"a": [1.5, -2.0], "b": [10, 7], "c": [True, False]})
    for separator in ".-1e":
        frame(table).write_csv(tmp_path / "x.csv", separator=separator)
        assert to_table(pl.read_csv(tmp_path / "x.csv", separator=separator).collect()).to_pydict() == table.to_pydict()


def test_what_csv_has_no_form_for(tmp_path):
    for column, says in (pa.array([1], pa.duration("us")), "Duration"), (pa.array([1], pa.timestamp("us", "Asia/Tokyo")), "Asia/Tokyo"):
        with pytest.raises(pl.UnsupportedError, match=says):
            frame(pa.table({"a": column})).write_csv(tmp_path / "x.csv")
