"""platelet: a DataFrame library with its engine written in Blood."""

from ._errors import (
    ColumnNotFoundError,
    DuplicateColumnError,
    EngineError,
    OverflowError,
    ParseError,
    PlateletError,
    TypeMismatchError,
    UnsupportedError,
)
from ._expr import DataType, Expr, col, lit
from ._expr import rows as len
from ._frame import DataFrame, from_arrow, read_parquet, scan_parquet

__version__ = "0.0.1a0"

Boolean, Int8, Int16, Int32, Int64, UInt8, UInt16, UInt32, UInt64, Float32, Float64, String, Date, Datetime, Duration = map(
    DataType, "Boolean Int8 Int16 Int32 Int64 UInt8 UInt16 UInt32 UInt64 Float32 Float64 String Date Datetime Duration".split())

__all__ = [
    "Boolean", "ColumnNotFoundError", "DataFrame", "DataType", "Date", "Datetime", "DuplicateColumnError", "Duration", "EngineError", "Expr",
    "Float32", "Float64", "Int16", "Int32", "Int64", "Int8", "OverflowError", "ParseError", "PlateletError", "String", "TypeMismatchError",
    "UInt16", "UInt32", "UInt64", "UInt8", "UnsupportedError", "col", "from_arrow", "len", "lit", "read_parquet", "scan_parquet",
]
