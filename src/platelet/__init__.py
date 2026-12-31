"""Platelet: a DataFrame library with its engine written in Blood."""

from ._config import set_memory_limit
from ._contract import Contract
from ._diff import schema_diff
from ._errors import (
    CastError,
    ColumnNotFoundError,
    DuplicateColumnError,
    EngineError,
    MemoryLimitError,
    OverflowError,
    ParseError,
    PlateletError,
    TypeMismatchError,
    UnsupportedError,
)
from ._expr import Expr
from ._frame import DataFrame, LazyFrame
from ._functions import coalesce, col, concat, len, lit, max, mean, min, sum, when
from ._io import from_arrow, read_csv, read_json, read_ndjson, read_parquet, scan_csv, scan_json, scan_ndjson, scan_parquet
from ._types import (
    Boolean,
    DataType,
    Date,
    Datetime,
    Duration,
    Float32,
    Float64,
    Int8,
    Int16,
    Int32,
    Int64,
    String,
    UInt8,
    UInt16,
    UInt32,
    UInt64,
)

__version__ = "0.7.0"

__all__ = [
    "Boolean", "CastError", "ColumnNotFoundError", "Contract", "DataFrame", "DataType", "Date", "Datetime", "DuplicateColumnError", "Duration",
    "EngineError", "Expr", "Float32", "Float64", "Int16", "Int32", "Int64", "Int8", "LazyFrame", "MemoryLimitError", "OverflowError", "ParseError",
    "PlateletError", "String", "TypeMismatchError", "UInt16", "UInt32", "UInt64", "UInt8", "UnsupportedError", "coalesce", "col", "concat", "from_arrow",
    "len", "lit", "max", "mean", "min", "read_csv", "read_json", "read_ndjson", "read_parquet", "scan_csv", "scan_json", "scan_ndjson", "scan_parquet",
    "schema_diff", "set_memory_limit", "sum", "when",
]


def __dir__():
    return __all__
