"""CSV files that are larger than what one worker reads, damaged, or can't be compared case by case with Polars."""

import csv
import datetime as dt
import os
import random
import subprocess
import sys

import polars
import pyarrow as pa
import pytest

from compare import compare, normalise, to_table
from harness import import_platelet

pl = import_platelet()


def read(path, **options):
    return to_table(pl.read_csv(path, **options).collect())


def same_as_polars(path, **options):
    compare(normalise(polars.read_csv(path, **options).to_arrow()), read(path, **options))


def of_every_type():
    """For each type that text can hold, values at its edges."""
    utc = dt.timezone.utc
    ints = {pl.Int8: 8, pl.Int16: 16, pl.Int32: 32, pl.Int64: 64}
    return {**{ty: [-(2 ** (bits - 1)), 0, None, 2 ** (bits - 1) - 1] for ty, bits in ints.items()},
            **{ty: [0, 1, None, 2**bits - 1] for ty, bits in ((pl.UInt8, 8), (pl.UInt16, 16), (pl.UInt32, 32), (pl.UInt64, 64))},
            pl.Float32: [1.5, float("-inf"), None, 3.4028234663852886e38], pl.Float64: [0.1, float("inf"), None, 1.7976931348623157e308],
            pl.Boolean: [True, False, None, True], pl.String: ["007", "", None, 'a,b "c"\nd'],
            pl.Date: [dt.date(1, 1, 1), dt.date(1969, 12, 31), None, dt.date(9999, 12, 31)],
            pl.Datetime: [dt.datetime(1, 1, 1), dt.datetime(1969, 12, 31, 23, 59, 59, 999999), None, dt.datetime(9999, 12, 31, 23, 59, 59, 999999)],
            pl.Datetime("us", "UTC"): [dt.datetime(1, 1, 1, tzinfo=utc), dt.datetime(1970, 1, 1, tzinfo=utc), None, dt.datetime(2024, 2, 29, 12, tzinfo=utc)]}


@pytest.mark.parametrize("ty", of_every_type(), ids=repr)
def test_what_is_written_is_read_back_with_its_type(tmp_path, ty):
    frame = pl.DataFrame({"x": of_every_type()[ty], "n": [1, 2, 3, 4]}, schema={"x": ty, "n": pl.Int64})
    frame.write_csv(tmp_path / "x.csv")
    got = pl.read_csv(tmp_path / "x.csv", schema_overrides={"x": ty})
    assert got.schema == frame.schema and got.rows() == frame.rows()


def test_overrides_of_several_files_and_of_bytes(tmp_path):
    (tmp_path / "1.csv").write_text("zip,price\n01234,5\n")
    (tmp_path / "2.csv").write_text("price,zip\n7,99\n")
    types = {"zip": pl.String, "price": pl.Float64}
    got = pl.read_csv(tmp_path / "*.csv", schema_overrides=types)
    assert got.schema == types and got.rows() == [("01234", 5.0), ("99", 7.0)]
    assert pl.read_csv(b"zip,price\n99,1\n", schema_overrides=types).rows() == [("99", 1.0)]
    assert pl.read_csv(b"5\n", has_header=False, schema_overrides={"column_0": pl.Int8}).schema == {"column_0": pl.Int8}


@pytest.mark.parametrize("given, error", [([("a", pl.Int64)], pl.UnsupportedError), ({"a": int}, pl.UnsupportedError), ({"a": "x"}, TypeError),
                                          ({1: pl.Int64}, TypeError), ({"a": pl.Int64.nullable()}, TypeError)])
def test_overrides_that_cannot_be(given, error):
    with pytest.raises(error):
        pl.scan_csv(b"a\n1\n", schema_overrides=given)


@pytest.mark.parametrize("ends", ["\n", "\r\n"])
def test_quotes_across_the_cuts(tmp_path, ends):
    """10 MB in which a fifth of the bytes that look like a line's end aren't one, wherever the file is cut."""
    rng = random.Random(3)
    texts = ["plain", "", "a,b", 'say "hi"', "two\nlines", "\n\n", '"', ",\n,", "é日本👍" * 9, "x" * 300, '"\n"', " "]
    rows = [[i, rng.choice(texts), rng.choice(["", rng.random()]), rng.choice(texts)] for i in range(200_000)]
    path = tmp_path / "quotes.csv"
    with open(path, "w", newline="") as f:
        writer = csv.writer(f, lineterminator=ends)
        writer.writerow(["i", "s", "x", "t"])
        writer.writerows(rows)
    assert path.stat().st_size > 5 * 2**21
    got = read(path)
    assert got["i"].to_pylist() == [r[0] for r in rows]
    assert got["x"].to_pylist() == [None if r[2] == "" else r[2] for r in rows]
    # Python's writer puts no quotes around an empty text, so it comes back as null.
    for name, k in (("s", 1), ("t", 3)):
        assert got[name].to_pylist() == [r[k] or None for r in rows]


def test_rows_longer_than_a_unit(tmp_path):
    path = tmp_path / "long.csv"
    long = ("line, with a comma\n" * 160_000, "y" * 5_000_000, "z\n")
    path.write_text("a,b\n" + "".join(f'{i},"{t}"\n' for i, t in enumerate(long * 2)) + "9,end\n")
    got = read(path)
    assert got["a"].to_pylist() == [*range(6), 9]
    assert got["b"].to_pylist() == [*long * 2, "end"]


def test_rows_of_every_shape_in_a_large_file(tmp_path):
    """Short rows and blank lines take another path than whole ones."""
    rng = random.Random(5)
    lines = ["1,2.5,x", "7", "", "3,4", ",,", "123456789,1e3,yy", '5,,"q,q"', '"6","0.25",""']
    path = tmp_path / "ragged.csv"
    path.write_text("a,b,c\n" + "\n".join(rng.choice(lines) if i // 20_000 % 2 else lines[0] for i in range(700_000)))
    same_as_polars(path)


def test_types_come_from_all_over_the_file(tmp_path):
    path = tmp_path / "late.csv"
    path.write_text("a,b,c\n" + "1,1,true\n" * 100_000 + "2.5,x,\n" * 100_000)
    assert [str(t) for t in pl.read_csv(path).schema.values()] == ["Float64", "String", "Boolean"]


def test_an_error_names_the_row_wherever_it_is(tmp_path):
    path = tmp_path / "late.csv"
    good = '1,"two\nlines"\n' * 400_000
    path.write_text("a,b\n" + good + "oops,x\n" + good + "worse,x\n" + "1,x\n" * 100_000)
    for threads in ("1", "3", "10"):
        code = "import sys\nsys.path.insert(0, sys.argv[2])\nfrom harness import import_platelet\npl = import_platelet()\ntry: pl.read_csv(sys.argv[1]).collect()\nexcept pl.ParseError as e: print(e)"
        done = subprocess.run([sys.executable, "-c", code, str(path), os.path.dirname(__file__)], capture_output=True, text=True, env={**os.environ, "BLOOD_THREADS": threads})
        assert "row 400002" in done.stdout and "`oops`" in done.stdout, done


def test_a_file_that_changed_is_noticed(tmp_path):
    path = tmp_path / "changes.csv"
    path.write_text("a\n1\n")
    frame = pl.read_csv(path)
    path.write_text("a\nx\n")
    with pytest.raises(pl.ParseError, match="changed after it was scanned"):
        frame.collect()


@pytest.mark.parametrize("separator", ["", ";;", "é", '"', "\n", "\r"])
def test_separators_that_cannot_be(tmp_path, separator):
    (tmp_path / "x.csv").write_text("a\n1\n")
    with pytest.raises(ValueError, match="separator"):
        pl.read_csv(tmp_path / "x.csv", separator=separator)


PIECES = [",", "\n", '"', '""', "\r\n", "1", "-", "0", "1.5", "e5", "true", "x", "é", " ", "\r", ",,", '"a"', '"a,\n"', "nan", "9" * 19, b"\xff", b"\x00"]

FUZZ = """
import random, sys
sys.path.insert(0, sys.argv[1])
from harness import import_platelet
pl = import_platelet()
from compare import to_table
from test_csv import PIECES
rng = random.Random(int(sys.argv[2]))
path = sys.argv[3]
read = 0
for _ in range(int(sys.argv[4])):
    content = b"".join(p if isinstance(p, bytes) else p.encode() for p in rng.choices(PIECES, k=rng.randrange(1, 40)))
    header = rng.random() < 0.7
    if header:
        content = b"a,b,c\\n" + content
    with open(path, "wb") as f:
        f.write(content)
    try:
        got = to_table(pl.read_csv(path, has_header=header).collect())
    except (pl.ParseError, pl.DuplicateColumnError):
        continue
    read += 1
print(read)
"""


def test_any_bytes_give_a_frame_or_a_typed_error(tmp_path):
    runs = [subprocess.Popen([sys.executable, "-c", FUZZ, os.path.dirname(__file__), str(seed), str(tmp_path / f"{seed}.csv"), "1500"],
                             stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True) for seed in range(3)]
    for run in runs:
        out, err = run.communicate()
        assert run.returncode == 0, err
        assert int(out) > 100
