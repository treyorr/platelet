"""The functions that expressions start from, and `concat`."""

from __future__ import annotations

from . import _plan
from ._args import flat, refuse, selected
from ._expr import Expr, When, make
from ._frame import DataFrame
from ._types import DataType

TYPE_CHECKING = False
if TYPE_CHECKING:
    from typing import Any, Iterable


def col(name: str) -> Expr:
    """The column called `name`."""
    if not isinstance(name, str):
        raise refuse("col", "one column name", name, polars=isinstance(name, (list, tuple, DataType)))
    return make(_plan.column(name))


def lit(value: Any) -> Expr:
    """A value rather than a column, such as the text in `pl.lit("big")`."""
    return value if isinstance(value, Expr) else make(_plan.constant(value))


def when(*conditions: Any) -> When:
    """Choose by row: `pl.when(condition).then(value).otherwise(other)`. Several conditions must all hold."""
    return When(conditions)


def len() -> Expr:
    """The number of rows."""
    return make(_plan.call("len"))


def coalesce(*exprs: str | Any) -> Expr:
    """The first of these that isn't null. A string names a column here."""
    return make(_plan.call("coalesce", map(selected, flat(exprs))))


def concat(items: Iterable[DataFrame]) -> DataFrame:
    """The rows of several frames with the same columns, one frame after the other."""
    if isinstance(items, DataFrame) or not hasattr(type(items), "__iter__"):
        raise refuse("concat", "a list of frames", items)
    frames = list(items)
    if not frames:
        raise ValueError("concat needs at least one frame")
    for f in frames:
        if not isinstance(f, DataFrame):
            raise refuse("concat", "a list of frames", f)
    return frames[0]._then("concat", [f._as_node() for f in frames[1:]], others=frames[1:]) if frames[1:] else frames[0]
