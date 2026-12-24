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
from ._expr import Expr, col, lit
from ._expr import rows as len
from ._frame import DataFrame, DataType, read_parquet, scan_parquet

__version__ = "0.0.1a0"

Int64 = DataType("Int64")
Float64 = DataType("Float64")
String = DataType("String")

__all__ = [
    "ColumnNotFoundError", "DataFrame", "DataType", "DuplicateColumnError", "EngineError", "Expr", "Float64", "Int64",
    "OverflowError", "ParseError", "PlateletError", "String", "TypeMismatchError", "UnsupportedError", "col", "len", "lit",
    "read_parquet", "scan_parquet",
]
