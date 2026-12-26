"""Methods of a frame that are other steps put together. Imported only when one of them is called."""

from __future__ import annotations

from . import _plan
from ._args import a_number, a_text, flat
from ._errors import DuplicateColumnError, UnsupportedError
from ._types import Float64, Int64, String

WHOLE = {"Int8", "Int16", "Int32", "Int64", "UInt8", "UInt16", "UInt32", "UInt64"}
FLOATS = {"Float32", "Float64"}


def right_join(ours, theirs, left, right, suffix, nulls_equal, validate):
    """The left join of `theirs` with `ours`, with the columns of `ours` first and without its keys, which `theirs` has too."""
    if validate != "m:m":
        raise UnsupportedError('join can\'t validate how="right" yet\n  join the other way around: other.join(this, how="left")')
    a_text("suffix", suffix)
    keys = {k for k in left if k[0] == 1}
    mine = [c for c in ours.columns if _plan.column(c) not in keys]
    names = theirs.columns
    mark = "_left"
    while any(c + mark in names or c + mark in mine for c in mine):
        mark += "_"
    both = theirs._then("join", [ours._as_node(), *right, *left], ["left", mark, nulls_equal, validate], [ours])
    return both._then("select", [_named(c + mark if c in names else c, c) for c in mine] + [_named(c, c + suffix if c in mine else c) for c in names])


def _named(column, name):
    node = _plan.column(column)
    return node if name == column else _plan.call("alias", [node], [name])


def unpivot(f, on, index, variable, value):
    from ._functions import col, concat, lit

    index = [] if index is None else _columns("unpivot", index)
    on = [c for c in f.columns if c not in index] if on is None else _columns("unpivot", on)
    if not on:
        raise ValueError("unpivot needs a column to take values from")
    schema = f.select(on).schema  # says which column isn't there
    kinds = {schema[c].name for c in on}
    # Integers beside floats become floats, as in arithmetic.
    mixed = kinds & WHOLE and kinds & FLOATS and kinds <= WHOLE | FLOATS
    return concat([f.select(*index, lit(c).alias(variable), (col(c).cast(Float64) if mixed else col(c)).alias(value)) for c in on])


def _columns(what, names):
    return list(dict.fromkeys(a_text(what, c, "column names") for c in flat([names])))


def describe(f, percentiles):
    from ._frame import DataFrame
    from ._functions import col

    shares = [] if percentiles is None else sorted({a_number("percentiles", p) for p in flat([percentiles])})
    labels = ["count", "null_count", "mean", "std", "min", *(f"{p * 100:g}%" for p in shares), "max"]
    schema = f.schema
    if not schema:
        raise TypeError("describe needs a frame with columns")
    if "statistic" in schema:
        raise DuplicateColumnError('describe names its first column "statistic", which this frame has too\n  rename it first')
    asked = {}
    for i, (name, ty) in enumerate(schema.items()):
        c, number = col(name), ty.name in WHOLE | FLOATS
        values = c.cast(Int64) if ty.name == "Boolean" else c
        asked[f"{i} count"], asked[f"{i} null_count"] = c.count(), c.is_null().sum()
        asked[f"{i} min"], asked[f"{i} max"] = values.min(), values.max()
        if ty.name != "String":
            asked[f"{i} mean"] = values.mean()
        if number:
            asked[f"{i} std"] = c.std()
        if ty.name not in ("String", "Boolean"):
            asked.update({f"{i} {label}": c.quantile(p) for label, p in zip(labels[5:-1], shares)})
    got = f.select(**asked).rows(named=True)[0]
    out = {"statistic": labels}
    for i, (name, ty) in enumerate(schema.items()):
        row = [got.get(f"{i} {label}") for label in labels]
        text = ty.name not in WHOLE | FLOATS | {"Boolean"}
        out[name] = [None if v is None else str(v) if text else float(v) for v in row]
    return DataFrame(out, schema={"statistic": String, **{n: Float64 if ty.name in WHOLE | FLOATS | {"Boolean"} else String for n, ty in schema.items()}})
