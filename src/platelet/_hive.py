"""Columns that folders tell, as in `sales/year=2026/month=1/a.parquet`. Imported only for files that have some."""

from __future__ import annotations

import os
import re
from datetime import date, datetime
from errno import ELOOP

from . import _engine
from ._args import refuse
from ._errors import ColumnNotFoundError, ParseError, UnsupportedError
from ._frame import fields_of
from ._plan import _DAY, _EPOCH, _US
from ._types import Boolean, Date, Datetime, Float64, Int64, String, UInt64, by_name, encode_schema

NULL = "__HIVE_DEFAULT_PARTITION__"
_INT, _FLOAT, _TIME = (re.compile(p, re.ASCII).fullmatch for p in (
    r"-?\d+", r"-?\d+|[+-]?((\d+\.\d*|\.\d+)([eE][+-]?\d+)?|\d+[eE][+-]?\d+|inf)|NaN", r"\d{4}-\d\d-\d\d[ T]\d\d:\d\d(:\d\d(\.\d{1,9})?)?"))
_DATE = re.compile(r"\d{4}-\d\d-\d\d", re.ASCII).fullmatch
_SEP = os.sep.encode()


def _slashed(path: bytes) -> bytes:
    """With `/` between the names, which Windows takes beside its own `\\`."""
    return path.replace(_SEP, b"/")


def files_in(folder: bytes) -> list[bytes]:
    """Parquet files below a folder, sorted as text. Names that begin with `_` or `.` are left out, as whoever writes such folders means them to be."""
    def stop(error):
        raise error

    found = []
    for at, folders, names in os.walk(folder, onerror=stop, followlinks=True):
        folders[:] = [f for f in folders if not f.startswith((b"_", b".")) or b"=" in f]
        for link in (path for f in folders if os.path.islink(path := os.path.join(at, f))):
            if os.path.realpath(link) in _above(folder, at):
                raise OSError(ELOOP, os.strerror(ELOOP), os.fsdecode(link))
        for n in names:
            if n.startswith((b"_", b".")):
                continue
            path = os.path.join(at, n)
            if not n.lower().endswith(b".parquet"):
                raise ParseError(f"{os.fsdecode(path)} is not a Parquet file\n  a folder that scan_parquet reads holds only .parquet files")
            found.append(path)
    # `\\` sorts after digits and capitals and `/` before them, and the order of the rows is that of Unix everywhere.
    return sorted(found, key=_slashed)


def _above(folder: bytes, at: bytes) -> set[bytes]:
    """The real places of `at` and of the folders that lead from `folder` to it."""
    places = {os.path.realpath(folder)}
    while len(at) > len(folder):
        places.add(os.path.realpath(at))
        at = os.path.dirname(at)
    return places


def partitions(paths: list[tuple[bytes | None, int]], schema) -> tuple[dict[str, list[str | None]], dict]:
    """What the folders of each path say, by column, and the types that `schema` gives. The number beside a path is where its folders begin."""
    if schema is not None and not hasattr(schema, "items"):
        raise refuse("hive_schema", 'a dict such as {"year": pl.Int32}', schema)
    parts = [_parts(path, start) if path is not None else {} for path, start in paths]
    first = next((i for i, p in enumerate(parts) if p), 0)
    names = parts[first]
    for (path, _), p in zip(paths, parts):
        if p.keys() != names.keys():
            has, lacks = (paths[first][0], path) if names.keys() - p.keys() else (path, paths[first][0])
            name = next(iter((names.keys() - p.keys()) or (p.keys() - names.keys())))
            raise ParseError(f'{_shown(lacks)} is in no folder "{name}=...", and {_shown(has)} is\n  files that are read together need the same partitions; '
                             "hive_partitioning=False reads them without")
    types = {}
    for name, ty in (schema or {}).items():
        if ty is None:
            raise refuse(f'the partition "{name}"', "a type such as pl.Int64", ty)
        types[name] = by_name(ty)
        if name not in names:
            raise ColumnNotFoundError(f'no partition "{name}"\n  partitions: {", ".join(names) or "none"}')
    return {name: [p[name] for p in parts] for name in names}, types


def _shown(path):
    return "a file in memory" if path is None else os.fsdecode(path)


def _parts(path: bytes, start: int) -> dict[str, str]:
    out = {}
    for folder in _slashed(path[start:]).split(b"/")[:-1]:
        if folder.count(b"=") != 1:
            continue
        name, _, value = folder.partition(b"=")
        if b"%" in value:
            from urllib.parse import unquote_to_bytes

            value = unquote_to_bytes(value)
        try:
            name, value = name.decode(), value.decode()
        except UnicodeDecodeError:
            raise ParseError(f"the folder {os.fsdecode(folder)!r} of {_shown(path)} is not UTF-8") from None
        if name in out:
            raise ParseError(f'{_shown(path)} is in two folders "{name}=..."')
        out[name] = value
    return out


def frame(paths, columns, types, schema):
    """The schema of files that have `schema` with these columns, and an engine frame of the columns, a row for each path."""
    own, made, lists = fields_of(schema), {}, []
    for name, texts in columns.items():
        kinds = set(texts) - {NULL}
        ty = types.get(name) or own.get(name) or _infer(kinds - {""})
        read = _reader(ty)
        if read is None:
            raise UnsupportedError(f'the partition "{name}" can\'t have type {ty} yet\n  read it as text: hive_schema={{"{name}": pl.String}}')
        known = {NULL: None} if ty == String else {NULL: None, "": None}
        for text in kinds - known.keys():
            try:
                known[text] = read(text)
            except ValueError:
                path = paths[texts.index(text)][0]
                raise ParseError(f'the partition "{name}" of {_shown(path)} is {text!r}, which isn\'t {ty}\n  read it as text: '
                                 f'hive_schema={{"{name}": pl.String}}') from None
        made[name] = ty
        lists.append([known[t] for t in texts])
    return encode_schema({**own, **made}), _engine.from_lists(encode_schema(made), lists, len(paths))


def _infer(texts):
    """The type that has all of these. Numbers may begin with zeros, as in `month=01`."""
    if not texts:
        return String
    # A float may be written as an integer, but integers that are too large for one stay as they are.
    for ty in (Int64, UInt64) if all(map(_INT, texts)) else (Float64, Boolean, Date):
        try:
            for text in texts:
                _reader(ty)(text)
            return ty
        except ValueError:
            pass
    try:
        # Dates among them would do for `hive_schema`, but are as likely to be a mistake.
        return Datetime if all(_TIME(text) and _time(text) is not None for text in texts) else String
    except ValueError:
        return String


def _reader(ty):
    """What makes a value of a text for the engine, or a ValueError. None if there is nothing for the type."""
    return None if ty.time_zone else _whole(ty) if "Int" in ty.name else _READ.get(ty.name)


def _checked(looks, read):
    def checked(text):
        if not looks(text):
            raise ValueError(text)
        return read(text)

    return checked


def _whole(ty):
    signed, bits = ty.name[0] == "I", int(ty.name.partition("Int")[2])
    low, high = (-(1 << bits - 1), (1 << bits - 1) - 1) if signed else (0, (1 << bits) - 1)

    def read(text):
        if len(text) > 99 or not low <= (n := int(text)) <= high:
            raise ValueError(text)
        return n

    return _checked(_INT, read)


def _time(text):
    """Microseconds. What a time says beyond them is cut off, as in Polars."""
    whole, _, part = text.partition(".")
    return (datetime.fromisoformat(whole) - _EPOCH) // _US + int(part[:6].ljust(6, "0"))


_float = _checked(_FLOAT, float)
_READ = {
    "Boolean": _checked(lambda text: text.lower() in ("true", "false"), lambda text: text.lower() == "true"),
    "Float32": _float,
    "Float64": _float,
    "String": str,
    "Date": _checked(_DATE, lambda text: date.fromisoformat(text).toordinal() - _DAY),
    "Datetime": _checked(lambda text: _TIME(text) or _DATE(text), _time),
}
