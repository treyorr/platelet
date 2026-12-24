"""Parquet and CSV, in and out. Files are written by pyarrow, by Polars, or as literal text."""

import functools
import operator
from pathlib import Path

import polars
import pyarrow as pa
import pyarrow.parquet as pq

from frames import FEW_SHAPES, SHAPES, shaped
from files import ROOT, text
from harness import case, error, exactly, retyped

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


def csv(name, content, query=lambda pl, t: t, **options):
    case(f"csv/{name}", lambda pl, f: query(pl, pl.scan_csv(text(content), **options)), tables={})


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
csv("leading zeros", "a\n01234\n")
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
error("csv/empty file", lambda pl, f: pl.scan_csv(text("")), "ParseError", ".csv", polars="NoDataError")


def write_csv(pl, f):
    f.t.select("id", "k", "s", "b", "d", "f", "y", "f32", "u8").collect().write_csv(f.tmp / "out.csv")
    return (f.tmp / "out.csv").read_text()


case("csv/write", write_csv, shapes=FEW_SHAPES)
case("csv/write quotes", write_quotes := lambda pl, f: (
    f.t.collect().write_csv(f.tmp / "out.csv"), (f.tmp / "out.csv").read_text())[1],
    tables={"t": {'odd "name"': ["a,b", 'say "hi"', "two\nlines", "", None, " x "]}})
