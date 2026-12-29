"""Narwhals namespace for Platelet."""

from __future__ import annotations

from typing import Any

from narwhals import Implementation
from narwhals.compliant import CompliantNamespace

from ._dataframe import PlateletLazyFrame
from ._expr import PlateletExpr
from ._utils import ensure_path_source, narwhals_to_native_dtype


class PlateletNamespace(CompliantNamespace[PlateletLazyFrame, PlateletExpr]):
    _implementation = Implementation.UNKNOWN

    def __init__(self, *, version):
        self._version = version

    @property
    def _expr(self):
        return PlateletExpr

    @property
    def _lazyframe(self):
        return PlateletLazyFrame

    @property
    def selectors(self):
        raise NotImplementedError("selectors are not supported for Platelet")

    def is_native(self, obj) -> bool:
        import platelet

        return isinstance(obj, platelet.DataFrame)

    def from_native(self, native_object):
        return PlateletLazyFrame(native_object, version=self._version)

    def lit(self, value: Any, dtype):
        import platelet as pl

        if value is None and dtype is None:
            raise TypeError("a None by itself has no type; give nw.lit(None, dtype=...) a type")

        def names(_frame):
            return ["literal"]

        def call(_frame):
            expr = pl.lit(value)
            if dtype is not None:
                expr = expr.cast(narwhals_to_native_dtype(dtype, self._version))
            return [expr]

        literal = PlateletExpr(call, evaluate_output_names=names, alias_output_names=None, version=self._version)
        literal._literal = value
        return literal

    def len(self):
        import platelet as pl

        def names(_frame):
            return ["len"]

        def call(_frame):
            return [pl.len()]

        return PlateletExpr(call, evaluate_output_names=names, alias_output_names=None, version=self._version)

    def coalesce(self, *exprs: PlateletExpr):
        import platelet as pl

        def call(frame):
            natives = [native for expr in exprs for native in expr(frame)]
            return [pl.coalesce(*natives)]

        return PlateletExpr(
            call,
            evaluate_output_names=exprs[0]._evaluate_output_names,
            alias_output_names=exprs[0]._alias_output_names,
            version=self._version,
        )

    def when_then(self, predicate: PlateletExpr, then: PlateletExpr, otherwise: PlateletExpr | None = None):
        import platelet as pl

        def call(frame):
            cond = frame._evaluate_single_output_expr(predicate)
            yes = frame._evaluate_single_output_expr(then)
            branch = pl.when(cond).then(yes)
            if otherwise is None:
                return [branch]
            return [branch.otherwise(frame._evaluate_single_output_expr(otherwise))]

        return PlateletExpr(
            call,
            evaluate_output_names=then._evaluate_output_names,
            alias_output_names=then._alias_output_names,
            version=self._version,
        )

    def concat(self, items, *, how: str):
        import platelet as pl

        frames = [item.native for item in items]
        if how != "vertical":
            raise NotImplementedError(f"concat how={how!r} is not supported for Platelet")
        first = next(iter(items))
        return first._with_native(pl.concat(frames))

    def scan_csv(self, source, *, separator: str = ",", **kwds):
        import platelet as pl

        path = ensure_path_source(source)
        return self.from_native(pl.scan_csv(path, separator=separator, **kwds))

    def scan_parquet(self, source, **kwds):
        import platelet as pl

        path = ensure_path_source(source)
        return self.from_native(pl.scan_parquet(path, **kwds))

    def _horizontal(self, exprs, op, fill=None):
        def call(frame):
            cols = [native for expr in exprs for native in expr(frame)]
            if fill is not None:
                cols = [col.fill_null(fill) for col in cols]
            result = cols[0]
            for col in cols[1:]:
                result = op(result, col)
            return [result]

        return PlateletExpr(
            call,
            evaluate_output_names=exprs[0]._evaluate_output_names,
            alias_output_names=exprs[0]._alias_output_names,
            version=self._version,
        )

    def all_horizontal(self, *exprs, ignore_nulls: bool):
        return self._horizontal(exprs, lambda left, right: left & right, True if ignore_nulls else None)

    def any_horizontal(self, *exprs, ignore_nulls: bool):
        return self._horizontal(exprs, lambda left, right: left | right, False if ignore_nulls else None)

    def sum_horizontal(self, *exprs):
        return self._horizontal(exprs, lambda left, right: left + right, 0)

    def mean_horizontal(self, *exprs):
        raise NotImplementedError("mean_horizontal is not supported for Platelet")

    def min_horizontal(self, *exprs):
        import platelet as pl

        def smaller(left, right):
            return pl.when(left.is_null()).then(right).when(right.is_null()).then(left).when(left < right).then(left).otherwise(right)

        return self._horizontal(exprs, smaller)

    def max_horizontal(self, *exprs):
        import platelet as pl

        def larger(left, right):
            return pl.when(left.is_null()).then(right).when(right.is_null()).then(left).when(left > right).then(left).otherwise(right)

        return self._horizontal(exprs, larger)

    def concat_str(self, *exprs, separator: str, ignore_nulls: bool):
        raise NotImplementedError("concat_str is not supported for Platelet")

    def corr(self, a, b, *, method):
        raise NotImplementedError("corr is not supported for Platelet")

    def cov(self, a, b, *, ddof: int):
        raise NotImplementedError("cov is not supported for Platelet")
