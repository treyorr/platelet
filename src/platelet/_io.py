"""Frames from files and from other libraries."""

from __future__ import annotations

from . import _engine, _plan
from ._args import a_flag, a_text, flat, refuse
from ._frame import DataFrame, path_of

TYPE_CHECKING = False
if TYPE_CHECKING:
    import os
    from typing import Any, Iterable


def _scan(name, options):
    """The schema goes along, so that `collect` notices when the file isn't the same any more."""
    schema = _engine.scan(_plan.call(name, options=options))
    return DataFrame._make((_plan.call(name, options=[*options, schema]),), schema)


def scan_parquet(source: str | os.PathLike[str]) -> DataFrame:
    """A frame over a Parquet file. Only the footer is read until the query runs."""
    return _scan("scan_parquet", [path_of("scan_parquet", source)])


def scan_csv(source: str | os.PathLike[str], *, separator: str = ",", has_header: bool = True,
             null_values: str | Iterable[str] | None = None) -> DataFrame:
    """A frame over a CSV file. Only samples are read, to infer the types, until the query runs."""
    if len(a_text("separator", separator).encode()) != 1 or separator in '"\r\n':
        raise ValueError(f"separator must be one ASCII character other than a quote or a line end, not {separator!r}")
    nulls = [] if null_values is None else [a_text("null_values", v) for v in flat([null_values])]
    return _scan("scan_csv", [path_of("scan_csv", source), separator, a_flag("has_header", has_header), *nulls])


read_parquet, read_csv = scan_parquet, scan_csv


def from_arrow(data: Any) -> DataFrame:
    """A frame over the memory of anything that speaks Arrow: a table of pyarrow, Polars, pandas or DuckDB."""
    if not hasattr(data, "__arrow_c_stream__"):
        raise refuse("from_arrow", "a table with the method __arrow_c_stream__", data)
    return DataFrame._of(_engine.from_arrow(data.__arrow_c_stream__()))
