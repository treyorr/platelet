"""Python values in and out of frames."""

from __future__ import annotations

from datetime import date, datetime, timedelta, timezone

from . import _engine, _plan
from ._args import kind, refuse
from ._errors import OverflowError, TypeMismatchError, UnsupportedError
from ._plan import _DAY, _EPOCH, _US
from ._types import (Boolean, DataType, Date, Datetime, Duration, Float32, Float64, Int64, String, UInt64, by_name, encode_schema)

_UTC = _EPOCH.replace(tzinfo=timezone.utc)
_PLAIN = {bool: Boolean, int: Int64, float: Float64, str: String, date: Date, timedelta: Duration}


def out(values: list, ty: DataType) -> list:
    """What the engine gives for a column, as Python's own dates and times."""
    if ty.name == "Date":
        make = date.fromordinal
        return [v if v is None else make(v + _DAY) for v in values]
    if ty.name == "Duration":
        return [v if v is None else timedelta(microseconds=v) for v in values]
    if ty.name != "Datetime":
        return values
    if not ty.note:
        return [v if v is None else _EPOCH + timedelta(microseconds=v) for v in values]
    zone = _zone(ty.note)
    return [v if v is None else (_UTC + timedelta(microseconds=v)).astimezone(zone) for v in values]


def _zone(name: str):
    if name == "UTC":
        return timezone.utc
    if name[0] in "+-":
        hours, minutes = name[1:].split(":")
        return timezone((-1 if name[0] == "-" else 1) * timedelta(hours=int(hours), minutes=int(minutes)))
    from zoneinfo import ZoneInfo

    return ZoneInfo(name)


def frame(data: dict, schema: dict | None, height: int | None = None):
    """An engine frame of `{name: values}`. `schema` gives types that aren't to be inferred."""
    schema = schema or {}
    for name in schema:
        if name not in data:
            raise ValueError(f"schema names {name!r}, which isn't among the data")
    names, types, columns, alone = [], [], [], []
    for name, values in data.items():
        if not isinstance(name, str):
            raise TypeError(f"column names are text, not {kind(name)}")
        if isinstance(values, (str, bytes)) or not (hasattr(type(values), "__iter__") and getattr(values, "shape", None) != ()):
            alone.append(len(names))
            values = [values]
        ty, column, rows = _column(name, values, by_name(schema.get(name)))
        names.append(name)
        types.append(ty)
        columns.append((column, rows))
    lengths = {rows for i, (_, rows) in enumerate(columns) if i not in alone} or {1 if columns else 0}
    if len(lengths) > 1:
        shown = ", ".join(f"{n!r}: {rows}" for n, (_, rows) in zip(names, columns))
        raise ValueError(f"the columns have different lengths ({shown})")
    inferred = lengths.pop()
    if height is None:
        height = inferred
    elif columns and inferred != height:
        shown = ", ".join(f"{n!r}: {rows}" for n, (_, rows) in zip(names, columns))
        raise ValueError(f"the columns have different lengths ({shown})")
    lists = [column * height if i in alone else column for i, (column, _) in enumerate(columns)]
    return _engine.from_lists(encode_schema(dict(zip(names, types))), lists, height)


def from_rows(rows, schema: dict | None):
    """An engine frame of row dicts. A missing key is null. Columns come out in the order they first appear."""
    schema, columns, height = schema or {}, {}, 0
    for row in rows:
        if isinstance(row, (str, bytes)) or not hasattr(row, "items"):
            raise refuse("DataFrame", 'a dict such as {"name": [1, 2]} or row dicts such as [{"name": 1}]', row, polars=True)
        seen = set()
        for name, value in row.items():
            if name not in columns:
                columns[name] = [None] * height
            columns[name].append(value)
            seen.add(name)
        for name in columns:
            if name not in seen:
                columns[name].append(None)
        height += 1
    if not columns:
        columns = {name: [None] * height for name in schema}
        return frame(columns, schema or None, height)
    return frame(columns, schema or None)


def _column(name, values, ty):
    """The type, the values as the engine takes them, and their number."""
    if hasattr(values, "dtype") and hasattr(values, "tobytes"):
        got = _from_numpy(name, values, ty)
        if got:
            return got
    if hasattr(values, "to_list"):
        values = values.to_list()
    values = list(values)
    if any(hasattr(k, "dtype") for k in set(map(type, values))):
        values = [v.item() if hasattr(v, "dtype") else v for v in values]
    kinds = set(map(type, values)) - {type(None)}
    ty = ty or _infer(name, values, kinds)
    try:
        return ty, _whole(values, ty, kinds, name), len(values)
    except ArithmeticError:
        raise OverflowError(f"column {name!r} holds a number that doesn't fit {ty}") from None


def _from_numpy(name, values, ty):
    if values.ndim != 1:
        raise UnsupportedError(f"column {name!r} is an array of {values.ndim} dimensions; platelet has no nested types yet")
    letter = values.dtype.kind
    if letter in "iuf" and values.dtype.itemsize <= 8 and values.dtype.name != "float16" and values.dtype.isnative:
        own = by_name(values.dtype.name.replace("uint", "UInt").replace("int", "Int").replace("float", "Float"))
        if ty in (None, own):
            return own, values.tobytes(), len(values)
    if letter in "mM" and ty is None:
        if values.dtype.str.endswith("[D]"):
            return Date, [None if v is None else v.toordinal() - _DAY for v in values.tolist()], len(values)
        us = values.astype(f"{letter}8[us]")
        whole, missing = us.astype("i8"), us != us
        return Datetime if letter == "M" else Duration, [None if m else v for v, m in zip(whole.tolist(), missing.tolist())] if missing.any() else whole.tobytes(), len(us)
    return None


def _infer(name, values, kinds) -> DataType:
    if not kinds:
        raise UnsupportedError(f"column {name!r} holds nothing that tells its type\n  say it: pl.DataFrame(data, schema={{{name!r}: pl.Int64}})")
    if len(kinds) == 1:
        one = kinds.copy().pop()
        if one in _PLAIN:
            wide = one is int and any(v is not None and v > 2**63 - 1 for v in values)
            return UInt64 if wide else _PLAIN[one]
    if kinds == {int, float}:
        return Float64
    for base, ty in ((datetime, Datetime), (date, Date), (timedelta, Duration), (str, String), (bool, Boolean), (int, Int64), (float, Float64)):
        if all(issubclass(k, base) for k in kinds) and not (base is date and any(issubclass(k, datetime) for k in kinds)):
            if base is datetime:
                zones = {_plan.zone_of(v) for v in values if v is not None}
                if len(zones) > 1 or None in zones:
                    raise TypeMismatchError(f"column {name!r} mixes time zones, or holds one without a name")
                zone = zones.pop()
                return Datetime("us", zone) if zone else Datetime
            return ty
    shown = ", ".join(sorted(k.__name__ for k in kinds))
    if len(kinds) == 1:
        raise UnsupportedError(f"column {name!r} holds values of type {shown}, which platelet has no type for yet")
    raise TypeMismatchError(f"column {name!r} mixes values of types {shown}")


_TAKES = {"Boolean": bool, "Float32": (int, float), "Float64": (int, float), "String": str, "Date": date, "Datetime": datetime, "Duration": timedelta}


def _whole(values, ty, kinds, name):
    """Checks the values against the type, and turns dates and times into numbers."""
    takes = _TAKES.get(ty.name, int)
    for k in kinds:
        if not issubclass(k, takes) or (k is bool and takes is not bool) or (ty == Date and issubclass(k, datetime)):
            raise TypeMismatchError(f"column {name!r} holds a value of type {k.__name__}, which isn't {ty}")
    if ty.name == "Date":
        return [v if v is None else v.toordinal() - _DAY for v in values]
    if ty.name == "Duration":
        return [v if v is None else v // _US for v in values]
    if ty.name == "Datetime":
        if any(v is not None and (v.tzinfo is None) == bool(ty.note) for v in values):
            raise TypeMismatchError(f"column {name!r} holds times {'without' if ty.note else 'with'} a time zone, and its type is {ty}")
        return [v if v is None else (v - (_UTC if ty.note else _EPOCH)) // _US for v in values]
    return values
