"""Frames from files and from other libraries."""

from __future__ import annotations

from errno import ENOENT
from os import PathLike, fsdecode
from os.path import exists, isdir

from . import _engine, _plan
from ._args import a_flag, a_separator, a_text, flat, refuse
from ._errors import UnsupportedError
from ._frame import DataFrame, from_capsule, path_of
from ._types import UInt8, encode_schema

TYPE_CHECKING = False
if TYPE_CHECKING:
    from typing import IO, Any, Iterable, Sequence, Union

    Source = Union[str, PathLike[str], bytes, bytearray, memoryview, IO[bytes], IO[str]]


def _scan(name, source, options=()):
    """The schema goes along, so that `collect` notices when the files aren't the same any more."""
    files, holds = [], []
    for one in source if isinstance(source, (list, tuple)) else (source,):
        if isinstance(one, (str, PathLike)):
            files += map(_plan.constant, _paths(name, one))
        else:
            holds.append(_in_memory(name, one))
            files.append(_plan.constant(holds[-1].handle))
    if not files:
        raise ValueError(f"{name} got an empty list of files")
    schema = _engine.scan(_plan.call(name, files, options))
    return DataFrame._make((_plan.call(name, files, [*options, schema]),), schema, None, tuple(holds))


def _paths(name, source):
    path = path_of(name, source)
    if b"://" in path:
        raise UnsupportedError(f"{name} reads files of this machine, not {fsdecode(path)!r}\n  fetch the file first, and pass its bytes")
    if not any(c in path for c in b"*?[") or exists(path):
        return [path]
    from glob import glob

    found = sorted(p for p in glob(path, recursive=True) if not isdir(p))
    if not found:
        raise FileNotFoundError(ENOENT, "No file matches", fsdecode(path))
    return found


def _in_memory(name, source):
    """A frame of one column that has the bytes of a file."""
    if hasattr(source, "read"):
        source = source.read()
        if isinstance(source, str) and name == "scan_csv":
            source = source.encode()
        if isinstance(source, str):
            raise TypeError(f"{name} got a file that is open as text; open it with mode 'rb'")
    if isinstance(source, (bytearray, memoryview)):
        source = bytes(source)
    if not isinstance(source, bytes):
        raise refuse(name, "a path, the bytes of a file, an open file, or a list of these", source)
    return _engine.from_lists(encode_schema({"": UInt8}), [source], len(source))


def scan_parquet(source: Source | Sequence[Source]) -> DataFrame:
    """A frame over Parquet files. Only their footers are read until the query runs.

    `source` is a path, which may have the wildcards `*`, `?`, `[..]` and `**`, the bytes of a file, an open file, or a list of these.
    Many files are read as if they were one, in the order of the list, or of their names for a path with wildcards. They must have the
    same columns.
    """
    return _scan("scan_parquet", source)


def scan_csv(source: Source | Sequence[Source], *, separator: str = ",", has_header: bool = True,
             null_values: str | Iterable[str] | None = None) -> DataFrame:
    """A frame over CSV files. Only samples are read, to infer the types, until the query runs. `source` is as for `scan_parquet`."""
    nulls = [] if null_values is None else [a_text("null_values", v) for v in flat([null_values])]
    return _scan("scan_csv", source, [a_separator(separator), a_flag("has_header", has_header), *nulls])


read_parquet, read_csv = scan_parquet, scan_csv


def from_arrow(data: Any) -> DataFrame:
    """A frame over the memory of anything that speaks Arrow: a table of pyarrow, Polars, pandas or DuckDB."""
    if not hasattr(data, "__arrow_c_stream__") and not hasattr(data, "__arrow_c_array__"):
        raise refuse("from_arrow", "a table with the method __arrow_c_stream__", data)
    return DataFrame._of(from_capsule(data))
