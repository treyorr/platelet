"""CSV files that are larger than what one worker reads, damaged, or can't be compared case by case with Polars."""

import bz2
import csv
import datetime as dt
import gzip
import io
import lzma
import os
import random
import subprocess
import sys
import zlib

import polars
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
    with open(path, "w", newline="", encoding="utf-8") as f:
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
    path.write_text("a,b\n" + "".join(f'{i},"{t}"\n' for i, t in enumerate(long * 2)) + "9,end\n", newline="")  # the quoted ones as they are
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


@pytest.mark.parametrize("content, says", [
    (b"PK\x03\x04\x14\0\0\0", "save it as CSV"), ("a,b\n1,x\n".encode("utf-16"), 'encoding="utf-16"'),
    (b"\xfe\xff" + "a\n1\n".encode("utf-16-be"), 'encoding="utf-16"'), (bz2.compress(b"a\n1\n"), "bz2.open"), (b"\x1f\x8b\x08\0", "gzip"), ("a\n1\n".encode("utf-32"), 'encoding="utf-32"'),
    (b"\0\0\xfe\xff\0\0\0a", 'encoding="utf-32"'), (b"a,b\r1,x\r2,y", "carriage return"),
    (zlib.compress(b"a,b\n1,x\n"), "zlib.decompress"), (zlib.compress(b"a,b\n1,x\n", 9), "zlib.decompress"), (zlib.compress(b"a,b\n1,x\n", 1), "zlib.decompress"),
    ("a,b\n1,x\n".encode("utf-16-le"), 'encoding="utf-16-le"'), ("a,b\n1,x\n".encode("utf-16-be"), 'encoding="utf-16-be"'),
    (b"a,b\r" + b"1,x\r" * 100_000, "carriage return"), (b"a,b\r1,x\r2,y\n", "carriage return"),
])
def test_files_that_are_no_table(tmp_path, content, says):
    (tmp_path / "x.csv").write_bytes(content)
    with pytest.raises(pl.ParseError, match=says) as e:
        pl.scan_csv(tmp_path / "x.csv")
    assert "x.csv" in str(e.value)


@pytest.mark.parametrize("content", [b"BZh1,b\n1,2\n", b"a,b\r\r\n1,x\r\r\n", b"a,b\n1\r,2\n", b'"a\rb",c\n1,2\n', b"a\rb,c\n1,2\n", b"a,b\r", b"a,b\n1,x\r"])
def test_what_only_looks_like_one(content):
    frame = pl.read_csv(content)
    assert len(frame.columns) == 2 and frame.collect().height <= 1


def test_carriage_returns_with_other_options():
    for options in ({"has_header": False}, {"skip_rows": 1}, {"skip_rows": 1, "has_header": False}):
        with pytest.raises(pl.ParseError, match="carriage return"):
            pl.scan_csv(b"a,b\r1,2\r3,4\r", **options)


def test_skipped_lines_with_quotes():
    title = b'Size 12" report\n'
    with pytest.raises(pl.ParseError, match="row 4"):  # not taken for text by the quote in the title
        pl.read_csv(title + b'a,b\n1,x\n2,"y"z\n', skip_rows=1).collect()
    assert pl.read_csv(title + b"a\n" + b"1\n" * 50_000, skip_rows=1).collect().height == 50_000
    assert pl.read_csv(title * 3 + b"a\n1\n", skip_rows=3).rows() == [(1,)]
    assert pl.read_csv(b'"a ""title""\nof two lines"\na\n1\n', skip_rows=1).rows() == [(1,)]
    assert pl.read_csv(title + b'1,"p\nq"\n', skip_rows=1, has_header=False).rows() == [(1, "p\nq")]


def test_bzip2_is_told_whatever_the_encoding():
    for encoding in ("cp1252", "utf8-lossy", "utf-16"):
        with pytest.raises(pl.ParseError, match="bz2.open"):
            pl.scan_csv(bz2.compress(b"a\n1\n"), encoding=encoding)


def test_a_compressed_file_is_read_through_an_open_one(tmp_path):
    for module in (gzip, bz2, lzma):
        with module.open(tmp_path / "x", "wb") as f:
            f.write("a,b\n1,é\n".encode("cp1252"))
        assert pl.read_csv(module.open(tmp_path / "x"), encoding="cp1252").rows() == [(1, "é")]


def test_an_encoding_is_decoded_wherever_the_file_comes_from(tmp_path):
    (tmp_path / "1.csv").write_bytes("né;x\n1,5;é\n".encode("cp1252"))
    (tmp_path / "2.csv").write_bytes("né;y\n2;€\n".encode("cp1252"))
    options = {"separator": ";", "encoding": "cp1252", "decimal_comma": True}
    for source in (tmp_path / "1.csv", (tmp_path / "1.csv").read_bytes(), io.BytesIO((tmp_path / "1.csv").read_bytes()),
                   io.TextIOWrapper(io.BytesIO("né;x\n1,5;é\n".encode()), encoding="utf-8")):
        assert pl.read_csv(source, **options).rows() == [(1.5, "é")]
    both = [(1.5, "é", None), (2.0, None, "€")]
    for source in (tmp_path / "*.csv", [tmp_path / "1.csv", (tmp_path / "2.csv").read_bytes()]):
        assert pl.read_csv(source, union_by_name=True, **options).rows() == both
    assert pl.scan_csv(tmp_path / "*.csv", union_by_name=True, **options).head(1).collect().rows() == both[:1]
    assert "1.csv and 1 more" in pl.scan_csv(tmp_path / "*.csv", union_by_name=True, **options).explain()
    # The files that the frame names are read again for a contract, and are what was decoded.
    frame = pl.scan_csv(tmp_path / "1.csv", **options)
    (tmp_path / "1.csv").write_text("gone\n")
    assert frame.collect().rows() == [(1.5, "é")]
    assert frame.split(pl.Contract({"né": pl.Float64})).counts["rejected"] == 0
    difference = pl.schema_diff([tmp_path / "2.csv", b"a\n1\n"], format="csv", **options)
    assert "2.csv" in str(difference.to_dicts())


@pytest.mark.parametrize("content, encoding, says", [
    (b"a\n\x81\n", "cp1252", "not cp1252"), (b"a\n" + b"1\n" * 600_000 + b"\xff\n", "ascii", "byte 1200002"),
    (b"a\n1\n", "utf-16", "not utf-16"), ("é".encode("utf-16") + b"x", "utf-16", "byte 4"),
])
def test_a_file_that_is_not_in_its_encoding(tmp_path, content, encoding, says):
    (tmp_path / "x.csv").write_bytes(content)
    with pytest.raises(pl.ParseError, match=says) as e:
        pl.scan_csv(tmp_path / "x.csv", encoding=encoding)
    assert "x.csv" in str(e.value)


def test_a_missing_file_with_an_encoding(tmp_path):
    with pytest.raises(FileNotFoundError) as e:
        pl.scan_csv(tmp_path / "x.csv", encoding="cp1252")
    assert e.value.filename == str(tmp_path / "x.csv")


def test_an_encoding_across_the_pieces_in_which_it_is_decoded():
    text = "a\n" + "é€👍x\n" * 300_000
    for encoding in ("utf-16", "utf-32", "gb18030"):
        assert to_table(pl.read_csv(text.encode(encoding), encoding=encoding))["a"].to_pylist() == ["é€👍x"] * 300_000


@pytest.mark.parametrize("options, error", [
    ({"quote_char": "ab"}, ValueError), ({"quote_char": "é"}, ValueError), ({"quote_char": "\n"}, ValueError), ({"quote_char": 1}, TypeError),
    ({"quote_char": "'", "separator": "'"}, ValueError), ({"skip_rows": -1}, ValueError), ({"skip_rows": 1.5}, TypeError),
    ({"skip_rows": None}, TypeError), ({"decimal_comma": 1}, TypeError), ({"truncate_ragged_lines": "x"}, TypeError),
    ({"encoding": "nope"}, ValueError), ({"encoding": "base64"}, ValueError), ({"encoding": "rot13"}, ValueError), ({"encoding": None}, TypeError),
])
def test_options_that_cannot_be(options, error):
    with pytest.raises(error):
        pl.scan_csv(b"a\n1\n", **options)


def test_options_at_their_edges():
    assert pl.read_csv(b"a\n1\n", truncate_ragged_lines=None, encoding="UTF8", skip_rows=0).rows() == [(1,)]
    with pytest.raises(pl.ParseError, match="nothing left"):
        pl.read_csv(b"a\n1\n", skip_rows=10**30)
    with pytest.raises(pl.ParseError, match="row 4"):
        pl.read_csv(b"T\nU\na\nx\n", skip_rows=2, schema_overrides={"a": pl.Int64}).collect()


def test_decimal_commas_of_every_length():
    """Short numbers and long ones, and those at the very end of the bytes, are read by different code."""
    digits = "1234567890" * 7
    values = [f"{sign}{digits[:n]},{digits[n : n + k]}" for sign in ("", "-") for n in range(1, 40) for k in (0, 1, 7, 30)] + ["1,5E-3", "0,1", ",5", "-,5", "+2,5"]
    for order in (values, values[::-1]):
        got = pl.read_csv(("a;b\n" + "".join(f"{v};x\n" for v in order)).encode(), separator=";", decimal_comma=True, schema_overrides={"a": pl.Float64})
        assert got.to_dict()["a"] == [float(v.replace(",", ".")) for v in order]
    for bad in ("1,5,5", "1.5", "1.234,5", "1,234.5", "1" * 40 + ",5,5", "1" * 40 + ".5"):
        for after in ("", "1,5\n" * 100):
            with pytest.raises(pl.ParseError, match="row 2"):
                pl.read_csv(f"a\n{bad}\n{after}".encode(), separator=";", decimal_comma=True, schema_overrides={"a": pl.Float64}).collect()


def dialect(rng):
    """The options of a file, and how Python's writer writes it."""
    quote = rng.choice(['"', '"', "'", None])
    separator = rng.choice([",", ";", "\t", "|"])
    options = {"separator": separator, "quote_char": quote, "skip_rows": rng.choice([0, 0, 3]), "decimal_comma": rng.random() < 0.5,
               "truncate_ragged_lines": rng.random() < 0.5}
    if quote is None and separator == ",":
        options["decimal_comma"] = False  # nobody could tell the two apart
    writer = {"delimiter": separator, "lineterminator": rng.choice(["\n", "\r\n"]), "quoting": csv.QUOTE_NONE if quote is None else csv.QUOTE_MINIMAL}
    if quote:
        writer["quotechar"] = quote
    else:
        writer |= {"quotechar": None, "escapechar": None}
    return options, writer


@pytest.mark.parametrize("seed", range(12))
def test_random_dialects(tmp_path, seed, request):
    """More than one unit of rows with everything that the dialect makes hard: what Python writes comes back."""
    rng = random.Random(request.config.getoption("--fuzz-seed") + seed)
    options, writer = dialect(rng)
    quote, separator, cut, comma = (options[k] for k in ("quote_char", "separator", "truncate_ragged_lines", "decimal_comma"))
    words = ["plain", "é日本👍" * 9, "x" * 300, "5'" if quote == '"' else '5"', "a b"]
    if quote:
        words += [f"a{separator}b", f"say {quote}hi{quote}", "two\nlines", "\n\n", quote, f"{quote}\n{quote}", f",{separator}\n,"]
    number = lambda x: str(x).replace(".", ",") if comma else str(x)
    rows = [[i, rng.choice(words), rng.randrange(-1000, 1000) / 8, rng.choice(words)] for i in range(40_000)]
    out = io.StringIO()
    out.write("Report" + writer["lineterminator"] * options["skip_rows"])
    out = out if options["skip_rows"] else io.StringIO()
    csv.writer(out, **writer).writerow(["i", "s", "x", "t"])
    body = csv.writer(out, **writer)
    short = rng.random() < 0.5
    for i, s, x, t in rows:
        row = [i, s, number(x), t]
        if short and i % 997 == 500:
            row = row[:3]
        elif cut and i % 991 == 7:
            row += [rng.choice(words), "extra"]
        body.writerow(row)
    data = (b"\xef\xbb\xbf" if rng.random() < 0.3 else b"") + out.getvalue().encode()
    assert len(data) > 2**21
    path = tmp_path / "dialect.csv"
    path.write_bytes(data)
    got = read(path, **options)
    assert got["i"].to_pylist() == list(range(40_000))
    assert got["x"].to_pylist() == [r[2] for r in rows]
    assert got["s"].to_pylist() == [r[1] for r in rows]
    assert got["t"].to_pylist() == [None if short and r[0] % 997 == 500 else r[3] for r in rows]


PIECES = [",", "\n", '"', '""', "\r\n", "1", "-", "0", "1.5", "e5", "true", "x", "é", " ", "\r", ",,", '"a"', '"a,\n"', "nan", "9" * 19, b"\xff", b"\x00",
          "'", "''", ";", "\t", "1,5", ",5", "'a,\n'", '5"', "\n\n", b"\xff\xfe", b"\x1f\x8b"]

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
    options = {}
    if rng.random() < 0.6:
        options = {"separator": rng.choice(",;\\t|"), "quote_char": rng.choice(['"', "'", None]), "skip_rows": rng.choice([0, 0, 1, 3]),
                   "decimal_comma": rng.random() < 0.5, "truncate_ragged_lines": rng.random() < 0.5,
                   "encoding": rng.choice(["utf8", "utf8", "utf8-lossy", "cp1252", "utf-16"])}
    try:
        got = to_table(pl.read_csv(path, has_header=header, **options).collect())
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
