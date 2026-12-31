"""Many files as one, by a list or by wildcards, and files that are in memory."""

import gc
import io
import os
import subprocess
import sys
from pathlib import Path

import numpy as np
import polars
import pyarrow as pa
import pyarrow.csv as pc
import pyarrow.parquet as pq
import pytest

from compare import compare, normalise, to_table
from harness import import_platelet

pl = import_platelet()


def rows(n=200_000):
    r = np.random.default_rng(11)
    return pa.table({
        "id": np.arange(n), "k": r.integers(0, 40, n), "x": pa.array(r.integers(-50, 50, n) / 4, mask=r.random(n) < 0.1),
        "s": pa.array([f"name {v}, which is long" if v % 3 else str(v) for v in r.integers(0, 60, n).tolist()], mask=r.random(n) < 0.1),
    })


# Files whose dictionaries, row groups and column orders differ, and one without rows.
SIZES = [70_000, 1, 0, 90_000, 9, 39_990]


@pytest.fixture(scope="module")
def parts(tmp_path_factory):
    folder, table, at, out = tmp_path_factory.mktemp("parts"), rows(), 0, {"parquet": [], "csv": []}
    assert sum(SIZES) == table.num_rows
    for i, n in enumerate(SIZES):
        part = table.slice(at, n)
        at += n
        pq.write_table(part.select(["s", "x", "id", "k"] if i % 2 else part.column_names), folder / f"{i}.parquet", row_group_size=[20_000, 1 << 20][i % 2], use_dictionary=i != 3)
        pc.write_csv(part, folder / f"{i}.csv")
        out["parquet"].append(folder / f"{i}.parquet")
        out["csv"].append(folder / f"{i}.csv")
    return out


QUERIES = {
    "all": lambda pl, f: f,
    "one column": lambda pl, f: f.select("s"),
    "no column": lambda pl, f: f.select(pl.len()),
    "head": lambda pl, f: f.head(70_003),
    "slice": lambda pl, f: f.slice(69_999, 7).select("s", "id"),
    "tail": lambda pl, f: f.tail(5),
    "a text": lambda pl, f: f.filter(pl.col("s") == "name 7, which is long").select("id", "x"),
    "texts": lambda pl, f: f.filter(pl.col("s").str.contains("4") | pl.col("s").is_null()).group_by("s").agg(pl.len(), pl.col("x").sum()).sort("s"),
    "skipped groups": lambda pl, f: f.filter(pl.col("id") > 150_000, pl.col("k") == 3).select("id"),
    "groups": lambda pl, f: f.group_by("k").agg(pl.col("x").mean(), pl.col("s").n_unique()).sort("k"),
    "sorted": lambda pl, f: f.sort("k", "id", descending=[True, False]).head(1000),
    "joined": lambda pl, f: f.filter(pl.col("id") % 1000 == 0).join(f.group_by("s").agg(n=pl.len()), on="s").sort("id"),
}


@pytest.mark.parametrize("kind", ["parquet", "csv"])
@pytest.mark.parametrize("name", QUERIES)
def test_many_files_are_one(parts, kind, name):
    query = QUERIES[name]
    # Polars has one file with all rows, because it refuses columns in another order.
    whole = polars.concat([polars.read_parquet(p).select("id", "k", "x", "s") for p in parts["parquet"]])
    want = normalise(query(polars, whole.lazy()).collect().with_columns(polars.col(polars.UInt32).cast(polars.Int64)).to_arrow())
    read = {"parquet": pl.scan_parquet, "csv": pl.scan_csv}[kind]
    held = [p.read_bytes() for p in parts[kind]]
    for files in (parts[kind], tuple(map(str, parts[kind])), held, [h if i % 2 else p for i, (h, p) in enumerate(zip(held, parts[kind]))]):
        compare(want, to_table(query(pl, read(files))), approx={"x": 1e-12} if name == "groups" else None)


def test_the_same_for_any_number_of_threads(parts, tmp_path):
    code = """
import sys
sys.path.insert(0, sys.argv[1])
from harness import import_platelet
pl = import_platelet()
from test_files import QUERIES
for kind, read in (("parquet", pl.scan_parquet), ("csv", pl.scan_csv)):
    for query in QUERIES.values():
        query(pl, read([f"{sys.argv[2]}/{i}.{kind}" for i in range(6)])).write_csv(sys.argv[3])
        with open(sys.argv[3], "rb") as f:
            sys.stdout.buffer.write(f.read())
"""
    folder = str(parts["csv"][0].parent)
    runs = [subprocess.run([sys.executable, "-c", code, os.path.dirname(__file__), folder, str(tmp_path / n)], capture_output=True, env={**os.environ, "BLOOD_THREADS": n}) for n in ("1", "3", "10")]
    assert all(r.returncode == 0 for r in runs), runs[0].stderr
    assert len(runs[0].stdout) > 10_000_000 and len({r.stdout for r in runs}) == 1


def test_more_files_than_a_process_may_open(tmp_path):
    code = """
import os, sys
sys.path.insert(0, sys.argv[1])
from harness import import_platelet
pl = import_platelet()
def limit():  # Windows has no limit on open files to set, and no folder that lists them
    if sys.platform != "win32":
        import resource
        resource.setrlimit(resource.RLIMIT_NOFILE, (100, 100))
def descriptors():
    return 0 if sys.platform == "win32" else len(os.listdir("/dev/fd"))
limit()
for read, end in ((pl.scan_parquet, "parquet"), (pl.scan_csv, "csv")):
    f = read(sys.argv[2] + "/*." + end)
    before = descriptors()
    for _ in range(3):
        assert f.select(pl.len(), pl.col("a").sum()).rows() == [(900, sum(range(900)))]
        assert f.filter(pl.col("s") == "299").to_dict() == {"a": [897, 898, 899], "s": ["299"] * 3}
    os.replace(sys.argv[2] + "/200." + end, sys.argv[2] + "/gone")  # where the last round left one
    try:
        f.collect()
    except FileNotFoundError as e:
        assert e.filename.endswith("200." + end)
    else:
        raise AssertionError
    assert descriptors() == before
"""
    for i in range(300):
        t = pa.table({"a": [3 * i, 3 * i + 1, 3 * i + 2], "s": [f"{i:03}"] * 3})
        pq.write_table(t, tmp_path / f"{i:03}.parquet")
        (tmp_path / f"{i:03}.csv").write_text("a,s\n" + "".join(f"{a},x{i:03}\n" for a in range(3 * i, 3 * i + 3)))
    code = code.replace('== "299"', '.is_in(["299", "x299"])').replace(', "s": ["299"] * 3}', ', "s": [("x" if end == "csv" else "") + "299"] * 3}')
    done = subprocess.run([sys.executable, "-c", code, os.path.dirname(__file__), str(tmp_path)], capture_output=True, text=True)
    assert done.returncode == 0, done.stderr


def as_bytes(table, **options):
    out = io.BytesIO()
    pq.write_table(table, out, **options)
    return out.getvalue()


def test_a_type_holds_what_any_csv_file_shows():
    f = pl.scan_csv([b"a,b,c\n1,2020-01-01,\n", b"a,b,c\n1.5,x,true\n", b"a,b,c\n,,\n"])
    assert [str(t) for t in f.schema.values()] == ["Float64", "String", "Boolean"]
    assert f.rows() == [(1.0, "2020-01-01", None), (1.5, "x", True), (None, None, None)]
    f = pl.scan_csv([b"a,b\n1,x\n", b"b,a\ny,2.5\n"])
    assert f.to_dict() == {"a": [1.0, 2.5], "b": ["x", "y"]}
    assert pl.scan_csv([b"1;x\n", b"2.5;NA\n"], separator=";", has_header=False, null_values="NA").rows() == [(1.0, "x"), (2.5, None)]


@pytest.mark.parametrize("other, says", [
    (pa.table({"a": [1]}), 'file 2 (in memory) has no column "b"'),
    (pa.table({"a": [1], "b": ["x"], "c": [1]}), 'file 2 (in memory) has a column "c"'),
    (pa.table({"a": [1.5], "b": ["x"]}), 'column "a" is Float64 in file 2 (in memory) and Int64 in file 1 (in memory)'),
    (pa.table({"a": [1], "c": ["x"]}), 'has no column "b"'),
])
def test_files_that_do_not_fit(other, says):
    first = pa.table({"a": [1], "b": ["x"]})
    with pytest.raises(pl.ParseError) as e:
        pl.scan_parquet([as_bytes(first), as_bytes(other)])
    assert says in str(e.value)
    if "Float64" not in says:
        with pytest.raises(pl.ParseError, match="read together need the same columns"):
            pl.scan_csv([b"a,b\n1,x\n", b",".join(c.encode() for c in other.column_names) + b"\n" + b",".join(b"1" for _ in other.column_names) + b"\n"])


def test_columns_that_are_there_twice():
    two = pa.table([pa.array([1]), pa.array([2])], names=["a", "a"])
    for files in ([as_bytes(pa.table({"a": [1]})), as_bytes(two)], [as_bytes(two), as_bytes(two)]):
        with pytest.raises((pl.ParseError, pl.DuplicateColumnError)):
            pl.scan_parquet(files)


def test_files_that_change_after_the_scan(tmp_path):
    paths = [tmp_path / f"{i}.parquet" for i in range(3)]
    for p in paths:
        pq.write_table(pa.table({"a": [1]}), p)
    f = pl.scan_parquet(paths)
    pq.write_table(pa.table({"a": [2, 3]}), paths[1])
    assert f.to_dict() == {"a": [1, 2, 3, 1]}
    pq.write_table(pa.table({"b": [2]}), paths[1])
    with pytest.raises(pl.ParseError, match='1.parquet has no column "a"'):
        f.collect()
    for p in paths:
        pq.write_table(pa.table({"a": [1.5]}), p)
    with pytest.raises(pl.ParseError, match="the files changed after they were scanned"):
        f.collect()
    paths[2].unlink()
    with pytest.raises(FileNotFoundError):
        f.collect()


def test_wildcards(tmp_path, monkeypatch):
    for name in ("b.csv", "a.csv", "c.txt", "[x].csv", "deep/er/d.csv", "10.csv", "9.csv"):
        (tmp_path / name).parent.mkdir(parents=True, exist_ok=True)
        (tmp_path / name).write_text(f"n\n{name}\n")
    (tmp_path / "folder.csv").mkdir()
    monkeypatch.chdir(tmp_path)

    def found(source):
        return pl.scan_csv(source).to_dict()["n"]

    assert found("*.csv") == ["10.csv", "9.csv", "[x].csv", "a.csv", "b.csv"]
    assert found(tmp_path / "[ab].csv") == ["a.csv", "b.csv"]
    assert found("?.txt") == ["c.txt"]
    assert found("**/*.csv") == ["10.csv", "9.csv", "[x].csv", "a.csv", "b.csv", "deep/er/d.csv"]
    assert found("[x].csv") == ["[x].csv"]
    assert found(["b.csv", "[a].csv", b"n\nheld\n"]) == ["b.csv", "a.csv", "held"]
    with pytest.raises(FileNotFoundError) as e:
        pl.scan_csv("*.json")
    assert e.value.filename == "*.json"


@pytest.mark.parametrize("wrap", [bytes, bytearray, memoryview, io.BytesIO])
def test_files_in_memory(wrap):
    table = rows(3000)
    f = pl.scan_parquet(wrap(as_bytes(table, row_group_size=700)))
    gc.collect()
    compare(normalise(table), to_table(f))
    compare(normalise(table.slice(2990)), to_table(f.filter(pl.col("id") >= 2990)))
    out = io.BytesIO()
    pc.write_csv(table, out)
    compare(normalise(table), to_table(pl.scan_csv(wrap(out.getvalue()))))


def test_open_files(tmp_path):
    (tmp_path / "x.csv").write_text("a\né\n", encoding="utf-8")
    pq.write_table(pa.table({"a": [1]}), tmp_path / "x.parquet")
    with open(tmp_path / "x.csv", encoding="utf-8") as text, open(tmp_path / "x.csv", "rb") as raw, open(tmp_path / "x.parquet", "rb") as parquet:
        assert pl.scan_csv([text, raw]).to_dict() == {"a": ["é", "é"]}
        assert pl.scan_parquet(parquet).to_dict() == {"a": [1]}
    with open(tmp_path / "x.csv", encoding="utf-8") as text, pytest.raises(TypeError, match="'rb'"):
        pl.scan_parquet(text)
    assert pl.scan_csv(io.StringIO("a\n1\n")).to_dict() == {"a": [1]}


def test_a_frame_keeps_its_bytes():
    def make():
        a, b = as_bytes(rows(5000)), as_bytes(rows(5000).slice(100))
        return pl.scan_parquet(a).join(pl.scan_parquet(b).select("id", y="x"), on="id").filter(pl.col("k") < 20)

    f = make()
    gc.collect()
    noise = [bytes([i]) * 100_000 for i in range(200)]
    want = polars.from_arrow(rows(5000).slice(100)).filter(polars.col("k") < 20).with_columns(y="x")
    compare(normalise(want.to_arrow()), to_table(f.sort("id")))
    assert len(noise) == 200


def test_the_bytes_are_not_copied():
    data = as_bytes(pa.table({"a": np.random.default_rng(1).integers(0, 1 << 60, 1_000_000)}))
    before = sys.getrefcount(data)
    f = pl.scan_parquet(data)
    assert sys.getrefcount(data) == before + 1
    g = f.select("a").collect()
    del f
    gc.collect()
    assert sys.getrefcount(data) == before and len(g) == 1_000_000


def test_errors_of_files_in_memory():
    for bad in (b"", b"PAR1", b"not a parquet file at all", as_bytes(rows(100))[:-5]):
        with pytest.raises(pl.ParseError, match="the file in memory"):
            pl.scan_parquet(bad)
    good = as_bytes(rows(100))
    with pytest.raises(pl.ParseError, match=r"file 2 \(in memory\)"):
        pl.scan_parquet([good, b"no"])
    late = b"a\n" + b"1\n" * 400_000 + b"oops\n" + b"1\n" * 400_000
    with pytest.raises(pl.ParseError, match="row 400002"):
        pl.scan_csv([b"a\n1\n", late]).collect()


def test_names_that_are_not_ascii(tmp_path):
    """Windows has its own encoding of names, and its own separator."""
    folder = tmp_path / "é 日本"
    folder.mkdir()
    f = pl.DataFrame({"s": ["é", "日本"], "n": [1, 2]})
    for end, scan in (("parquet", pl.scan_parquet), ("csv", pl.scan_csv)):
        path = folder / f"ä.{end}"
        getattr(f, f"write_{end}")(path)
        assert scan(path).rows() == scan(str(folder / f"*.{end}")).rows() == f.rows()
        getattr(scan(path), f"sink_{end}")(path)  # made from the file that it replaces
        assert scan(path).rows() == f.rows()
    missing = folder / "ö.parquet"
    with pytest.raises(FileNotFoundError) as e:
        pl.scan_parquet(missing)
    assert e.value.filename == str(missing)
    with pytest.raises(FileNotFoundError):
        f.write_csv(folder / "none" / "x.csv")
    with pytest.raises(IsADirectoryError):
        f.write_csv(folder)
    (folder / "t" / "k=ü").mkdir(parents=True)
    f.write_parquet(folder / "t" / "k=ü" / "a.parquet")
    assert pl.scan_parquet(folder / "t").rows() == [("é", 1, "ü"), ("日本", 2, "ü")]


@pytest.mark.skipif(sys.platform != "win32", reason="only Windows lets one who opens a file shut others out")
def test_a_file_that_another_program_has_to_itself(tmp_path):
    """As a spreadsheet may, with whatever it has open."""
    import ctypes

    path = tmp_path / "x.parquet"
    pl.DataFrame({"a": [1]}).write_parquet(path)
    f = pl.scan_parquet(path)
    kernel = ctypes.WinDLL("kernel32", use_last_error=True)
    kernel.CreateFileW.restype = ctypes.c_void_p
    handle = kernel.CreateFileW(str(path), 0x80000000, 0, None, 3, 0, None)  # to read, sharing nothing, a file that exists
    assert handle != ctypes.c_void_p(-1).value, ctypes.get_last_error()
    try:
        for read in (lambda: pl.scan_parquet(path), f.collect, lambda: pl.scan_csv(path)):
            with pytest.raises(PermissionError) as e:
                read()
            assert e.value.filename == str(path)
    finally:
        kernel.CloseHandle(ctypes.c_void_p(handle))
    assert f.rows() == [(1,)]


def test_files_of_several_folders_come_in_one_order_everywhere(tmp_path):
    """`/` sorts before digits and letters, and Windows' separator after digits and capitals."""
    names = ["a-b", "a", "a1", "aB", "ac"]
    for i, name in enumerate(names):
        (tmp_path / name).mkdir()
        pl.DataFrame({"i": [i]}).write_csv(tmp_path / name / "x.csv")
    assert pl.scan_csv(tmp_path / "*" / "x.csv").to_dict() == {"i": [0, 1, 2, 3, 4]}


def test_replacing_a_file_that_is_open(tmp_path):
    path = tmp_path / "x.csv"
    path.write_text("a\n1\n")
    f = pl.DataFrame({"a": [2]})
    with open(path, "rb") as held:
        if sys.platform == "win32":  # Python opens files so that nobody can replace them, and Windows holds to it
            with pytest.raises(PermissionError):
                f.write_csv(path)
            assert [p.name for p in tmp_path.iterdir()] == ["x.csv"] and pl.scan_csv(path).to_dict() == {"a": [1]}
        else:
            f.write_csv(path)
            assert held.read() == b"a\n1\n" and pl.scan_csv(path).to_dict() == {"a": [2]}


@pytest.mark.parametrize("source, error, says", [
    ([], ValueError, "empty list"),
    (5, TypeError, "a path, the bytes of a file, an open file, or a list of these"),
    ([["a.parquet"]], TypeError, "not a list"),
    (["a\0b"], ValueError, "null byte"),
    ("s3://bucket/key.parquet", pl.UnsupportedError, "files of this machine"),
])
def test_what_is_not_a_file(source, error, says):
    for scan in (pl.scan_parquet, pl.scan_csv):
        with pytest.raises(error, match=says):
            scan(source)


def test_the_plan_names_the_files(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    for i in range(3):
        pq.write_table(pa.table({"a": [i]}), f"{i}.parquet")
    assert "scan_parquet 0.parquet and 2 more:" in pl.scan_parquet("*.parquet").explain()
    assert "scan_parquet the file in memory:" in pl.scan_parquet(Path("0.parquet").read_bytes()).explain()
