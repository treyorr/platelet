"""Frames from files and from other libraries."""

from __future__ import annotations

from codecs import getincrementaldecoder, lookup
from errno import ENOENT
from io import BytesIO, TextIOWrapper
from os import PathLike, fsdecode, sep
from os.path import exists, isdir

from . import _engine, _plan
from ._args import a_flag, a_length, a_separator, a_text, an_int, flat, refuse
from ._errors import ParseError, UnsupportedError
from ._frame import DataFrame, from_capsule, path_of
from ._types import DataType, UInt8, encode_schema

TYPE_CHECKING = False
if TYPE_CHECKING:
    from typing import IO, Any, Iterable, Mapping, Sequence, Union

    Source = Union[str, PathLike[str], bytes, bytearray, memoryview, IO[bytes], IO[str]]


def _files(name, source, hive=False, hive_schema=None, encoding=None):
    """The nodes of the files that a source names, their paths, the frames that hold those in memory, and whether folders count. Files in an
    `encoding` are read now, and held as UTF-8."""
    files, paths, holds = [], [], []
    sources = source if isinstance(source, (list, tuple)) else (source,)
    for one in sources:
        if isinstance(one, (str, PathLike)):
            found, start = _paths(name, one)
            hive = hive or hive is None and (hive_schema is not None or start > 0 and len(sources) == 1)
            if encoding is None:
                files += map(_plan.constant, found)
                paths += [(path, start) for path in found]
            else:
                for path in found:
                    with open(fsdecode(path), "rb") as file:
                        holds.append(_held(_decoded(file.read, encoding, file.name)))
                    files.append(_plan.call("named", [_plan.constant(holds[-1].handle), _plan.constant(path)]))
                    paths.append((None, 0))
        else:
            what = "the file in memory" if len(sources) == 1 else f"file {len(files) + 1} (in memory)"
            holds.append(_in_memory(name, one, encoding, what))
            files.append(_plan.constant(holds[-1].handle))
            paths.append((None, 0))
    if not files:
        raise ValueError(f"{name} got an empty list of files")
    return files, paths, holds, hive


def _scan(name, source, union=False, hive=False, hive_schema=None):
    """The schema goes along, so that `collect` notices when the files aren't the same any more. `hive` is None if folders count only below a
    single one that is the whole source."""
    files, paths, holds, hive = _files(name, source, hive, hive_schema)
    options = [True] if union else []
    if hive and (hive_schema is not None or any(path and b"=" in path[start:] for path, start in paths)):
        from . import _hive

        columns, types = _hive.partitions(paths, hive_schema)
        if columns:
            # The other files are only looked at when they are read, and those that a filter leaves out never. But a union has columns of all.
            schema, told = _hive.frame(paths, columns, types, _engine.scan(_plan.call(name, files if union else files[:1], [*options, *columns])))
            return DataFrame._make((_plan.call(name, files, [*options, schema, told.handle]),), schema, None, (*holds, told))
    schema = _engine.scan(_plan.call(name, files, options))
    return DataFrame._make((_plan.call(name, files, [*options, schema]),), schema, None, tuple(holds))


def _csv(files, holds, options, union, judged={}, mark=""):
    """A frame over CSV files that are found. `options` are from `_csv_args`. `judged` and `mark` are for contracts: a value of one of these columns
    that isn't of its type in the overrides is null, and column `{mark}t{k}` has the text of the k-th of them."""
    node = _csv_node(options, union, judged, mark)
    schema = _engine.scan(_plan.call("scan_csv", files, node))
    return DataFrame._make((_plan.call("scan_csv", files, [*node, schema]),), schema, None, holds, (files, options, union))


def _csv_node(options, union=False, judged={}, mark=""):
    """The options of a `scan_csv` node."""
    return [options["separator"], options["has_header"], encode_schema(options["overrides"]), encode_schema(judged), mark, options["quote"],
            options["skip_rows"], options["decimal_comma"], options["truncate"], *([True] if union else []), *options["nulls"]]


def _csv_args(separator=",", has_header=True, null_values=None, schema_overrides=None, quote_char='"', skip_rows=0, decimal_comma=False,
              truncate_ragged_lines=False, encoding="utf8"):
    """The options of `scan_csv`, checked. A quote of "" is none, and an encoding of None is UTF-8 as it is."""
    nulls = [] if null_values is None else [a_text("null_values", v) for v in flat([null_values])]
    quote = "" if quote_char is None else a_text("quote_char", quote_char, "a character or None")
    if len(quote.encode()) > 1 or quote and quote in "\r\n":
        raise ValueError(f"quote_char must be one ASCII character other than a line end, or None, not {quote!r}")
    return {
        "separator": a_separator(separator, quote), "has_header": a_flag("has_header", has_header), "nulls": nulls,
        "overrides": _overrides(schema_overrides), "quote": quote,
        "skip_rows": min(a_length("skip_rows", skip_rows), 2**62),  # more than any file has, and as large as a plan can say
        "decimal_comma": a_flag("decimal_comma", decimal_comma),
        "truncate": truncate_ragged_lines is not None and a_flag("truncate_ragged_lines", truncate_ragged_lines),
        "encoding": _encoding(encoding),
    }


def _encoding(given):
    """None for UTF-8, which the engine reads as it is, or the codec that Python decodes with first."""
    if a_text("encoding", given) == "utf8-lossy":
        return given
    try:
        name = lookup(given).name
        TextIOWrapper(BytesIO(), encoding=given)  # refuses codecs such as base64, which aren't for text
    except LookupError:
        raise ValueError(f"encoding must be 'utf8', 'utf8-lossy' or a text encoding of Python such as 'cp1252', not {given!r}") from None
    return None if name == "utf-8" else name


def _json_node(schema_overrides=None, infer_schema_length=100):
    """The options of a `scan_ndjson` or `scan_json` node, checked."""
    rows = infer_schema_length
    if rows is not None:
        if isinstance(rows, bool):
            raise refuse("infer_schema_length", "a whole number or None", rows)
        if (rows := an_int("infer_schema_length", rows)) < 1:
            raise ValueError(f"infer_schema_length must be at least 1, or None for every row, not {rows}")
        rows = min(rows, 2**62)  # more than any file has, and as large as a plan can say
    return [rows, encode_schema(_overrides(schema_overrides))]


def _json(name, source, schema_overrides, infer_schema_length):
    """A frame over NDJSON or JSON files, which `name` says."""
    options = _json_node(schema_overrides, infer_schema_length)
    files, _, holds, _ = _files(name, source)
    schema = _engine.scan(_plan.call(name, files, options))
    return DataFrame._make((_plan.call(name, files, [*options, schema]),), schema, None, tuple(holds))


def slashed(path: bytes) -> bytes:
    """With `/` between the names, which Windows takes beside its own `\\`. That one sorts after digits and capitals and `/` before them, so files are
    sorted by this, and rows come in the order of Unix everywhere."""
    return path.replace(sep.encode(), b"/")


def _paths(name, source):
    """The files that a path names, and if that is a folder, where in their paths what is below it begins."""
    path = path_of(name, source)
    if b"://" in path:
        raise UnsupportedError(f"{name} reads files of this machine, not {fsdecode(path)!r}\n  fetch the file first, and pass its bytes")
    if name == "scan_parquet" and isdir(path):
        from ._hive import files_in

        if not (found := files_in(path)):
            raise FileNotFoundError(ENOENT, "No files in the folder", fsdecode(path))
        return found, len(path)
    if not any(c in path for c in b"*?[") or exists(path):
        return [path], 0
    from glob import glob

    found = sorted((p for p in glob(path, recursive=True) if not isdir(p)), key=slashed)
    if not found:
        raise FileNotFoundError(ENOENT, "No file matches", fsdecode(path))
    return found, 0


# How compressed files begin, which are left as they are for the engine to say what they are. And how UTF-16 and UTF-32 do.
_PACKED = (b"\x1f\x8b", b"\x28\xb5\x2f\xfd", b"\xfd7zXZ\x00", b"PK\x03\x04")
_WIDE = (b"\xff\xfe", b"\xfe\xff", b"\x00\x00\xfe\xff")
_PIECE = 1 << 20


def _decoded(read, encoding, what):
    """The bytes of a file in `encoding`, as UTF-8. It is read and decoded in pieces, so that only the result is held."""
    lossy = encoding == "utf8-lossy"
    piece = read(_PIECE)
    if piece.startswith(_PACKED) or piece[:3] == b"BZh" and piece[4:10] == b"1AY&SY" or lossy and piece.startswith(_WIDE):
        return piece + read()
    decoder = getincrementaldecoder("utf-8" if lossy else encoding)("replace" if lossy else "strict")
    out, done = BytesIO(), 0
    try:
        while piece:
            held = len(decoder.getstate()[0])
            out.write(decoder.decode(piece).encode())
            done += len(piece)
            piece = read(_PIECE)
        held = len(decoder.getstate()[0])
        out.write(decoder.decode(b"", True).encode())
    except UnicodeError as e:
        at = f" at byte {done - held + e.start}" if isinstance(e, UnicodeDecodeError) else ""
        raise ParseError(f"{what} is not {encoding}: {getattr(e, 'reason', e)}{at}") from None
    return out.getvalue()


def _held(data):
    """A frame of one column that has these bytes."""
    return _engine.from_lists(encode_schema({"": UInt8}), [data], len(data))


def _in_memory(name, source, encoding=None, what=""):
    """A frame of one column that has the bytes of a file."""
    if hasattr(source, "read"):
        source = source.read()
        if isinstance(source, str):
            if name == "scan_parquet":
                raise TypeError(f"{name} got a file that is open as text; open it with mode 'rb'")
            source = source.encode()
            encoding = None  # Python has decoded it
    if isinstance(source, (bytearray, memoryview)):
        source = bytes(source)
    if not isinstance(source, bytes):
        raise refuse(name, "a path, the bytes of a file, an open file, or a list of these", source)
    return _held(source if encoding is None else _decoded(BytesIO(source).read, encoding, what))


def scan_parquet(source: Source | Sequence[Source], *, hive_partitioning: bool | None = None,
                 hive_schema: Mapping[str, DataType] | None = None, union_by_name: bool = False) -> DataFrame:
    """A frame over Parquet files. Only their footers are read until the query runs.

    `source` is a path, which may have the wildcards `*`, `?`, `[..]` and `**`, a folder, the bytes of a file, an open file, or a list of these.
    Many files are read as if they were one, in the order of the list, or of their names for a folder or a path with wildcards. They must have
    the same columns, unless `union_by_name` is given. A folder holds only `.parquet` files; other names are a `ParseError`. Names that begin with `_` or `.`
    are skipped.

    `hive_partitioning` makes columns of folders such as `year=2026`, and a filter on them leaves out files without opening them. By default that is done if
    the source is a folder. Then only the footer of the first file is read until the query runs. `hive_schema` gives types that aren't to be inferred:
    `{"zip": pl.String}`.

    `union_by_name` reads files whose columns differ: those of the first file, then what further files add. A file without a column gives null for it, and
    numbers of several types get one that holds them all, as in `concat`. Types that none holds are a `ParseError`; `schema_diff` lists them. All
    footers are read at once, also below folders.
    """
    union = a_flag("union_by_name", union_by_name)
    hive = None if hive_partitioning is None else a_flag("hive_partitioning", hive_partitioning)
    if hive is False and hive_schema is not None:
        raise ValueError("hive_schema means nothing with hive_partitioning=False")
    return _scan("scan_parquet", source, union, hive, hive_schema)


def scan_csv(source: Source | Sequence[Source], *, separator: str = ",", has_header: bool = True,
             null_values: str | Iterable[str] | None = None, schema_overrides: Mapping[str, DataType] | None = None, quote_char: str | None = '"',
             skip_rows: int = 0, decimal_comma: bool = False, truncate_ragged_lines: bool = False, encoding: str = "utf8",
             union_by_name: bool = False) -> DataFrame:
    """A frame over CSV files. Only samples are read, to infer the types, until the query runs. `source` is as for `scan_parquet`.

    `schema_overrides` gives columns types that aren't to be inferred: `{"zip": pl.String, "price": pl.Float64}`. All types but `Duration` can be
    read, dates and times as `write_csv` writes them: `2024-01-02` and `2024-01-02 03:04:05.000000`. A value that isn't of its column's type is a `ParseError`.

    For files that are written differently: `quote_char` is another ASCII character that goes around values, or None if quotes are text like any other,
    as in `5" pipe`. `skip_rows` leaves out that many lines at the start, such as the title of a report, before the header. `decimal_comma` reads `1,5`
    as a number. `truncate_ragged_lines` drops the fields of a row beyond the columns, which are an error otherwise.

    `encoding` is `"utf8"`, `"utf8-lossy"`, which reads bad bytes as `U+FFFD`, or any text encoding of Python, such as `"cp1252"` for files from Excel
    on Windows or `"utf-16"`. But for `"utf8"`, each file is read and decoded as a whole when it is scanned, and held in memory. Compressed files
    aren't read: pass an open one, `scan_csv(gzip.open(path))`.

    Many files must have the same columns, unless `union_by_name` is given: a column that some file has and others don't is null in those. Without a header,
    the columns go by their places.
    """
    options = _csv_args(separator, has_header, null_values, schema_overrides, quote_char, skip_rows, decimal_comma, truncate_ragged_lines, encoding)
    union = a_flag("union_by_name", union_by_name)
    files, _, holds, _ = _files("scan_csv", source, encoding=options["encoding"])
    return _csv(files, tuple(holds), options, union)


def scan_ndjson(source: Source | Sequence[Source], *, schema_overrides: Mapping[str, DataType] | None = None,
                infer_schema_length: int | None = 100) -> DataFrame:
    """A frame over NDJSON files: one object on each line. Only samples are read, to find the columns and their types, until the query runs.

    `source` is as for `scan_parquet`, but not a folder. Each key of the objects is a column, in the order in which keys first appear; a row without it is null
    there. True and false are `Boolean`, whole numbers `Int64` or `UInt64`, numbers with a point or exponent `Float64`, and strings `String`: dates stay text.
    Objects and arrays are `String` with their JSON text, as is a column whose values mix these. Many files are read as one, with the columns of all.

    The samples are the beginning of each file, `infer_schema_length` rows at least, and places further on; `None` looks at every row. A later row with another
    key, or a value that isn't of its column's type, is a `ParseError`. `schema_overrides` gives types that aren't to be inferred, and adds keys that no sample
    shows: `{"zip": pl.String, "note": pl.String}`. All types but `Duration` can be read, dates and times from ISO text. A row, and so a file that is one object,
    may be 256 MiB.
    """
    return _json("scan_ndjson", source, schema_overrides, infer_schema_length)


def scan_json(source: Source | Sequence[Source], *, schema_overrides: Mapping[str, DataType] | None = None,
              infer_schema_length: int | None = 100) -> DataFrame:
    """A frame over JSON files: each one array of objects, or one object, which is one row. Only the beginning is read until the query runs.

    `source`, the columns and their types, `schema_overrides` and `infer_schema_length` are as for `scan_ndjson`; the samples are of the beginning only.
    """
    return _json("scan_json", source, schema_overrides, infer_schema_length)


def _overrides(given):
    """The types of `schema_overrides`, checked."""
    if given is None:
        return {}
    if not hasattr(given, "items"):
        raise refuse("schema_overrides", 'a dict such as {"zip": pl.String}', given, polars=hasattr(type(given), "__iter__"))
    for name, ty in given.items():
        a_text("schema_overrides", name, "names that are text")
        if not isinstance(ty, DataType):
            raise refuse(f'the column "{name}"', "a type such as pl.String", ty, polars=isinstance(ty, type))
    return dict(given)


read_parquet, read_csv = scan_parquet, scan_csv
read_ndjson, read_json = scan_ndjson, scan_json


def from_arrow(data: Any) -> DataFrame:
    """A frame over the memory of anything that speaks Arrow: a table of pyarrow, Polars, pandas or DuckDB."""
    if not hasattr(data, "__arrow_c_stream__") and not hasattr(data, "__arrow_c_array__"):
        raise refuse("from_arrow", "a table with the method __arrow_c_stream__", data)
    return DataFrame._of(from_capsule(data))
