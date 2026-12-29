"""Narwhals-compliant expressions over Platelet expressions."""

from __future__ import annotations

import operator
from typing import Any

from narwhals import Implementation

from ._utils import narwhals_to_native_dtype, window_args


class PlateletExpr:
    _implementation = Implementation.UNKNOWN

    def __init__(self, call, *, evaluate_output_names, alias_output_names, version, window=None):
        self._call = call
        self._evaluate_output_names = evaluate_output_names
        self._alias_output_names = alias_output_names
        self._version = version
        self._window = window
        self._opt_metadata = None
        self._literal = None

    def __call__(self, frame):
        return self._call(frame)

    def __narwhals_expr__(self):
        return self

    def __narwhals_namespace__(self):
        from ._namespace import PlateletNamespace

        return PlateletNamespace(version=self._version)

    @property
    def _metadata(self):
        if self._opt_metadata is None:
            raise AssertionError("_opt_metadata is None")
        return self._opt_metadata

    def _with(self, call, *, evaluate_output_names=None, alias_output_names=False, window=None):
        return PlateletExpr(
            call,
            evaluate_output_names=self._evaluate_output_names if evaluate_output_names is None else evaluate_output_names,
            alias_output_names=self._alias_output_names if alias_output_names is False else alias_output_names,
            version=self._version,
            window=self._window if window is None else window,
        )

    def _unary(self, fn):
        return self._with(lambda frame: [fn(expr) for expr in self(frame)])

    def _binary(self, fn, other):
        def call(frame):
            rhs = other(frame)
            lefts = self(frame)
            if len(rhs) == 1:
                return [fn(left, rhs[0]) for left in lefts]
            if len(lefts) == 1:
                return [fn(lefts[0], right) for right in rhs]
            return [fn(left, right) for left, right in zip(lefts, rhs, strict=True)]

        return self._with(call)

    @classmethod
    def from_column_names(cls, evaluate_column_names, /, *, context):
        import platelet as pl

        def call(frame):
            return [pl.col(name) for name in evaluate_column_names(frame)]

        return cls(call, evaluate_output_names=evaluate_column_names, alias_output_names=None, version=context._version)

    @classmethod
    def from_column_indices(cls, *column_indices: int, context):
        import platelet as pl

        def names(frame):
            columns = frame.columns
            return [columns[i] for i in column_indices]

        def call(frame):
            return [pl.col(name) for name in names(frame)]

        return cls(call, evaluate_output_names=names, alias_output_names=None, version=context._version)

    def broadcast(self):
        return self

    def alias(self, name: str):
        def aliases(names):
            if len(names) != 1:
                raise ValueError(f"alias needs one output, not {names}")
            return [name]

        return self._with(self._call, alias_output_names=aliases)

    @property
    def name(self):
        return _Name(self)

    def _with_alias_output_names(self, func):
        current = self._alias_output_names
        if func is None:
            aliases = None
        elif current is None:
            aliases = func
        else:
            aliases = lambda names: func(current(names))
        return self._with(self._call, alias_output_names=aliases)

    def __add__(self, other):
        return self._binary(operator.add, other)

    def __radd__(self, other):
        return self._binary(lambda left, right: right + left, other)

    def __sub__(self, other):
        return self._binary(operator.sub, other)

    # `10 - x` has the name of its left side, as in every other backend. Without it with_columns would replace x.
    def __rsub__(self, other):
        return self._binary(lambda left, right: right - left, other).alias("literal")

    def __mul__(self, other):
        return self._binary(operator.mul, other)

    def __rmul__(self, other):
        return self._binary(lambda left, right: right * left, other)

    def __truediv__(self, other):
        return self._binary(operator.truediv, other)

    def __rtruediv__(self, other):
        return self._binary(lambda left, right: right / left, other).alias("literal")

    def __floordiv__(self, other):
        return self._binary(operator.floordiv, other)

    def __rfloordiv__(self, other):
        return self._binary(lambda left, right: right // left, other).alias("literal")

    def __mod__(self, other):
        return self._binary(operator.mod, other)

    def __rmod__(self, other):
        return self._binary(lambda left, right: right % left, other).alias("literal")

    def __eq__(self, other):
        return self._binary(operator.eq, other)

    def __ne__(self, other):
        return self._binary(operator.ne, other)

    def __lt__(self, other):
        return self._binary(operator.lt, other)

    def __le__(self, other):
        return self._binary(operator.le, other)

    def __gt__(self, other):
        return self._binary(operator.gt, other)

    def __ge__(self, other):
        return self._binary(operator.ge, other)

    def __and__(self, other):
        return self._binary(operator.and_, other)

    def __rand__(self, other):
        return self._binary(lambda left, right: right & left, other)

    def __or__(self, other):
        return self._binary(operator.or_, other)

    def __ror__(self, other):
        return self._binary(lambda left, right: right | left, other)

    def __invert__(self):
        return self._unary(operator.invert)

    def __neg__(self):
        return self._unary(operator.neg)

    def abs(self):
        return self._unary(lambda expr: expr.abs())

    def sum(self):
        return self._unary(lambda expr: expr.sum())

    def mean(self):
        return self._unary(lambda expr: expr.mean())

    def min(self):
        return self._unary(lambda expr: expr.min())

    def max(self):
        return self._unary(lambda expr: expr.max())

    def count(self):
        return self._unary(lambda expr: expr.count())

    def len(self):
        return self._unary(lambda expr: expr.len())

    def n_unique(self):
        return self._unary(lambda expr: expr.n_unique())

    def median(self):
        return self._unary(lambda expr: expr.median())

    def first(self, order_by=()):
        if order_by:
            raise NotImplementedError("first(order_by=) is not supported for Platelet")
        return self._unary(lambda expr: expr.first())

    def last(self, order_by=()):
        if order_by:
            raise NotImplementedError("last(order_by=) is not supported for Platelet")
        return self._unary(lambda expr: expr.last())

    def std(self, *, ddof: int = 1):
        return self._unary(lambda expr: expr.std(ddof))

    def var(self, *, ddof: int = 1):
        return self._unary(lambda expr: expr.var(ddof))

    def quantile(self, quantile: float, interpolation: str):
        return self._unary(lambda expr: expr.quantile(quantile, interpolation))

    def unique(self):
        return self._unary(lambda expr: expr.unique())

    def filter(self, *predicates):
        def call(frame):
            preds = [p for pred in predicates for p in (pred(frame) if hasattr(pred, "__narwhals_expr__") else [pred])]
            return [expr.filter(*preds) for expr in self(frame)]

        return self._with(call)

    def is_null(self):
        return self._unary(lambda expr: expr.is_null())

    def is_nan(self):
        return self._unary(lambda expr: expr.is_nan())

    def is_in(self, other):
        values = other
        if hasattr(other, "__narwhals_expr__"):
            raise NotImplementedError("is_in of an expression is not supported for Platelet")
        return self._unary(lambda expr: expr.is_in(values))

    def is_between(self, lower_bound, upper_bound, closed: str = "both"):
        def bound(value, frame):
            return value(frame)[0] if hasattr(value, "__narwhals_expr__") else value

        def call(frame):
            lo, hi = bound(lower_bound, frame), bound(upper_bound, frame)
            return [expr.is_between(lo, hi, closed) for expr in self(frame)]

        return self._with(call)

    def fill_null(self, value=None, strategy=None, limit=None):
        if strategy == "forward":
            return self._unary(lambda expr: expr.forward_fill(limit))
        if strategy == "backward":
            return self._unary(lambda expr: expr.backward_fill(limit))
        if strategy is not None:
            raise NotImplementedError(f"fill_null strategy {strategy!r} is not supported for Platelet")
        if limit is not None:
            raise NotImplementedError("fill_null limit without a strategy is not supported for Platelet")

        def call(frame):
            fill = value(frame)[0] if hasattr(value, "__narwhals_expr__") else value
            return [expr.fill_null(fill) for expr in self(frame)]

        return self._with(call)

    def fill_nan(self, value):
        def call(frame):
            fill = value(frame)[0] if hasattr(value, "__narwhals_expr__") else value
            return [expr.fill_nan(fill) for expr in self(frame)]

        return self._with(call)

    def clip(self, lower_bound=None, upper_bound=None):
        def bound(value, frame):
            if value is None:
                return None
            return value(frame)[0] if hasattr(value, "__narwhals_expr__") else value

        def call(frame):
            lo, hi = bound(lower_bound, frame), bound(upper_bound, frame)
            return [expr.clip(lo, hi) for expr in self(frame)]

        return self._with(call)

    def clip_lower(self, lower_bound):
        return self.clip(lower_bound, None)

    def clip_upper(self, upper_bound):
        return self.clip(None, upper_bound)

    def round(self, decimals: int = 0):
        return self._unary(lambda expr: expr.round(decimals))

    def cast(self, dtype):
        native = narwhals_to_native_dtype(dtype, self._version)
        return self._unary(lambda expr: expr.cast(native))

    def over(self, partition_by, order_by):
        keys, order = window_args(partition_by, order_by)

        def call(frame):
            return [expr.over(*keys, order_by=order) for expr in self(frame)]

        return self._with(call)

    def shift(self, n: int):
        return self._unary(lambda expr: expr.shift(n))

    def diff(self):
        return self._unary(lambda expr: expr.diff())

    def cum_sum(self, *, reverse: bool = False):
        if reverse:
            raise NotImplementedError("cum_sum(reverse=True) is not supported for Platelet")
        return self._unary(lambda expr: expr.cum_sum())

    def cum_min(self, *, reverse: bool = False):
        if reverse:
            raise NotImplementedError("cum_min(reverse=True) is not supported for Platelet")
        return self._unary(lambda expr: expr.cum_min())

    def cum_max(self, *, reverse: bool = False):
        if reverse:
            raise NotImplementedError("cum_max(reverse=True) is not supported for Platelet")
        return self._unary(lambda expr: expr.cum_max())

    def cum_count(self, *, reverse: bool = False):
        if reverse:
            raise NotImplementedError("cum_count(reverse=True) is not supported for Platelet")
        return self._unary(lambda expr: expr.cum_count())

    def rank(self, method: str = "average", *, descending: bool = False):
        return self._unary(lambda expr: expr.rank(method, descending=descending))

    def rolling_sum(self, window_size: int, *, min_samples: int, center: bool = False):
        return self._unary(lambda expr: expr.rolling_sum(window_size, min_samples=min_samples, center=center))

    def rolling_mean(self, window_size: int, *, min_samples: int, center: bool = False):
        return self._unary(lambda expr: expr.rolling_mean(window_size, min_samples=min_samples, center=center))

    @property
    def str(self):
        return _String(self)

    @property
    def dt(self):
        return _DateTime(self)

    def all(self):
        raise NotImplementedError("Expr.all is not supported for Platelet")

    def any(self):
        raise NotImplementedError("Expr.any is not supported for Platelet")

    def any_value(self, *, ignore_nulls: bool):
        raise NotImplementedError("Expr.any_value is not supported for Platelet")

    def null_count(self):
        raise NotImplementedError("Expr.null_count is not supported for Platelet")

    def drop_nulls(self):
        raise NotImplementedError("Expr.drop_nulls is not supported for Platelet")


class _Name:
    def __init__(self, expr: PlateletExpr):
        self._expr = expr

    def keep(self):
        return self._expr

    def map(self, fn):
        return self._expr._with_alias_output_names(lambda names: [fn(name) for name in names])

    def prefix(self, prefix: str):
        return self.map(lambda name: f"{prefix}{name}")

    def suffix(self, suffix: str):
        return self.map(lambda name: f"{name}{suffix}")

    def to_lowercase(self):
        return self.map(str.lower)

    def to_uppercase(self):
        return self.map(str.upper)


class _String:
    def __init__(self, expr: PlateletExpr):
        self._expr = expr

    def _text(self, fn):
        return self._expr._unary(fn)

    def _pattern(self, pattern):
        if isinstance(pattern, str):
            return pattern
        if hasattr(pattern, "__narwhals_expr__") and isinstance(getattr(pattern, "_literal", None), str):
            return pattern._literal
        raise TypeError("Platelet string patterns must be a literal text")

    def contains(self, pattern, *, literal: bool = False):
        pattern = self._pattern(pattern)
        return self._text(lambda expr: expr.str.contains(pattern, literal=literal))

    def starts_with(self, prefix):
        prefix = self._pattern(prefix)
        return self._text(lambda expr: expr.str.starts_with(prefix))

    def ends_with(self, suffix):
        suffix = self._pattern(suffix)
        return self._text(lambda expr: expr.str.ends_with(suffix))

    def replace(self, value, *, pattern, literal: bool = False, n: int = 1):
        if n != 1:
            raise NotImplementedError("str.replace replaces the first match only")
        pattern, value = self._pattern(pattern), self._pattern(value)
        return self._text(lambda expr: expr.str.replace(pattern, value, literal=literal))

    def replace_all(self, value, *, pattern, literal: bool = False):
        pattern, value = self._pattern(pattern), self._pattern(value)
        return self._text(lambda expr: expr.str.replace_all(pattern, value, literal=literal))

    def slice(self, offset: int, length: int | None = None):
        return self._text(lambda expr: expr.str.slice(offset, length))

    def to_lowercase(self):
        return self._text(lambda expr: expr.str.to_lowercase())

    def to_uppercase(self):
        return self._text(lambda expr: expr.str.to_uppercase())

    def strip_chars(self, characters: str | None = None):
        return self._text(lambda expr: expr.str.strip_chars(characters))

    def len_chars(self):
        return self._text(lambda expr: expr.str.len_chars())

    def to_date(self, format: str | None = None):
        return self._text(lambda expr: expr.str.to_date(format))

    def to_datetime(self, format: str | None = None):
        return self._text(lambda expr: expr.str.to_datetime(format))


class _DateTime:
    def __init__(self, expr: PlateletExpr):
        self._expr = expr

    def year(self):
        return self._expr._unary(lambda expr: expr.dt.year())

    def month(self):
        return self._expr._unary(lambda expr: expr.dt.month())

    def day(self):
        return self._expr._unary(lambda expr: expr.dt.day())

    def hour(self):
        return self._expr._unary(lambda expr: expr.dt.hour())

    def weekday(self):
        return self._expr._unary(lambda expr: expr.dt.weekday())

    def truncate(self, every: str):
        return self._expr._unary(lambda expr: expr.dt.truncate(every))
