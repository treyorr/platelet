"""Parquet, CSV and JSON, in and out. Files are written by pyarrow, by Polars, or as literal text."""

import functools
import gzip
import lzma
import operator
from pathlib import Path

import polars
import pyarrow as pa
import pyarrow.parquet as pq

from frames import FEW_SHAPES, SHAPES, shaped
from files import ROOT, text
from harness import Raises, case, error, exactly, retyped

MIN = -(2**63)

# --- Parquet -------------------------------------------------------------------------------------


@functools.lru_cache(maxsize=None)
def parquet(shape, writer, compression, **options) -> str:
    path = ROOT / f"{abs(hash((shape, writer, compression, *options.items())))}.parquet"
    table = shaped(shape)["t"]
    if writer == "pyarrow":
        pq.write_table(table, path, compression=compression, **options)
    else:
        polars.from_arrow(table).write_parquet(path, compression=compression, **options)
    return str(path)


def scan(name, query=lambda pl, t: t, shape="1025", writer="pyarrow", compression="snappy", options=None, **case_options):
    """`query(pl, t)` on a frame scanned from a file."""
    case(f"parquet/{name}", lambda pl, f: query(pl, pl.scan_parquet(parquet(shape, writer, compression, **(options or {})))),
         tables={}, **case_options)


for writer in ("pyarrow", "polars"):
    for compression in ("snappy", "zstd", "none" if writer == "pyarrow" else "uncompressed"):
        for shape in SHAPES:
            scan(f"{writer} {compression} {shape}", shape=shape, writer=writer, compression=compression)
SMALL_GROUPS = {"row_group_size": 100}
for writer in ("pyarrow", "polars"):
    scan(f"{writer} small row groups", writer=writer, options=SMALL_GROUPS)
    scan(f"{writer} small row groups, filter", lambda pl, t: t.filter(pl.col("id").is_between(450, 550)), writer=writer, options=SMALL_GROUPS)
for name, options in {
    "no dictionary": {"use_dictionary": False},
    "data page v2": {"data_page_version": "2.0"},
    "tiny pages": {"data_page_size": 64, "write_batch_size": 8},
    "no statistics": {"write_statistics": False},
}.items():
    scan(name, options=options)
scan("projection", lambda pl, t: t.select("s", "id"))
scan("filter on an unselected column", lambda pl, t: t.filter(pl.col("i") > 0).select("s"), options=SMALL_GROUPS)
scan("filter that skips every row group", lambda pl, t: t.filter(pl.col("id") < 0), options=SMALL_GROUPS)
scan("filter on nulls", lambda pl, t: t.filter(pl.col("i").is_null()), options=SMALL_GROUPS)
scan("filter on a string", lambda pl, t: t.filter(pl.col("s") == "日本"), options=SMALL_GROUPS)
scan("filter on NaN", lambda pl, t: t.filter(pl.col("f") > 1.0), options=SMALL_GROUPS)
scan("head", lambda pl, t: t.head(150), options=SMALL_GROUPS)
scan("tail", lambda pl, t: t.tail(150), options=SMALL_GROUPS)
scan("no columns, only a count", lambda pl, t: t.select(pl.len().cast(pl.Int64)), options=SMALL_GROUPS)
# Texts of one length that differ in one byte, before, at and after each edge where a comparison changes
# method: 4 bytes sit in an Arrow view, 12 fit in it, and longer ones are compared 8 bytes at a time.
ALIKE = ["".join("#" if i == at else "=" for i in range(size)) for size in (3, 4, 5, 12, 13, 16, 17, 40) for at in range(-1, size)]
for layout, options in {"plain": {"use_dictionary": False}, "dictionary": {}}.items():
    def alike(options=options, layout=layout):
        path = ROOT / f"alike {layout}.parquet"
        if not path.exists():
            pq.write_table(pa.table({"s": ALIKE * 3, "n": range(3 * len(ALIKE))}), path, **options)
        return str(path)

    case(f"parquet/alike texts as keys, {layout}", lambda pl, f, p=alike: pl.scan_parquet(p()).group_by("s").agg(pl.col("n").sum()), tables={})
    for text_ in ("=" * 13, "=" * 16 + "#", "=" * 20 + "#" + "=" * 19, "=" * 39 + "#"):
        for op, apply in {"==": operator.eq, "!=": operator.ne, "<": operator.lt}.items():
            case(f"parquet/alike texts {op} {text_}, {layout}", lambda pl, f, p=alike, t=text_, apply=apply: (
                pl.scan_parquet(p()).filter(apply(pl.col("s"), t)).group_by("s").agg(pl.col("n").sum())), tables={})
for key in ("k", "s"):
    for shape in SHAPES:
        scan(f"spike by {key} {shape}", lambda pl, t, k=key: (
            t.filter(pl.col("x") > 0.5).group_by(k).agg(pl.col("x").sum().alias("v_sum"), pl.len())),
            shape=shape, approx={"v_sum": 1e-12}, diverges="counts-are-int64", expect=retyped(len=pa.int64()))
scan("group", lambda pl, t: t.filter(pl.col("x") > 0.5).group_by("s").agg(pl.col("i").sum()), shape="200000", options={"row_group_size": 30_000})


@functools.lru_cache
def nested() -> str:
    """Types platelet doesn't have, beside one it does."""
    path = str(ROOT / "nested.parquet")
    pq.write_table(pa.table({
        "list": [[1, 2], [], None],
        "struct": [{"x": 1}, None, {"x": None}],
        "decimal": pa.array([None, 1, 2], pa.decimal128(10, 2)),
        "a": [1, 2, 3],
    }), path)
    return path


case("parquet/unsupported columns left alone", lambda pl, f: pl.scan_parquet(nested()).select("a"))


@functools.lru_cache
def broken() -> str:
    path = ROOT / "broken.parquet"
    path.write_bytes(Path(parquet("65", "pyarrow", "snappy")).read_bytes()[:-20])
    return str(path)


error("parquet/truncated file", lambda pl, f: pl.scan_parquet(broken()), "ParseError", "broken.parquet", polars="ComputeError")


def write_and_read_back(pl, f):
    f.t.collect().write_parquet(f.tmp / "out.parquet")
    return pq.read_table(f.tmp / "out.parquet")


case("parquet/write", write_and_read_back, shapes=FEW_SHAPES)

# --- CSV -----------------------------------------------------------------------------------------


def csv(name, content, query=lambda pl, t: t, diverges=(), expect=None, **options):
    case(f"csv/{name}", lambda pl, f: query(pl, pl.scan_csv(text(content), **options)), tables={}, diverges=diverges, expect=expect)


csv("infers types", "i,f,b,s\n1,1.5,true,x\n-2,2,false,y\n")
csv("empty fields are null", "i,f,b,s\n1,,true,\n,2.5,,y\n")
csv("quoted empty string", 'a,b\n"",1\n,2\n')
csv("quotes", 'a,b\n"x,y",1\n"say ""hi""",2\n"two\nlines",3\n')
csv("CRLF", "a,b\r\n1,x\r\n2,y\r\n")
csv("no final newline", "a,b\n1,x\n2,y")
csv("byte order mark", b"\xef\xbb\xbfa,b\n1,2\n")
csv("unicode", "é,b\n日本,1\n👍,2\n")
csv("int then float", "a\n1\n2.5\n")
csv("int then text", "a\n1\nx\n")
csv("special floats", "a\ninf\n-inf\nNaN\n1e5\n.5\n")
csv("float precision", "a\n0.1\n1e-320\n1.7976931348623157e308\n123456789.123456789\n0.30000000000000004\n")
csv("spaces are kept", "a, b\n 1,2\n")
csv("null-like words are text", "a\n1\nNA\nnull\n")
csv("dates stay text", "a\n2024-01-01\n")
csv("all null column", "a,b\n,1\n,2\n")
csv("header only", "a,b\n")
csv("short row", "a,b,c\n1,2,3\n4,5\n")
csv("duplicate header", "a,a\n1,2\n")
csv("no header", "1,x\n2,y\n", has_header=False)
csv("separator", "a;b\n1;x,y\n", separator=";")
csv("null_values", "a\n1\nNA\n", null_values="NA")
csv("largest ints", f"a\n{2**63 - 1}\n{-(2**63)}\n")
csv("many rows", "a,b\n" + "".join(f"{i},word {i % 7}\n" for i in range(50_000)))
csv("projection and filter", "a,b,c\n" + "".join(f"{i},{i % 3},x\n" for i in range(5000)),
    lambda pl, t: t.filter(pl.col("b") == 1).select("a"))
csv("head", "a\n" + "1\n" * 5000, lambda pl, t: t.head(3))

# What isn't obvious about the format.
csv("blank lines", "\n\na,b\n\n1,2\n\n3,4\n\n")
csv("blank lines, CRLF", "a,b\r\n\r\n1,2\r\n")
csv("blank lines, one column", "a\n1\n\n2\n")
csv("blank lines, no header", "\n1,2\n", has_header=False)
csv("mixed line ends", "a,b\r\n1,x\n3,y\r\n")
csv("a carriage return ends the file", "a,b\n1,2\r")
csv("CRLF in quotes", 'a,b\r\n"x\r\ny",1\r\n')
csv("quoted header", '"a b","e,f","two\nlines"\n1,2,3\n')
csv("byte order mark before a quote", b'\xef\xbb\xbf"a",b\n1,2\n')
csv("header without rows or a newline", "a,b")
csv("empty names", ",,\n1,2,3\n")
csv("trailing separator", "a,b,\n1,2,3\n")
csv("short first row", "a,b,c\n1,2\n1,2,3\n")
csv("rows of growing length, no header", "1\n1,2\n", has_header=False)
csv("three times the same name", "a,a,a\n1,2,3\n")
csv("quotes inside a plain value", 'a,b\n5"6",1\n "x",2\n')
csv("only quotes", 'a,b\n"""",1\n"""x""",2\n"""""",3\n')
csv("tabs", "a\tb\n1\t2\n", separator="\t")
csv("zero bytes", b"a,b\n\x00,1\n")
csv("several null_values", 'a,b,c\nNA,-,"NA"\n1,x,y\n,"",-\n', null_values=["NA", "-"])
csv("null_values that are numbers", "a\n1\n2\n", null_values="1")
csv("null_values leave the header alone", "NA,b\n1,2\n", null_values="NA")
csv("empty null_value", 'a,b\nx,1\n"",2\n', null_values="")
csv("types of numbers", "a,b,c,d,e,f,g\n1.,.5,1e5,+1.5,-.5,1E-5,1e+5\n")
csv("types of what is almost a number", "a,b,c,d,e,f,g,h,i,j\n+1,1.e5,5e,1e5.5,--1,-,1_000,0x10,1 , 1\n")
csv("types of special floats", "a,b,c,d,e,f,g,h\ninf,+inf,-inf,-NaN,nan,Infinity,INF,infinity\n")
csv("types of Booleans", "a,b,c,d,e\ntrue,True,TRUE,tRue,true \nfalse,False,FALSE,false,false\n")
csv("types in quotes", 'a,b,c\n"1","1.5","true"\n2,2.5,false\n')
csv("mixed types", "a,b,c\n1,true,1.5\ntrue,1.5,2\n")
csv("huge number beside a float", f"a\n{2**64}\n1.5\n")
csv("zeros", "a,b,c\n0,-0,00.5\n")
# Once the type is known, more is taken for a value of it.
for kind, first, later in [
    ("Int64", "1", ["+1", " 1", '"5"', '""', str(2**63 - 1), str(-(2**63)), "123456789", "12345678", "-12345678"]),
    ("Float64", "1.5", ["+1", " 1.5", "nan", "Infinity", "INF", "-inf", "1e400", "1.e5", "-NaN", '"1.5"', '""', "9" * 23, "7"]),
    ("Boolean", "true", ["tRue", "FALSE", '"true"', '""']),
]:
    csv(f"later values of {kind}", "a,z\n" + f"{first},1\n" * 200 + "".join(f"{v},1\n" for v in later))
case("csv/a type that the first rows don't show", lambda pl, f: pl.scan_csv(text("a\n" + "1\n" * 30_000 + "x\n" * 30_000)), tables={},
     polars_raises=("ComputeError",), diverges="csv-samples", expect=exactly(a=["1"] * 30_000 + ["x"] * 30_000))
csv("leading zeros", "a,b,c\n01234,-01,01\n1,1,1.5\n", diverges="csv-leading-zeros",
    expect=exactly(a=["01234", "1"], b=["-01", "1"], c=["01", "1.5"]))
csv("doubled quotes in a name", '"c""d"\n1\n', diverges="csv-quotes-in-names", expect=exactly(**{'c"d': [1]}))
csv("carriage return within a line", "a,b\n1\r,2\n", diverges="csv-carriage-returns", expect=exactly(a=["1\r"], b=[2]))

for name, values, expected in [
    ("fit UInt64", [1, 2**63, 2**64 - 1], pa.array([1, 2**63, 2**64 - 1], pa.uint64())),
    ("too large", [1, 2**64], ["1", str(2**64)]),
    ("too small", [MIN - 1], [str(MIN - 1)]),
    ("negative beside UInt64", [-1, 2**63], ["-1", str(2**63)]),
]:
    content = "a\n" + "".join(f"{v}\n" for v in values)
    case(f"csv/big integers, {name}", lambda pl, f, c=content: pl.scan_csv(text(c)), diverges="csv-big-integers", expect=exactly(a=expected))

BAD_ROW = "a,b\n" + "1,x\n" * 200 + "oops,x\n"
error("csv/value of the wrong type", lambda pl, f: pl.scan_csv(text(BAD_ROW)), "ParseError", ".csv", "202", '"a"', "oops",
      at="collect", polars="ComputeError")
error("csv/long row", lambda pl, f: pl.scan_csv(text("a,b\n" + "1,2\n" * 200 + "1,2,3\n")), "ParseError", ".csv", "202",
      at="collect", polars="ComputeError")
def csv_error(name, content, *says, at="collect", read={}, **options):
    error(f"csv/{name}", lambda pl, f: pl.scan_csv(text(content), **read), "ParseError", ".csv", *says, at=at, **options)


ONES = "a,b\n" + "1,x\n" * 200
csv_error("leading zeros after the samples", ONES + "007,x\n", "row 202", '"a"', "007", diverges="csv-leading-zeros")
csv_error("a carriage return between a quoted value and the next", 'a,b\n1,x\n"x"\r,2\n', "row 3", "quote", diverges="csv-misplaced-quotes")
csv_error("text after a quoted value", 'a,b\n1,x\n"x"y"z",2\n', "row 3", "quote", diverges="csv-misplaced-quotes")
csv_error("quotes that hide a newline", 'a,b\n5" pipe,1\nq,2\n6" pipe,3\n', "row 2", "quote", polars="ComputeError")
csv_error("quote never closed", 'a,b\nx,1\n"y', "row 3", "quote", polars="ComputeError")
csv_error("text that isn't UTF-8", b"a,b\nx,1\n\xff,1\n", "row 3", '"a"', "UTF-8", polars="ComputeError")
csv_error("number too large for the type", ONES + f"{2**63},x\n", "row 202", '"a"', str(2**63), polars="ComputeError")
for name, content in {"only newlines": "\n\n", "only a byte order mark": b"\xef\xbb\xbf"}.items():
    csv_error(name, content, "empty", at="call", polars="NoDataError")
error("csv/empty file", lambda pl, f: pl.scan_csv(text("")), "ParseError", ".csv", polars="NoDataError")


def typed(name, content, types, **case_options):
    """A case for `schema_overrides`. `types` are the names of types, since each library has its own."""
    case(f"csv/overrides, {name}", lambda pl, f: pl.scan_csv(text(content), schema_overrides={
        c: pl.Datetime("us", "UTC") if t == "UTC" else getattr(pl, t) for c, t in types.items()}), tables={}, **case_options)


typed("integers", "a,b,c,d,e,f,g,h\n127,32767,2147483647,9223372036854775807,255,65535,4294967295,18446744073709551615\n-128,-32768,-2147483648,+5, 7,0,+1,\"3\"\n,,,,\"\",,,\n",
      dict(zip("abcdefgh", ["Int8", "Int16", "Int32", "Int64", "UInt8", "UInt16", "UInt32", "UInt64"])))
typed("floats", "a,b\n1,0.1\n-inf,1e39\nNaN,16777217\n 1.5,+2\n.5,1.\n,\n", {"a": "Float64", "b": "Float32"})
typed("Booleans", "a\ntrue\nFALSE\n\"True\"\n\"\"\n", {"a": "Boolean"})
typed("text stays as it is", "a,b\n007,1.50\n1e5,TRUE\n", {"a": "String", "b": "String"})
typed("dates and times", "d,t,u\n2024-01-02,2024-01-02 03:04:05,2024-01-02 03:04:05+00:00\n1969-12-31,2024-01-02T03:04,2024-01-02T03:04:05Z\n"
      "2000-02-29,2024-01-02,2024-01-02 03:04:05.123456789+02:00\n,2024-01-02 03:04:05.5,\n", {"d": "Date", "t": "Datetime", "u": "UTC"})
typed("only some columns", "a,b,c\n1,2,x\n", {"b": "Float64"})
for name, ty, value in [("leading zeros", "Int64", "007"), ("leading zeros of a float", "Float64", "007")]:
    error(f"csv/overrides, {name}", lambda pl, f, t=ty, v=value: pl.scan_csv(text(f"a\n{v}\n"), schema_overrides={"a": getattr(pl, t)}),
          "ParseError", ".csv", "row 2", value, at="collect", diverges="csv-leading-zeros")
for name, ty, value in [("a short date", "Date", "2024-1-2"), ("a date by the day", "Date", "02-01-2024"), ("a date with slashes", "Date", "2024/01/02"),
                        ("a space before a date", "Date", " 2024-01-02"), ("a leap second", "Datetime", "2024-01-02 03:04:60"),
                        ("an offset without a zone", "Datetime", "2024-01-02 03:04:05+02:00")]:
    error(f"csv/overrides, {name}", lambda pl, f, t=ty, v=value: pl.scan_csv(text(f"a\n{v}\n"), schema_overrides={"a": getattr(pl, t)}),
          "ParseError", ".csv", "row 2", value, at="collect", diverges="csv-dates-are-iso")
error("csv/overrides, no offset in UTC", lambda pl, f: pl.scan_csv(text("a\n2024-01-02 03:04:05\n"), schema_overrides={"a": pl.Datetime("us", "UTC")}),
      "ParseError", ".csv", "row 2", "offset", at="collect", diverges="csv-dates-are-iso")
for name, ty, value in [("an integer too wide", "Int8", "128"), ("a negative unsigned", "UInt8", "-1"), ("a word for a number", "Float64", "N/A")]:
    error(f"csv/overrides, {name}", lambda pl, f, t=ty, v=value: pl.scan_csv(text(f"a\n{v}\n"), schema_overrides={"a": getattr(pl, t)}),
          "ParseError", ".csv", "row 2", value, at="collect", polars="ComputeError")
error("csv/overrides, a Duration", lambda pl, f: pl.scan_csv(text("a\n1\n"), schema_overrides={"a": pl.Duration}), "UnsupportedError", '"a"', "Duration",
      polars="ComputeError")
error("csv/overrides, no such column", lambda pl, f: pl.scan_csv(text("a\n1\n"), schema_overrides={"zz": pl.Int64}), "ColumnNotFoundError", '"zz"',
      diverges="overrides-name-columns")


# Other dialects.
csv("another quote", "a,b\n1,'x''y'\n2,'p\nq'\n3,\"z\"\n4,''\n", quote_char="'")
csv("another quote in names", "'a','b,c'\n1,2\n", quote_char="'")
csv("no quotes", 'a,b\n1,5" pipe\n2,"y"\n3,""\n', quote_char=None)
csv("no quotes in names", '"a",b\n1,2\n', quote_char=None)
csv("an empty quote is none", 'a,b\n1,5" pipe\n', quote_char="")
csv("no quotes, null_values", 'a\n"NA"\nNA\n', quote_char=None, null_values="NA")
csv("a quote as the separator", 'a"b\n1"2\n', separator='"', quote_char=None)
csv("no quotes, many rows", "a,b\n" + "".join(f'{i},{i % 9}" x\n' for i in range(50_000)), quote_char=None)
TITLE = "Report\nGenerated today\n\na,b\n1,x\n2,y\n"
for rows in (3, 4, 5):
    csv(f"skip_rows of {rows}", TITLE, skip_rows=rows)
csv("skip_rows over a quoted text of two lines", '"ti\ntle",z\na,b\n1,x\n', skip_rows=1)
csv("skip_rows, inch marks in the title", 'Sizes 12" to 14"\n12" pipes\n5" pipes\nid,part\n1,a\n2,b\n', skip_rows=3, diverges="csv-skipped-quotes",
    expect=exactly(id=[1, 2], part=["a", "b"]))
csv("skip_rows, CRLF", "T\r\nU\r\na,b\r\n1,x\r\n", skip_rows=2)
csv("skip_rows after a byte order mark", b"\xef\xbb\xbfT\na,b\n1,x\n", skip_rows=1)
csv("skip_rows past blank lines", "\n\nT\na,b\n1,x\n", skip_rows=1)
csv("skip_rows without a header counts blank lines", "\n\nT\n1,x\n", skip_rows=1, has_header=False)
csv("skip_rows up to the header", "T\na,b\n", skip_rows=1)
csv("skip_rows before a blank header", "T\n\n1\n", skip_rows=1)
for name, content in {"more than there are": "a,b\n1,x\n", "all": "a\nb\n"}.items():
    csv_error(f"skip_rows of {name}", content, "nothing left", "skip_rows=9", at="call", polars="NoDataError", read={"skip_rows": 9})
csv_error("a row after skipped ones", "T\nU\na,b\n1,x\n2,y,z\n", "row 5", "truncate_ragged_lines", polars="ComputeError", read={"skip_rows": 2})
csv("truncated rows", "a,b\n1,x,y,z\n2,y\n3\n", truncate_ragged_lines=True)
csv("truncated trailing separator", "a,b\n1,x,\n2,y,\n", truncate_ragged_lines=True)
csv("truncated, a dropped text of two lines", 'a,b\n1,x,"p\nq,r"\n2,y\n', truncate_ragged_lines=True)
csv("truncated, CRLF", "a,b\r\n1,x,z\r\n2,y\r\n", truncate_ragged_lines=True)
csv("truncated, no header", "1,x\n2,y,z\n", truncate_ragged_lines=True, has_header=False)
csv("truncated to one column", "a\n1,2,3\n4\n", truncate_ragged_lines=True)
csv("truncated after the samples", "a,b\n" + "1,x\n" * 30_000 + "2,y,z\n" + "3,w\n" * 30_000, truncate_ragged_lines=True)
csv("truncated, a late short and long row", "a,b,c\n" + "1,x,2\n" * 20_000 + "2,y\n3,z,4,5\n" + "1,x,2\n" * 20_000, truncate_ragged_lines=True)
csv_error("a quote in a dropped field hides rows", 'a,b\n1,x,5" p\n2,y\n3,z,6" x\n', "row 2", "quote", diverges="csv-dropped-quotes",
          read={"truncate_ragged_lines": True})
DECIMALS = "a;b\n1,5;x\n-,5;y\n5,;z\n+1,5;w\n\"2,5E-3\";v\nNaN;u\ninf;t\n7;s\n;r\n"
csv("decimal commas", DECIMALS, separator=";", decimal_comma=True)
csv("decimal commas in quotes", 'a,b\n"1,5",x\n', decimal_comma=True)
csv("what isn't a decimal comma", "a;b;c;d;e\n1.5;1.234,5;1,5,5; 1,5;1.\n2,5;1,0;1;2;3\n", separator=";", decimal_comma=True)
csv("decimal commas in a late row", "a;b\n" + "1;x\n" * 90 + "2,5;y\n", separator=";", decimal_comma=True)
for ty in ("Float64", "Float32"):
    case(f"csv/decimal commas, {ty} given", lambda pl, f, ty=ty: pl.scan_csv(text("a\n 1,5\n+2,5\n3\n\"\"\n"), decimal_comma=True, separator=";",
                                                                     schema_overrides={"a": getattr(pl, ty)}), tables={})
    case(f"csv/decimal commas, a dot, {ty} given", lambda pl, f, ty=ty: pl.scan_csv(text("a\n1.234\n"), decimal_comma=True,
                                                                            schema_overrides={"a": getattr(pl, ty)}), tables={},
         raises=Raises("ParseError", ("row 2", "no dots"), "collect"), diverges="csv-decimal-dots")
error("csv/leading zeros with a decimal comma", lambda pl, f: pl.scan_csv(text("a\n007\n"), decimal_comma=True, schema_overrides={"a": pl.Int64}),
      "ParseError", ".csv", "row 2", "007", at="collect", diverges="csv-leading-zeros")
for encoding, content in {"cp1252": "a,né\n1,“x”\n".encode("cp1252"), "latin-1": "a,né\n1,x\n".encode("latin-1"),
                          "utf-16": "a,né\n1,x\n".encode("utf-16"), "utf-16-be": "a,né\n1,x\n".encode("utf-16-be"),
                          "utf-8": "a,né\n1,x\n".encode("utf-8-sig")}.items():
    # Only read_csv of Polars takes the codecs of Python.
    case(f"csv/encoding {encoding}", lambda pl, f, c=content, e=encoding: pl.read_csv(text(c), encoding=e).lazy(), tables={})
csv("utf8-lossy", b"a,n\xe9\n1,\xff\xfex\n2,\xc3\n", encoding="utf8-lossy")

# What platelet doesn't take for a table. Polars decompresses the first two, and refuses the others.
def zstd(data):
    out = pa.BufferOutputStream()
    with pa.CompressedOutputStream(out, "zstd") as stream:
        stream.write(data)
    return out.getvalue().to_pybytes()


for name, content, says, polars_says in [
    ("gzip", gzip.compress(b"a,b\n1,x\n", mtime=0), "gzip.open", ()), ("zstd", zstd(b"a,b\n1,x\n"), "zstd", ()),
    ("xz", lzma.compress(b"a\n1\n"), "lzma.open", "ComputeError"),
]:
    csv_error(name, content, says, at="call", diverges="csv-compressed", polars=polars_says)
csv_error("a name that isn't UTF-8", "a,né\n1,x\n".encode("latin-1"), "row 1", "column 2", 'encoding="cp1252"', at="call", diverges="csv-not-text")
csv_error("lines that end in a carriage return", "a,b\r1,x\r2,y\r", "carriage return", at="call", diverges="csv-cr-line-ends")
csv_error("a hint for text from Excel", b"a,b\n1,\x93x\x94\n", 'encoding="cp1252"', polars="ComputeError")
csv_error("a hint for a late value", ONES + "N/A,x\n", "schema_overrides", "null_values", "`N/A`", polars="ComputeError")
error("csv/a quote that separates", lambda pl, f: pl.scan_csv(text("a,b\n1,2\n"), quote_char=","), "ValueError", "separator", diverges="csv-quote-char")


# --- JSON ------------------------------------------------------------------------------------------


def json_case(name, rows, query=lambda pl, t: t, types=None, **case_options):
    """A case for objects, as a file of lines and as an array, which Polars can only read at once. `types` are names of types for `schema_overrides`."""
    given = lambda pl: {c: getattr(pl, t) for c, t in (types or {}).items()} or None
    case(f"json/lines, {name}", lambda pl, f: query(pl, pl.scan_ndjson(text("".join(r + "\n" for r in rows)), schema_overrides=given(pl))), tables={}, **case_options)
    case(f"json/array, {name}", lambda pl, f: query(pl, pl.read_json(text(f"[{','.join(rows)}]"), schema_overrides=given(pl)).lazy()), tables={}, **case_options)


json_case("types", ['{"a":1,"b":"x","c":true,"d":1.5}', '{"a":null,"b":"2024-01-02","c":false,"d":1e3}'])
json_case("keys in any order, or missing", ['{"b":1,"a":2}', '{"c":3}', '{}', '{ "a" : 4 , "b" : 5 }'])
json_case("escapes", [r'{"a\u0062":"a\n\"\u00e9\ud83d\ude00\\/"}', '{"ab":"日本"}'])
json_case("the first of two keys", ['{"a":1,"a":2}', '{"a":3}'])
json_case("objects without keys", ["{}", "{}"], lambda pl, t: t.select(pl.len().cast(pl.Int64)))
json_case("overrides", ['{"a":1,"d":"2024-01-02","t":"2024-01-02T03:04:05"}', '{"a":null,"d":null,"t":null}'], types={"a": "Float64", "d": "Date", "t": "Datetime"})
MANY = ['{"k":%d,"x":%s,"s":"%s"}' % (i % 7, "null" if i % 11 == 0 else i / 4, f"text {i % 20}") for i in range(3000)]
json_case("filter and group_by", MANY, lambda pl, t: t.filter(pl.col("x") > 3).group_by("s").agg(pl.col("x").sum(), pl.col("k").max()).sort("s"))
json_case("head", MANY, lambda pl, t: t.head(10))
case("json/one object", lambda pl, f: pl.read_json(text('{"a":1,"b":"x"}')).lazy(), tables={})
case("json/lines, blank and with carriage returns", lambda pl, f: pl.scan_ndjson(text('{"a":1}\r\n\r\n{"a":2}')), tables={})

json_case("nested values", ['{"a":{ "x" : 1 },"l":[1, 2]}', '{"a":null,"l":[]}'], diverges="json-nested-is-text",
          expect=exactly(a=['{ "x" : 1 }', None], l=["[1, 2]", "[]"]))
json_case("text among numbers", ['{"a":"x"}', '{"a":1.50}', '{"a":true}'], diverges="json-mixed-is-text", expect=exactly(a=["x", "1.50", "true"]))
case("json/lines, a Boolean beside a number", lambda pl, f: pl.scan_ndjson(text('{"a":true}\n{"a":1}\n')), tables={},
     polars_raises=("ComputeError",), diverges="json-mixed-is-text", expect=exactly(a=["true", "1"]))
case("json/array, a Boolean beside a number", lambda pl, f: pl.read_json(text('[{"a":true},{"a":1}]')).lazy(), tables={},
     diverges="json-mixed-is-text", expect=exactly(a=["true", "1"]))
# The type is asked for, since a column of Polars' type Null is more than `compare` can look at.
case("json/lines, only nulls", lambda pl, f: str(pl.scan_ndjson(text('{"a":null}\n')).collect().schema["a"]), tables={},
     diverges="json-null-columns", expect=lambda _: "String")
for name, value, expected in [("beyond Int64", 2**64 - 1, pa.array([1, 2**64 - 1], pa.uint64())), ("beyond 64 bits", 2**64, ["1", str(2**64)])]:
    json_case(f"a whole number {name}", ['{"a":1}', '{"a":%d}' % value], diverges="json-big-integers", expect=exactly(a=expected))
case("json/lines, a byte order mark", lambda pl, f: pl.scan_ndjson(text(b'\xef\xbb\xbf{"a":1}\n')), tables={},
     polars_raises=("ComputeError",), diverges="json-byte-order-mark", expect=exactly(a=[1]))
json_case("an override that no row has", ['{"a":1}'], types={"z": "Int64"}, polars_raises=("SchemaFieldNotFoundError",),
          diverges="json-overrides-add-columns", expect=exactly(a=[1], z=pa.array([None], pa.int64())))
error("json/lines, a key after the first rows", lambda pl, f: pl.scan_ndjson(text('{"a":1}\n' * 60_000 + '{"a":2,"b":3}\n' + '{"a":1}\n' * 60_000)), "ParseError",
      "line 60001", '"b"', at="collect", diverges="json-late-keys")
case("json/lines, text after numbers", lambda pl, f: pl.scan_ndjson(text('{"a":1}\n' * 200 + '{"a":"x"}\n')), tables={},
     polars_raises=("ComputeError",), diverges="json-mixed-is-text", expect=exactly(a=["1"] * 200 + ["x"]))
error("json/lines, a value of the wrong type", lambda pl, f: pl.scan_ndjson(text('{"a":1}\n' * 200 + '{"a":"x"}\n'), schema_overrides={"a": pl.Int64}),
      "ParseError", "line 201", '"a"', at="collect", polars="ComputeError")
error("json/lines, not a value", lambda pl, f: pl.scan_ndjson(text('{"a":1}\n{"a":oops}\n')), "ParseError", "line 2", "oops", polars="ComputeError")
error("json/array, not a value", lambda pl, f: pl.read_json(text('[{"a":1},{"a":oops}]')).lazy(), "ParseError", "object 2", "oops",
      polars="ComputeError", polars_at="call")


def write_csv(pl, f):
    f.t.select("id", "k", "s", "b", "d", "f", "y", "f32", "u8").collect().write_csv(f.tmp / "out.csv")
    return (f.tmp / "out.csv").read_text()


case("csv/write", write_csv, shapes=FEW_SHAPES)
case("csv/write quotes", write_quotes := lambda pl, f: (
    f.t.collect().write_csv(f.tmp / "out.csv"), (f.tmp / "out.csv").read_text())[1],
    tables={"t": {'odd "name"': ["a,b", 'say "hi"', "two\nlines", "", None, " x "]}})
