"""Expressions: nodes of a plan. The engine gives them meaning."""

from __future__ import annotations

from . import _plan
from ._args import a_flag, a_length, a_number, a_text, an_int, flat, is_expr, refuse, selected, value
from ._types import DataType

TYPE_CHECKING = False
if TYPE_CHECKING:
    from typing import Any, Iterable


class Expr:
    """What to compute from the columns of a frame. Start from `pl.col`, `pl.lit`, `pl.when` or `pl.len`."""

    __slots__ = ("_node",)
    __hash__ = None  # == makes an expression
    __array_ufunc__ = None  # numpy leaves operators to us

    _node: bytes

    def __init__(self) -> None:
        raise TypeError("expressions start with pl.col(name), pl.lit(value), pl.when(condition) or pl.len()")

    def _then(self, name: str, *args: bytes, options=()) -> Expr:
        return make(_plan.call(name, (self._node, *args), options))

    # --- Naming and types

    def alias(self, name: str) -> Expr:
        """The same values under another name."""
        return self._then("alias", options=[a_text("alias", name, "a name")])

    def cast(self, dtype: DataType, *, strict: bool = True) -> Expr:
        """The values as another type. One that doesn't fit raises, or becomes null if `strict` is False."""
        if not isinstance(dtype, DataType):
            raise refuse("cast", "a type such as pl.Int64", dtype, polars=isinstance(dtype, type))
        return self._then("cast", options=[dtype.name, a_flag("strict", strict), dtype.note])

    # --- Operators

    def __add__(self, other: Any) -> Expr:
        return self._then("add", value(other))

    def __radd__(self, other: Any) -> Expr:
        return make(_plan.call("add", (value(other), self._node)))

    def __sub__(self, other: Any) -> Expr:
        return self._then("sub", value(other))

    def __rsub__(self, other: Any) -> Expr:
        return make(_plan.call("sub", (value(other), self._node)))

    def __mul__(self, other: Any) -> Expr:
        return self._then("mul", value(other))

    def __rmul__(self, other: Any) -> Expr:
        return make(_plan.call("mul", (value(other), self._node)))

    def __truediv__(self, other: Any) -> Expr:
        return self._then("truediv", value(other))

    def __rtruediv__(self, other: Any) -> Expr:
        return make(_plan.call("truediv", (value(other), self._node)))

    def __floordiv__(self, other: Any) -> Expr:
        return self._then("floordiv", value(other))

    def __rfloordiv__(self, other: Any) -> Expr:
        return make(_plan.call("floordiv", (value(other), self._node)))

    def __mod__(self, other: Any) -> Expr:
        return self._then("mod", value(other))

    def __rmod__(self, other: Any) -> Expr:
        return make(_plan.call("mod", (value(other), self._node)))

    def __neg__(self) -> Expr:
        return self._then("neg")

    def __eq__(self, other: Any) -> Expr:  # type: ignore[override]
        return self._then("eq", value(other))

    def __ne__(self, other: Any) -> Expr:  # type: ignore[override]
        return self._then("ne", value(other))

    def __lt__(self, other: Any) -> Expr:
        return self._then("lt", value(other))

    def __le__(self, other: Any) -> Expr:
        return self._then("le", value(other))

    def __gt__(self, other: Any) -> Expr:
        return self._then("gt", value(other))

    def __ge__(self, other: Any) -> Expr:
        return self._then("ge", value(other))

    def __and__(self, other: Any) -> Expr:
        return self._then("and", value(other))

    def __rand__(self, other: Any) -> Expr:
        return make(_plan.call("and", (value(other), self._node)))

    def __or__(self, other: Any) -> Expr:
        return self._then("or", value(other))

    def __ror__(self, other: Any) -> Expr:
        return make(_plan.call("or", (value(other), self._node)))

    def __invert__(self) -> Expr:
        return self._then("not")

    def not_(self) -> Expr:
        """The opposite of a Boolean, as `~` gives."""
        return self._then("not")

    def __bool__(self) -> bool:
        raise TypeError(
            "an expression is neither true nor false until a query runs\n"
            "  combine conditions with & | ~, not with and, or, not, and use is_between() for a < x < b")

    # --- Aggregates

    def sum(self) -> Expr:
        """The total of the values. Nulls are skipped; no values add up to 0."""
        return self._then("sum")

    def mean(self) -> Expr:
        """The average of the values, without nulls."""
        return self._then("mean")

    def min(self) -> Expr:
        """The smallest value."""
        return self._then("min")

    def max(self) -> Expr:
        """The largest value. NaN is larger than any other float."""
        return self._then("max")

    def count(self) -> Expr:
        """How many values aren't null."""
        return self._then("count")

    def len(self) -> Expr:
        """How many values there are, nulls included."""
        return self._then("len")

    def filter(self, *predicates: Any) -> Expr:
        """The values where every predicate is true, for an aggregate: `pl.col("a").filter(pl.col("b") > 0).sum()`."""
        return self._then("filter", _all("filter", predicates))

    def unique(self) -> Expr:
        """The different values, in the order they first appear. It has to be all of a `select`."""
        return self._then("unique")

    def n_unique(self) -> Expr:
        """How many different values there are. Null is one of them."""
        return self._then("n_unique")

    def std(self, ddof: int = 1) -> Expr:
        """The standard deviation, dividing by the number of values less `ddof`."""
        return self._then("std", options=[a_length("ddof", ddof)])

    def var(self, ddof: int = 1) -> Expr:
        """The variance, dividing by the number of values less `ddof`."""
        return self._then("var", options=[a_length("ddof", ddof)])

    def median(self) -> Expr:
        """The middle value, or the average of the two in the middle."""
        return self._then("median")

    def quantile(self, quantile: float, interpolation: str = "linear") -> Expr:
        """The value below which this share of the values lies, between 0 and 1, interpolated linearly."""
        if a_text("interpolation", interpolation) != "linear":
            raise refuse_choice("quantile interpolates", "linear", interpolation, ("nearest", "higher", "lower", "midpoint", "equiprobable"))
        return self._then("quantile", options=[a_number("quantile", quantile)])

    def first(self) -> Expr:
        """The first value, which may be null."""
        return self._then("first")

    def last(self) -> Expr:
        """The last value, which may be null."""
        return self._then("last")

    # --- Missing values and membership

    def is_null(self) -> Expr:
        """Whether a value is missing."""
        return self._then("is_null")

    def is_not_null(self) -> Expr:
        """Whether there is a value."""
        return self._then("is_not_null")

    def is_nan(self) -> Expr:
        """Whether a float is NaN."""
        return self._then("is_nan")

    def is_in(self, other: Iterable[Any]) -> Expr:
        """Whether the value is one of these."""
        if isinstance(other, (str, bytes)) or not hasattr(type(other), "__iter__"):
            raise refuse("is_in", "a list of values", other, polars=is_expr(other))
        return self._then("is_in", options=other.tolist() if hasattr(other, "dtype") and other.dtype.kind not in "Mm" else other)

    def is_between(self, lower_bound: Any, upper_bound: Any, closed: str = "both") -> Expr:
        """Whether the value lies between two others. `closed` says which ends count: "both", "left", "right" or "none"."""
        return self._then("is_between", value(lower_bound), value(upper_bound), options=[a_text("closed", closed)])

    def fill_null(self, value: Any) -> Expr:
        """This value or column wherever there is a null."""
        return self._then("fill_null", _value(value))

    def fill_nan(self, value: Any) -> Expr:
        """This value or column wherever there is a NaN. `fill_nan(None)` turns NaN into null."""
        return self._then("fill_nan", _value(value))

    # --- Numbers

    def abs(self) -> Expr:
        """The value without its sign."""
        return self._then("abs")

    def round(self, decimals: int = 0) -> Expr:
        """The value rounded to this many decimals, halves to the even neighbour."""
        return self._then("round", options=[a_length("decimals", decimals)])

    def clip(self, lower_bound: Any = None, upper_bound: Any = None) -> Expr:
        """The value, or the bound that it exceeds."""
        return self._then("clip", value(lower_bound), value(upper_bound))

    # --- Windows

    def over(self, *partition_by: str | Expr | Iterable[str | Expr], order_by: str | Expr | Iterable[str | Expr] | None = None,
             descending: bool = False, nulls_last: bool = False) -> Expr:
        """The expression computed for each group of rows with the same keys, with a result on every row. Functions that depend on the order of rows
        take them in the order of `order_by`, or as they lie. Without keys all rows are one group."""
        order = [] if order_by is None else [selected(v) for v in flat((order_by,))]
        keys = [selected(v) for v in flat(partition_by) if v is not None]
        if not keys and not order:
            raise TypeError("over takes a key, or order_by")
        return self._then("over", *keys, *order, options=[len(order), a_flag("descending", descending), a_flag("nulls_last", nulls_last)])

    def shift(self, n: int = 1, *, fill_value: Any = None) -> Expr:
        """The value `n` rows earlier, or later if `n` is negative."""
        return self._then("shift", value(fill_value), options=[an_int("shift", n)])

    def diff(self, n: int = 1) -> Expr:
        """The value less the one `n` rows earlier."""
        return self - self.shift(n)

    def pct_change(self, n: int = 1) -> Expr:
        """The change since the value `n` rows earlier, as a share of that value."""
        x = self / 1
        return (x - x.shift(n)) / x.shift(n)

    def forward_fill(self, limit: int | None = None) -> Expr:
        """The last value before it wherever there is a null, at most `limit` rows away."""
        return self._then("forward_fill", options=[None if limit is None else a_length("limit", limit)])

    def backward_fill(self, limit: int | None = None) -> Expr:
        """The next value after it wherever there is a null, at most `limit` rows away."""
        return self._then("backward_fill", options=[None if limit is None else a_length("limit", limit)])

    def cum_sum(self) -> Expr:
        """The total up to and including each row. A null stays null and adds nothing."""
        return self._then("cum_sum")

    def cum_min(self) -> Expr:
        """The smallest value up to and including each row. A null stays null."""
        return self._then("cum_min")

    def cum_max(self) -> Expr:
        """The largest value up to and including each row. A null stays null."""
        return self._then("cum_max")

    def cum_count(self) -> Expr:
        """How many values up to and including each row aren't null."""
        return self.is_not_null().cum_sum()

    def rolling_sum(self, window_size: int, *, min_samples: int | None = None, center: bool = False) -> Expr:
        """The total of this row and those before it, `window_size` in all, or of as many on both sides with `center=True`. Null if fewer than
        `min_samples` of them have a value, which is all of them by default."""
        return self._rolling("rolling_sum", window_size, min_samples, center)

    def rolling_mean(self, window_size: int, *, min_samples: int | None = None, center: bool = False) -> Expr:
        """The average of the last `window_size` rows. See `rolling_sum`."""
        return self._rolling("rolling_mean", window_size, min_samples, center)

    def rolling_min(self, window_size: int, *, min_samples: int | None = None, center: bool = False) -> Expr:
        """The smallest value of the last `window_size` rows. See `rolling_sum`."""
        return self._rolling("rolling_min", window_size, min_samples, center)

    def rolling_max(self, window_size: int, *, min_samples: int | None = None, center: bool = False) -> Expr:
        """The largest value of the last `window_size` rows. See `rolling_sum`."""
        return self._rolling("rolling_max", window_size, min_samples, center)

    def _rolling(self, name: str, size: int, least: int | None, center: bool) -> Expr:
        size = an_int("window_size", size)
        return self._then(name, options=[size, size if least is None else an_int("min_samples", least), a_flag("center", center)])

    def rank(self, method: str = "average", *, descending: bool = False) -> Expr:
        """The place in sorted order, from 1. `method` settles ties: "average", "min", "max", "dense" or "ordinal"."""
        return self._then("rank", options=[a_text("method", method), a_flag("descending", descending)])

    # --- Namespaces

    @property
    def str(self) -> Text:
        """Functions of text."""
        return Text(self)

    @property
    def dt(self) -> Time:
        """Functions of dates and times."""
        return Time(self)

    def __repr__(self) -> str:
        from ._show import expression

        return expression(self._node)


_value = value  # two methods have an argument of this name


def make(node: bytes) -> Expr:
    e = object.__new__(Expr)
    e._node = node
    return e


def _all(what: str, conditions) -> bytes:
    """One condition that holds where all of these do."""
    nodes = [value(c) for c in flat(conditions)]
    if not nodes:
        raise TypeError(f"{what} takes at least one condition")
    node = nodes[0]
    for other in nodes[1:]:
        node = _plan.call("and", (node, other))
    return node


def refuse_choice(what: str, ours: str, got: str, theirs=()) -> Exception:
    from ._errors import UnsupportedError

    return (UnsupportedError if got in theirs else ValueError)(f'{what} "{ours}" only, not {got!r}')


class Text:
    """What `Expr.str` offers."""

    __slots__ = ("_of",)

    def __init__(self, of: Expr) -> None:
        self._of = of

    def contains(self, pattern: str, *, literal: bool = False) -> Expr:
        """Whether a regular expression matches anywhere, or, with `literal=True`, whether the text occurs."""
        return self._of._then("str.contains", options=[a_text("contains", pattern), a_flag("literal", literal)])

    def starts_with(self, prefix: str) -> Expr:
        """Whether the text begins with this."""
        return self._of._then("str.starts_with", options=[a_text("starts_with", prefix)])

    def ends_with(self, suffix: str) -> Expr:
        """Whether the text ends with this."""
        return self._of._then("str.ends_with", options=[a_text("ends_with", suffix)])

    def replace(self, pattern: str, value: str, *, literal: bool = False) -> Expr:
        """The text with the first match of a regular expression replaced. `$1` in `value` is the first group."""
        return self._replace("str.replace", pattern, value, literal)

    def replace_all(self, pattern: str, value: str, *, literal: bool = False) -> Expr:
        """The text with every match of a regular expression replaced. `$1` in `value` is the first group."""
        return self._replace("str.replace_all", pattern, value, literal)

    def _replace(self, name, pattern, value, literal):
        what = name[4:]
        return self._of._then(name, options=[a_text(what, pattern), a_text(what, value), a_flag("literal", literal)])

    def slice(self, offset: int, length: int | None = None) -> Expr:
        """The characters from `offset` on, counted from the end if negative; at most `length` of them."""
        return self._of._then("str.slice", options=[an_int("slice", offset), None if length is None else a_length("length", length)])

    def to_lowercase(self) -> Expr:
        """The text in lower case."""
        return self._of._then("str.to_lowercase")

    def to_uppercase(self) -> Expr:
        """The text in upper case."""
        return self._of._then("str.to_uppercase")

    def strip_chars(self, characters: str | None = None) -> Expr:
        """The text without these characters at its ends; without whitespace if None."""
        return self._of._then("str.strip_chars", options=[None if characters is None else a_text("strip_chars", characters)])

    def len_chars(self) -> Expr:
        """The number of characters, that is, Unicode code points."""
        return self._of._then("str.len_chars")

    def to_date(self, format: str | None = None, *, strict: bool = True) -> Expr:
        """The text read as a date, such as `"%d/%m/%Y"`; without a format, as one of the usual ones. One that isn't a date raises, or becomes null if
        `strict` is False."""
        return self._of._then("str.to_date", options=[None if format is None else a_text("to_date", format), a_flag("strict", strict)])

    def to_datetime(self, format: str | None = None, *, strict: bool = True) -> Expr:
        """The text read as a `Datetime` without a time zone, such as `"%d/%m/%Y %H:%M"`; without a format, as `2024-01-02 03:04:05`, with a space or a
        `T`, up to nine digits of a second, without the seconds, or the date alone. One that isn't a time raises, or becomes null if `strict` is False."""
        return self._of._then("str.to_datetime", options=[None if format is None else a_text("to_datetime", format), a_flag("strict", strict)])


class Time:
    """What `Expr.dt` offers."""

    __slots__ = ("_of",)

    def __init__(self, of: Expr) -> None:
        self._of = of

    def year(self) -> Expr:
        """The year."""
        return self._of._then("dt.year")

    def month(self) -> Expr:
        """The month, from 1 to 12."""
        return self._of._then("dt.month")

    def day(self) -> Expr:
        """The day of the month, from 1."""
        return self._of._then("dt.day")

    def hour(self) -> Expr:
        """The hour, from 0 to 23."""
        return self._of._then("dt.hour")

    def weekday(self) -> Expr:
        """The day of the week, from 1 for Monday to 7 for Sunday."""
        return self._of._then("dt.weekday")

    def truncate(self, every: str) -> Expr:
        """The start of the period the time lies in, such as `"15m"`, `"1h"`, `"1d"`, `"1w"`, `"1mo"`, `"1q"` or `"1y"`."""
        return self._of._then("dt.truncate", options=[a_text("truncate", every)])


class When:
    """`pl.when(condition)`, which `then` completes."""

    __slots__ = ("_condition", "_before")

    def __init__(self, conditions, before=()) -> None:
        self._condition, self._before = _all("when", conditions), before

    def then(self, value: Any) -> Then:
        """The value where the condition holds. A string is a value, not a column."""
        return Then((*self._before, self._condition, _value(value)))


class Then(Expr):
    """An expression that `when` continues with another branch and `otherwise` ends. Without that, the rest is null."""

    __slots__ = ("_branches",)

    def __init__(self, branches) -> None:
        self._branches = branches
        self._node = _plan.call("when", (*branches, _plan.constant(None)))

    def when(self, *conditions: Any) -> When:
        """Another condition, for rows where none before it holds."""
        return When(conditions, self._branches)

    def otherwise(self, value: Any) -> Expr:
        """The value where no condition holds. A string is a value, not a column."""
        return make(_plan.call("when", (*self._branches, _value(value))))


Expr.__module__ = "platelet"
