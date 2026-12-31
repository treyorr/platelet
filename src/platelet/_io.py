"""Frames from files and from other libraries."""

from __future__ import annotations

from errno import ENOENT
from os import PathLike, fsdecode
from os.path import exists, isdir

from . import _engine, _plan
from ._args import a_flag, a_separator, a_text, an_int, flat, refuse
from ._errors import UnsupportedError
from ._frame import DataFrame, from_capsule, path_of
from ._types import DataType, UInt8, encode_schema

TYPE_CHECKING = False
if TYPE_CHECKING:
    from typing import IO, Any, Iterable, Mapping, Sequence, Union

    Source = Union[str, PathLike[str], bytes, bytearray, memoryview, IO[bytes], IO[str]]


def _files(name, source, hive=False, hive_schema=None):
    """The nodes of the files that a source names, their paths, the frames that hold those in memory, and whether folders count."""
    files, paths, holds = [], [], []
    sources = source if isinstance(source, (list, tuple)) else (source,)
    for one in sources:
        if isinstance(one, (str, PathLike)):
            found, start = _paths(name, one)
            hive = hive or hive is None and (hive_schema is not None or start > 0 and len(sources) == 1)
            files += map(_plan.constant, found)
            paths += [(path, start) for path in found]
        else:
            holds.append(_in_memory(name, one))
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


def _csv(files, holds, separator, has_header, nulls, overrides, union, judged={}, mark=""):
    """A frame over CSV files that are found. `judged` and `mark` are for contracts: a value of one of these columns that isn't of its type in
    `overrides` is null, and column `{mark}t{k}` has the text of the k-th of them."""
    options = _csv_node(separator, has_header, nulls, overrides, union, judged, mark)
    schema = _engine.scan(_plan.call("scan_csv", files, options))
    return DataFrame._make((_plan.call("scan_csv", files, [*options, schema]),), schema, None, holds, (files, separator, has_header, nulls, overrides, union))


def _csv_node(separator, has_header, nulls, overrides, union=False, judged={}, mark=""):
    """The options of a `scan_csv` node."""
    return [separator, has_header, encode_schema(overrides), encode_schema(judged), mark, *([True] if union else []), *nulls]


def _csv_args(separator=",", has_header=True, null_values=None, schema_overrides=None):
    """The options of `scan_csv`, checked."""
    nulls = [] if null_values is None else [a_text("null_values", v) for v in flat([null_values])]
    return a_separator(separator), a_flag("has_header", has_header), nulls, _overrides(schema_overrides)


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

    found = sorted(p for p in glob(path, recursive=True) if not isdir(p))
    if not found:
        raise FileNotFoundError(ENOENT, "No file matches", fsdecode(path))
    return found, 0


def _in_memory(name, source):
    """A frame of one column that has the bytes of a file."""
    if hasattr(source, "read"):
        source = source.read()
        if isinstance(source, str):
            if name == "scan_parquet":
                raise TypeError(f"{name} got a file that is open as text; open it with mode 'rb'")
            source = source.encode()
    if isinstance(source, (bytearray, memoryview)):
        source = bytes(source)
    if not isinstance(source, bytes):
        raise refuse(name, "a path, the bytes of a file, an open file, or a list of these", source)
    return _engine.from_lists(encode_schema({"": UInt8}), [source], len(source))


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
             null_values: str | Iterable[str] | None = None, schema_overrides: Mapping[str, DataType] | None = None, union_by_name: bool = False) -> DataFrame:
    """A frame over CSV files. Only samples are read, to infer the types, until the query runs. `source` is as for `scan_parquet`.

    `schema_overrides` gives columns types that aren't to be inferred: `{"zip": pl.String, "price": pl.Float64}`. All types but `Duration` can be
    read, dates and times as `write_csv` writes them: `2024-01-02` and `2024-01-02 03:04:05.000000`. A value that isn't of its column's type is a `ParseError`.

    Many files must have the same columns, unless `union_by_name` is given: a column that some file has and others don't is null in those. Without a header,
    the columns go by their places.
    """
    separator, has_header, nulls, types = _csv_args(separator, has_header, null_values, schema_overrides)
    union = a_flag("union_by_name", union_by_name)
    files, _, holds, _ = _files("scan_csv", source)
    return _csv(files, tuple(holds), separator, has_header, nulls, types, union)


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
