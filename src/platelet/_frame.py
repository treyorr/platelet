"""DataFrame: a plan as bytes, checked by the engine one step at a time, or data the engine holds."""

import os
from struct import unpack_from

from . import _engine
from ._errors import UnsupportedError
from ._expr import DataType, call, named, nodes


def _decode(schema):
    """Column names and types from `Schema.encode` in engine/exec/decode.blood."""
    fields, at = {}, 5
    for _ in range(unpack_from("<I", schema, 1)[0]):
        at += 1
        texts = []
        for _ in range(3):
            n = unpack_from("<I", schema, at)[0]
            texts.append(schema[at + 4 : at + 4 + n].decode())
            at += 4 + n
        fields[texts[0]] = DataType(texts[1])
    return fields


class DataFrame:
    """A table. Methods describe work; `collect()` does it."""

    __slots__ = ("_nodes", "_schema", "_data", "_holds")

    def __init__(self, *_, **__):
        raise UnsupportedError("DataFrame() can't take data yet; use scan_parquet or from_arrow")

    @classmethod
    def _make(cls, nodes, schema, data=None, holds=None):
        """`nodes` is a source and steps. `holds` keeps the engine's frames alive that they name."""
        self = object.__new__(cls)
        self._nodes, self._schema, self._data, self._holds = nodes, schema, data, holds
        return self

    @classmethod
    def _of(cls, data):
        return cls._make((call("frame", options=[data.handle]),), data.schema(), data, data)

    def _then(self, step):
        return DataFrame._make((*self._nodes, step), _engine.check(self._schema, step), None, self._holds)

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
        return self._then(call("filter", *map(named, _flat(predicates))))

    def group_by(self, *by):
        """Group by one Int64 or String column. Groups come out in the order they first appear."""
        return GroupBy(self, _flat(by))

    def collect(self):
        """Run the query."""
        return self if self._data is not None else DataFrame._of(_engine.collect(nodes(self._nodes)))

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
        self._frame, self._keys = frame, [named(k) for k in by]
        self.agg()  # reports a wrong key here rather than at agg

    def agg(self, *aggs, **more):
        """One output row per group: the key, then these aggregates."""
        exprs = [*map(named, _flat(aggs)), *(call("alias", named(e), options=[n]) for n, e in more.items())]
        return self._frame._then(call("group_by", *self._keys, *exprs, options=[len(self._keys)]))


def _flat(items):
    return [x for i in items for x in (i if isinstance(i, (list, tuple)) else (i,))]


def scan_parquet(source):
    """A DataFrame over a Parquet file. Reads only the footer until `collect()`."""
    if isinstance(source, (list, tuple)) or hasattr(source, "read"):
        raise UnsupportedError(f"scan_parquet takes one path for now, not a {type(source).__name__}")
    if not isinstance(source, (str, bytes, os.PathLike)):
        raise TypeError(f"scan_parquet takes a path, not {type(source).__name__}")
    path = os.fsencode(source)
    if b"\0" in path:
        raise ValueError("a path can't hold a null byte")
    schema = _engine.scan(call("scan_parquet", options=[path]))
    # The schema goes along, so that `collect` notices when the file isn't the same any more.
    return DataFrame._make((call("scan_parquet", options=[path, schema]),), schema)


read_parquet = scan_parquet


def from_arrow(table):
    """A DataFrame over anything with `__arrow_c_stream__`: a pyarrow, Polars or pandas table. Numbers aren't copied."""
    if not hasattr(table, "__arrow_c_stream__"):
        raise TypeError(f"from_arrow takes a table that speaks the Arrow stream protocol, not {type(table).__name__}")
    return DataFrame._of(_engine.from_arrow(table.__arrow_c_stream__()))
