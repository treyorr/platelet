"""The functions that expressions start from, and `concat`.

Several names here are those of builtins, which this module therefore can't use."""

from __future__ import annotations

from . import _plan
from ._args import flat, refuse, selected
from ._errors import UnsupportedError
from ._expr import Expr, When, make
from ._frame import DataFrame
from ._types import DataType

TYPE_CHECKING = False
if TYPE_CHECKING:
    from typing import Any, Iterable


class Col:
    """The column called `name`: `pl.col("name")`, or `pl.col.name`."""

    __slots__ = ()

    def __call__(self, name: str) -> Expr:
        if not isinstance(name, str):
            raise refuse("col", "one column name", name, polars=isinstance(name, (list, tuple, DataType)))
        return make(_plan.column(name))

    def __getattr__(self, name: str) -> Expr:
        # What Python, pickle, copy, inspect and IPython probe for isn't a column.
        if name.startswith("__") and name.endswith("__") or name.startswith(("_ipython_", "_repr_")):
            raise AttributeError(name)
        return self(name)

    def __repr__(self) -> str:
        return '<platelet.col: pl.col("name") or pl.col.name>'


col = Col()


def sum(*names: str) -> Expr:
    """The total of the column called `name`: `pl.col(name).sum()`."""
    return _one_column("sum", names).sum()


def mean(*names: str) -> Expr:
    """The average of the column called `name`: `pl.col(name).mean()`."""
    return _one_column("mean", names).mean()


def min(*names: str) -> Expr:
    """The smallest value of the column called `name`: `pl.col(name).min()`."""
    return _one_column("min", names).min()


def max(*names: str) -> Expr:
    """The largest value of the column called `name`: `pl.col(name).max()`."""
    return _one_column("max", names).max()


def _one_column(what, names) -> Expr:
    """Polars takes several names and patterns here, which give several columns."""
    names = flat(names)
    if not names:
        raise TypeError(f"{what} takes a column name")
    if names[1:]:
        raise UnsupportedError(f"{what} takes one column name for now, not several")
    if not isinstance(name := names[0], str):
        raise refuse(what, "a column name", name, polars=isinstance(name, DataType))
    if name == "*" or name.startswith("^") and name.endswith("$"):
        raise UnsupportedError(f"{what} takes one column name for now, not the pattern {name!r}")
    return col(name)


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
