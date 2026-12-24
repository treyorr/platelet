"""DataFrame: a plan as bytes, checked by the engine one step at a time, and its result once collected."""

import os
from struct import pack, unpack_from

from . import _engine
from ._errors import UnsupportedError
from ._expr import Expr, col, text


class DataType:
    """A column type, such as `platelet.Int64`."""

    __slots__ = ("name",)

    def __init__(self, name):
        self.name = name

    def __eq__(self, other):
        return self.name == other.name if isinstance(other, DataType) else NotImplemented

    def __hash__(self):
        return hash(self.name)

    def __repr__(self):
        return self.name


def _decode(schema):
    """Column names and types from `Schema.encode` in engine/core/expr.blood."""
    fields, at = {}, 5
    for _ in range(unpack_from("<I", schema, 1)[0]):
        at += 1
        pair = []
        for _ in range(2):
            n = unpack_from("<I", schema, at)[0]
            pair.append(schema[at + 4 : at + 4 + n].decode())
            at += 4 + n
        fields[pair[0]] = DataType(pair[1])
    return fields


class DataFrame:
    """A table. Methods describe work; `collect()` does it."""

    __slots__ = ("_path", "_steps", "_schema", "_data")

    def __init__(self, *_, **__):
        raise UnsupportedError("DataFrame() can't take data yet; use scan_parquet")

    @classmethod
    def _make(cls, path, steps, schema, data=None):
        self = object.__new__(cls)
        self._path, self._steps, self._schema, self._data = path, steps, schema, data
        return self

    def _then(self, step):
        if self._data is not None:
            raise UnsupportedError("working on a collected DataFrame isn't supported yet; build the query before collect()")
        return DataFrame._make(self._path, (*self._steps, step), _engine.check(self._schema, step))

    @property
    def schema(self):
        return _decode(self._schema)

    @property
    def columns(self):
        return list(self.schema)

    def lazy(self):
        return self

    def filter(self, *predicates):
        """Keep the rows where every predicate holds."""
        out = self
        for p in predicates:
            out = out._then(b"\x01" + (p if isinstance(p, Expr) else col(p))._code)
        return out

    def group_by(self, *by):
        """Group by one Int64 or String column. Groups come out in the order they first appear."""
        return GroupBy(self, _flat(by))

    def collect(self):
        """Run the query."""
        if self._data is not None:
            return self
        path = pack("<I", len(self._path)) + self._path
        steps = b"".join(pack("<I", len(s)) + s for s in self._steps)
        data = _engine.collect(path + pack("<I", len(self._steps)) + steps)
        return DataFrame._make(self._path, self._steps, self._schema, data)

    def __len__(self):
        return len(self.collect()._data)

    def __arrow_c_stream__(self, requested_schema=None):
        return self.collect()._data.stream()

    def __repr__(self):
        rows = "not collected" if self._data is None else f"{len(self._data)} rows"
        return f"<platelet.DataFrame, {rows}: " + ", ".join(f"{n} {t}" for n, t in self.schema.items()) + ">"


class GroupBy:
    """What `group_by` returns; `agg` finishes it."""

    __slots__ = ("_frame", "_keys")

    def __init__(self, frame, by):
        names = []
        for key in by:
            code = key._code if isinstance(key, Expr) else b"\x01" + text(key) if isinstance(key, str) else b""
            if code[:1] != b"\x01":
                raise UnsupportedError("group_by takes a column name or pl.col(name) for now")
            names.append(code[1:])
        self._frame, self._keys = frame, pack("<I", len(names)) + b"".join(names)
        frame._then(b"\x02" + self._keys)

    def agg(self, *aggs, **named):
        """One output row per group: the key, then these aggregates."""
        exprs = [*_flat(aggs), *((e if isinstance(e, Expr) else col(e)).alias(n) for n, e in named.items())]
        codes = b"".join((e if isinstance(e, Expr) else col(e))._code for e in exprs)
        return self._frame._then(b"\x03" + self._keys + pack("<I", len(exprs)) + codes)


def _flat(items):
    return [x for i in items for x in (i if isinstance(i, (list, tuple)) else (i,))]


def scan_parquet(source):
    """A DataFrame over a Parquet file. Reads only the footer until `collect()`."""
    if not isinstance(source, (str, bytes, os.PathLike)):
        raise UnsupportedError(f"scan_parquet takes one path, not {type(source).__name__}")
    path = os.fsencode(source)
    return DataFrame._make(path, (), _engine.scan(path))


read_parquet = scan_parquet
