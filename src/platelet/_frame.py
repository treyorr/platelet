"""DataFrame: a plan, checked by the engine one step at a time, or data that the engine holds."""

from __future__ import annotations

import os
from struct import unpack_from

from . import _engine, _plan
from ._args import a_compression, a_flag, a_separator, a_length, a_text, an_int, flat, named, refuse, selected, value
from ._errors import UnsupportedError
from ._expr import make
from ._types import NAMES, DataType, Date, Float32, String, type_at

TYPE_CHECKING = False
if TYPE_CHECKING:
    from typing import Any, Iterable, Mapping, overload

    from ._contract import Contract, Split
    from ._expr import Expr
else:
    def overload(f): return f


def _a_contract(what, given):
    from ._contract import Contract

    if not isinstance(given, Contract):
        raise refuse(what, "a pl.Contract", given)
    return given


def texts_of(schema: bytes):
    """The number of each column's type and its texts, from `Schema.encode` in engine/exec/decode.blood: the name, the type as shown, and the note."""
    at = 5
    for _ in range(unpack_from("<I", schema, 1)[0]):
        number, texts = schema[at], []
        at += 1
        for _ in range(3):
            n = unpack_from("<I", schema, at)[0]
            texts.append(schema[at + 4 : at + 4 + n].decode())
            at += 4 + n
        yield number, texts


def fields_of(schema: bytes) -> dict[str, DataType]:
    """Column names and types."""
    return {name: type_at(number, note) for number, (name, _, note) in texts_of(schema)}


class DataFrame:
    """A table. Methods describe work and check it at once; `collect()` does it, and so does taking data out."""

    __slots__ = ("_steps", "_schema", "_data", "_holds", "_csv")

    def __init__(self, data: Mapping[str, Iterable[Any]] | Iterable[Mapping[str, Any]] | Any = None, schema: Mapping[str, DataType] | None = None) -> None:
        """A frame of `{"name": values}`, of row dicts `[{"name": value}]`, or of anything that speaks Arrow. `schema` gives types that aren't to be inferred.
        A missing key in a row is null. Keys become columns in the order they first appear. `[{}, {}]` is two rows and no columns, unless `schema=` names columns."""
        if schema is None and (hasattr(data, "__arrow_c_stream__") or hasattr(data, "__arrow_c_array__")):
            made = from_capsule(data)
        else:
            if schema is not None and not hasattr(schema, "items"):
                raise refuse("schema", 'a dict such as {"name": pl.Int64}', schema, polars=hasattr(type(schema), "__iter__"))
            from ._values import frame, from_rows

            if data is None or hasattr(data, "items"):
                made = frame(dict.fromkeys(schema or (), ()) if data is None else dict(data), schema and dict(schema))
            elif isinstance(data, (str, bytes)) or not hasattr(type(data), "__iter__"):
                raise refuse("DataFrame", 'a dict such as {"name": [1, 2]} or row dicts such as [{"name": 1}]', data)
            else:
                made = from_rows(data, schema and dict(schema))
        self._steps, self._schema, self._data, self._holds, self._csv = (_plan.call("frame", options=[made.handle]),), made.schema(), made, (made,), None

    @classmethod
    def _make(cls, steps, schema, data=None, holds=(), csv=None):
        """`steps` are nodes, the source first. `holds` keeps the engine's frames alive that they name. `csv` says how a frame that is a `scan_csv`
        and nothing else was made, so that a contract can read it again with its types."""
        self = object.__new__(cls)
        self._steps, self._schema, self._data, self._holds, self._csv = steps, schema, data, holds, csv
        return self

    @classmethod
    def _of(cls, data):
        return cls._make((_plan.call("frame", options=[data.handle]),), data.schema(), data, (data,))

    def _then(self, name, args=(), options=(), others=()):
        step = _plan.call(name, args, options)
        holds = dict.fromkeys((*self._holds, *(h for o in others for h in o._holds))) if others else self._holds
        return DataFrame._make((*self._steps, step), _engine.check(self._schema, step), None, tuple(holds))

    def _as_node(self):
        return _plan.plan(self._schema, self._steps)

    # --- What it is

    @property
    def schema(self) -> dict[str, DataType]:
        """The name and type of every column. Reads no data."""
        return fields_of(self._schema)

    @property
    def columns(self) -> list[str]:
        """The names of the columns. Reads no data."""
        return list(self.schema)

    @property
    def height(self) -> int:
        """The number of rows. Runs the query unless the frame is collected."""
        return len(self)

    @property
    def shape(self) -> tuple[int, int]:
        """The number of rows and of columns. The rows run the query unless the frame is collected."""
        return len(self), len(self.schema)

    def __len__(self) -> int:
        return len(self.collect()._data)

    def __bool__(self) -> bool:
        raise TypeError("a frame is neither true nor false; compare len(frame) with 0 to see whether it has rows")

    def explain(self, *, analyze: bool = False) -> str:
        """The plan that `collect()` would run, without running it. With `analyze=True` it runs, and each step comes with the milliseconds that it took,
        the rows that it left, and the most memory that was in use meanwhile. The result is thrown away."""
        plan = _plan.many(self._steps)
        if not analyze:
            return _engine.explain(plan)
        from ._show import analyzed

        return analyzed(_engine.analyze(plan))

    # --- Columns

    def select(self, *exprs: str | Expr | Iterable[str | Expr], **named_exprs: str | Expr) -> DataFrame:
        """Only these columns and expressions. A keyword names its expression."""
        return self._then("select", [*map(selected, flat(exprs)), *named(named_exprs)])

    def with_columns(self, *exprs: str | Expr | Iterable[str | Expr], **named_exprs: str | Expr) -> DataFrame:
        """All columns and these expressions, which replace columns of the same name."""
        return self._then("with_columns", [*map(selected, flat(exprs)), *named(named_exprs)])

    def drop(self, *columns: str | Iterable[str]) -> DataFrame:
        """Without these columns."""
        return self._then("drop", _names("drop", columns))

    def rename(self, mapping: Mapping[str, str]) -> DataFrame:
        """With new names: `{"old": "new"}`."""
        if not hasattr(mapping, "items"):
            raise refuse("rename", 'a dict such as {"old": "new"}', mapping, polars=callable(mapping))
        return self._then("rename", options=[a_text("rename", n, "names") for pair in mapping.items() for n in pair])

    # --- Rows

    def filter(self, *predicates: Expr | Iterable[Expr]) -> DataFrame:
        """The rows where every predicate is true. Null isn't true."""
        return self._then("filter", map(value, flat(predicates)))

    def head(self, n: int = 5) -> DataFrame:
        """The first `n` rows."""
        return self._then("slice", options=[0, a_length("head", n)])

    def tail(self, n: int = 5) -> DataFrame:
        """The last `n` rows."""
        return self._then("tail", options=[a_length("tail", n)])

    def slice(self, offset: int, length: int | None = None) -> DataFrame:
        """The rows from `offset` on, counted from the end if negative; at most `length` of them."""
        return self._then("slice", options=[an_int("slice", offset), None if length is None else a_length("the length of a slice", length)])

    def sort(self, by: str | Expr | Iterable[str | Expr], *more_by: str | Expr, descending: bool | Iterable[bool] = False,
             nulls_last: bool | Iterable[bool] = False) -> DataFrame:
        """The rows in the order of these keys. Rows with equal keys keep their order."""
        keys = [selected(k) for k in flat((by, *more_by))]
        return self._then("sort", keys, [*_flags("descending", descending, len(keys)), *_flags("nulls_last", nulls_last, len(keys))])

    def unique(self, subset: str | Iterable[str] | None = None, *, keep: str = "first") -> DataFrame:
        """One row for each different value of these columns, or of all: the "first", the "last", or only rows without a double, "none"."""
        return self._then("unique", [] if subset is None else _names("unique", [subset]), [a_text("keep", keep)])

    def check(self, contract: Contract) -> DataFrame:
        """All rows, with two more columns that say what is wrong with them: the names of the rules that a row breaks, as text with "; " in between, or null. Errors are
        in `_errors` and warnings in `_warnings`. The frame is as lazy as before. Only a missing column or a wrong type raises, and at once. Right on `scan_csv`, a
        value that doesn't fit a declared type rejects its row, and columns that the contract doesn't name are read as text."""
        return _a_contract("check", contract)._mark(self)

    @overload
    def split(self, contract: Contract) -> Split: ...
    @overload
    def split(self, contract: Contract, *, good: str | os.PathLike[str], rejected: str | os.PathLike[str]) -> Split: ...
    def split(self, contract: Contract, *, good: str | os.PathLike[str] | None = None, rejected: str | os.PathLike[str] | None = None) -> Split:
        """Run the query, once, and return the rows without errors, the rejected ones with their reasons as in `check`, and a dict of counts: "rows", "good", "rejected", and in
        "errors" and "warnings" how many rows break each rule. Given two paths that end in .parquet or .csv, it writes the rows there without holding them in memory, and the two
        frames read the files. Right on `scan_csv`, a value that doesn't fit a declared type rejects its row, and columns that the contract doesn't name are read as text."""
        return _a_contract("split", contract)._divide(self, good, rejected)

    # --- Several rows at once, and several frames

    def group_by(self, *by: str | Expr | Iterable[str | Expr], **named_by: str | Expr) -> GroupBy:
        """Groups of rows with the same keys, for `agg`. They come out in the order they first appear."""
        return GroupBy(self, [*map(selected, flat(by)), *named(named_by)])

    def join(self, other: DataFrame, on: str | Expr | Iterable[str | Expr] | None = None, how: str = "inner", *,
             left_on: str | Expr | Iterable[str | Expr] | None = None, right_on: str | Expr | Iterable[str | Expr] | None = None,
             suffix: str = "_right", nulls_equal: bool = False, validate: str = "m:m") -> DataFrame:
        """The rows of both frames whose keys match. `how` is "inner", "left", "right", "full", "semi", "anti" or "cross"."""
        if not isinstance(other, DataFrame):
            raise refuse("join", "a DataFrame", other)
        if on is not None and (left_on is not None or right_on is not None):
            raise TypeError("join takes either on=, or left_on= and right_on=")
        left, right = ([] if k is None else [selected(x) for x in flat([k])] for k in ((left_on, right_on) if on is None else (on, on)))
        if len(left) != len(right):
            raise ValueError(f"join needs as many keys on the left as on the right, not {len(left)} and {len(right)}")
        if how == "right":
            from ._shape import right_join

            return right_join(self, other, left, right, suffix, a_flag("nulls_equal", nulls_equal), a_text("validate", validate))
        options = [a_text("how", how), a_text("suffix", suffix), a_flag("nulls_equal", nulls_equal), a_text("validate", validate)]
        return self._then("join", [other._as_node(), *left, *right], options, [other])

    def unpivot(self, on: str | Iterable[str] | None = None, *, index: str | Iterable[str] | None = None, variable_name: str = "variable",
                value_name: str = "value") -> DataFrame:
        """The columns `on` below each other: a row for each of their values, with the name of its column and the columns `index`. Without `on`, all
        columns that aren't in `index`."""
        from ._shape import unpivot

        return unpivot(self, on, index, a_text("variable_name", variable_name), a_text("value_name", value_name))

    # --- Running it

    def lazy(self) -> DataFrame:
        """The frame itself, which is lazy already."""
        return self

    def __narwhals_lazyframe__(self):
        """The Narwhals wrapper. Loaded only when Narwhals asks for it. Narwhals then calls `_with_version` for stable.v1 and v2."""
        from narwhals.utils import Version

        from ._narwhals._dataframe import PlateletLazyFrame

        return PlateletLazyFrame(self, version=Version.MAIN)

    def collect(self) -> DataFrame:
        """Run the query. The result holds its data, in memory."""
        return self if self._data is not None else DataFrame._of(_engine.collect(_plan.many(self._steps)))

    def describe(self, percentiles: float | Iterable[float] | None = (0.25, 0.5, 0.75)) -> DataFrame:
        """For each column how many values and nulls it has, their mean, standard deviation, smallest and largest value, and these quantiles. It runs
        the query."""
        from ._shape import describe

        return describe(self, percentiles)

    def __arrow_c_stream__(self, requested_schema: object = None) -> object:
        """The data as an Arrow C stream, for `pa.table(frame)`, `polars.DataFrame(frame)` and others. It has the types of the frame,
        whatever `requested_schema` asks for, and shares the frame's memory."""
        if requested_schema is not None and (n := _engine.width(requested_schema)) != len(self.schema):
            raise ValueError(f"the requested schema has {max(n, 0)} columns, and the frame {len(self.schema)}")
        return self.collect()._data.stream()

    def __arrow_c_schema__(self) -> object:
        """The names and types of the columns as an Arrow C schema. Reads no data."""
        return _engine.arrow_schema(self._schema)

    def _values(self, start: int, count: int, names=None) -> list[list]:
        """Python values, column by column."""
        from ._values import out

        data = self.collect()._data
        schema = fields_of(data.schema())
        for name, ty in schema.items():
            if ty.name not in NAMES and (names is None or name in names):
                raise UnsupportedError(f'column "{name}" has type {ty}, which platelet can\'t hand over yet')
        return [out(data.values(i, start, count), ty) for i, (name, ty) in enumerate(schema.items()) if names is None or name in names]

    def to_dict(self) -> dict[str, list]:
        """The data as a list of Python values for each column."""
        return dict(zip(self.columns, self._values(0, 2**62)))

    def to_dicts(self) -> list[dict[str, Any]]:
        """The data as a dict for each row. Null is `None`, and NaN stays NaN."""
        return self.rows(named=True)

    def rows(self, *, named: bool = False) -> list:
        """The data as a tuple for each row, or as a dict if `named`."""
        f = self.collect()
        rows = list(zip(*f._values(0, 2**62))) or [()] * len(f)
        names = f.columns
        return [dict(zip(names, r)) for r in rows] if named else rows

    def item(self, row: int | None = None, column: int | str | None = None) -> Any:
        """The only value of a frame with one row and one column, or the value at a place."""
        if (row is None) != (column is None):
            raise ValueError("item takes both a row and a column, or neither")
        f = self.collect()
        names, height = f.columns, len(f)
        if row is None:
            if (height, len(names)) != (1, 1):
                raise ValueError(f"item() needs a frame with one row and one column, and this one has {height} and {len(names)}")
            row = column = 0
        if isinstance(column, str):
            f._then("select", [_plan.column(column)])  # reports a name that isn't there
        else:
            column = names[an_int("item", column)]
        row = an_int("item", row)
        if not -height <= row < height:
            raise IndexError(f"row {row} is out of range: the frame has {height}")
        return f._values(row % height, 1, [column])[0][0]

    def to_numpy(self) -> Any:
        """The data as a numpy array with a column for each column, in Fortran order. Nulls in numbers become NaN."""
        import numpy

        f = self.collect()
        n, cols = len(f), list(f.schema.items())
        if not cols:
            return numpy.empty((n, 0))
        specs = []
        for i, (name, ty) in enumerate(cols):
            number = ty.name.startswith(("Int", "UInt", "Float"))
            if ty.name not in NAMES or ty == String or ty.note:
                specs = None
                break
            nulls = f._data.has_nulls(i)
            if nulls and not number:
                specs = None
                break
            if nulls:
                specs.append((i, numpy.dtype("float32" if ty == Float32 else "float64"), 2 if ty == Float32 else 1))
            elif ty == Date:
                specs.append((i, numpy.dtype("M8[D]"), 3))
            else:
                plain = {"Boolean": "?", "Datetime": "M8[us]", "Duration": "m8[us]"}.get(ty.name, ty.name.lower())
                specs.append((i, numpy.dtype(plain), 0))
        if specs is None:
            columns = []
            for i, (name, ty) in enumerate(cols):
                columns.append(numpy.array(f._values(0, 2**62, [name])[0], dtype=object))
            return numpy.stack(columns, axis=1)
        out_dtype = numpy.result_type(*(dtype for _, dtype, _ in specs))
        out = numpy.empty((n, len(specs)), dtype=out_dtype, order="F")
        if n:
            for j, (i, dtype, mode) in enumerate(specs):
                if out_dtype != dtype:
                    mode = 2 if out_dtype == numpy.dtype("float32") else 1 if out_dtype.kind == "f" else 3
                col = out[:, j]
                f._data.fill(i, col.ctypes.data, n, col.strides[0], mode)
        return out

    def write_parquet(self, path: str | os.PathLike[str], *, compression: str = "zstd") -> None:
        """Run the query and write the result to a Parquet file, a row group at a time, so that the result doesn't have to fit in memory."""
        self._write("write_parquet", [path_of("write_parquet", path), a_compression(compression)])

    def write_csv(self, path: str | os.PathLike[str], *, separator: str = ",", include_header: bool = True) -> None:
        """Run the query and write the result to a CSV file, piece by piece, so that the result doesn't have to fit in memory."""
        self._write("write_csv", [path_of("write_csv", path), a_separator(separator), a_flag("include_header", include_header)])

    sink_parquet, sink_csv = write_parquet, write_csv

    def _write(self, name, options):
        _engine.collect(_plan.many(self._then(name, options=options)._steps))

    def __repr__(self) -> str:
        from ._show import frame

        return frame(self)

    def _repr_html_(self) -> str:
        """What a notebook shows. Like `repr`, it never runs a query."""
        from ._show import html

        return html(self)


class GroupBy:
    """What `group_by` returns; `agg` finishes it."""

    __slots__ = ("_frame", "_keys")

    def __init__(self, frame: DataFrame, keys: list[bytes]) -> None:
        self._frame, self._keys = frame, keys
        self.agg()  # reports a wrong key here rather than at agg

    def agg(self, *aggs: Expr | Iterable[Expr], **named_aggs: Expr) -> DataFrame:
        """One row for each group: the keys, then these aggregates."""
        return self._frame._then("group_by", [*self._keys, *map(selected, flat(aggs)), *named(named_aggs)], [len(self._keys)])

    def len(self, name: str | None = None) -> DataFrame:
        """One row for each group: the keys, then the number of its rows, in a column called `name` or "len"."""
        count = make(_plan.call("len"))
        return self.agg(count if name is None else count.alias(name))

    def __repr__(self) -> str:
        return "<platelet.GroupBy: call .agg(...) for one row for each group>"


DataFrame.__module__ = "platelet"
LazyFrame = DataFrame  # for annotations in code written for Polars


def _names(what, items):
    """Plain column names. Polars takes expressions here too."""
    out = []
    for i in flat(items):
        if not isinstance(i, str) and (node := getattr(i, "_node", b""))[:1] != b"\x01":
            raise refuse(what, "column names", i, polars=bool(node))
        out.append(selected(i))
    return out


def _flags(what, given, n):
    """One flag for each of `n` keys."""
    if isinstance(given, (list, tuple)):
        if len(given) != n:
            raise ValueError(f"{what} has {len(given)} values for {n} keys")
        return [a_flag(what, x) for x in given]
    return [a_flag(what, given)] * n


def from_capsule(data):
    """The engine's frame over the memory of anything that speaks Arrow."""
    if hasattr(data, "__arrow_c_stream__"):
        return _engine.from_arrow(data.__arrow_c_stream__())
    return _engine.from_batch(*data.__arrow_c_array__())


def path_of(what, source) -> bytes:
    if not isinstance(source, (str, bytes, os.PathLike)):
        raise refuse(what, "one path", source, polars=isinstance(source, (list, tuple)) or hasattr(source, "read") or hasattr(source, "write"))
    path = os.fsencode(source)
    if b"\0" in path:
        raise ValueError("a path can't hold a null byte")
    return path
