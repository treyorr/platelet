"""Dtype maps, expression evaluation, and path sources."""

from __future__ import annotations

from typing import Any


def native_to_narwhals_dtype(dtype, version):
    dtypes = version.dtypes
    name = dtype.name
    if name == "Datetime":
        return dtypes.Datetime("us", dtype.note or None)
    if name == "Duration":
        return dtypes.Duration("us")
    mapped = getattr(dtypes, name, None)
    return mapped() if mapped is not None else dtypes.Unknown()


def narwhals_to_native_dtype(dtype, version):
    import platelet as pl
    from narwhals._utils import isinstance_or_issubclass

    dtypes = version.dtypes
    if dtype is None:
        return None
    if isinstance_or_issubclass(dtype, dtypes.Datetime):
        unit = getattr(dtype, "time_unit", "us")
        zone = getattr(dtype, "time_zone", None)
        return pl.Datetime(unit, zone) if not isinstance(dtype, type) else pl.Datetime
    if isinstance_or_issubclass(dtype, dtypes.Duration):
        unit = getattr(dtype, "time_unit", "us")
        return pl.Duration(unit) if not isinstance(dtype, type) else pl.Duration
    name = dtype.__name__ if isinstance(dtype, type) else type(dtype).__name__
    mapped = getattr(pl, name, None)
    if mapped is None:
        raise TypeError(f"Platelet has no type {dtype}")
    return mapped


def evaluate_exprs(frame, *exprs):
    """Native Platelet expressions, aliased to the names Narwhals expects."""
    out = []
    for expr in exprs:
        natives = expr(frame)
        names = expr._evaluate_output_names(frame)
        aliases = expr._alias_output_names(names) if expr._alias_output_names is not None else names
        if len(aliases) != len(natives):
            raise AssertionError(f"got names {aliases} for {len(natives)} expressions")
        out.extend(native.alias(alias) for native, alias in zip(natives, aliases, strict=True))
    return out


def ensure_path_source(source):
    if isinstance(source, str):
        return source
    raise TypeError(
        "Platelet reads a path, the bytes of a file, or an open file; "
        "Narwhals passed a file-like object this plugin does not take"
    )


def window_args(partition_by, order_by):
    keys = list(partition_by) if partition_by else []
    order = list(order_by) if order_by else None
    return keys, order
