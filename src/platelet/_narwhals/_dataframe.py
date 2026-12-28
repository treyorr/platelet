"""Narwhals LazyFrame over a Platelet frame."""

from __future__ import annotations

from typing import Any

from narwhals import Implementation

from ._expr import PlateletExpr
from ._group_by import PlateletGroupBy
from ._utils import evaluate_exprs, native_to_narwhals_dtype


class PlateletLazyFrame:
    _implementation = Implementation.UNKNOWN

    def __init__(self, native_frame, *, version):
        self._native_frame = native_frame
        self._version = version

    @staticmethod
    def _is_native(obj) -> bool:
        import platelet

        return isinstance(obj, platelet.DataFrame)

    @classmethod
    def from_native(cls, data, /, *, context):
        return cls(data, version=context._version)

    def to_narwhals(self):
        return self._version.lazyframe(self, level="lazy")

    def __native_namespace__(self):
        import platelet

        return platelet

    def __narwhals_namespace__(self):
        from ._namespace import PlateletNamespace

        return PlateletNamespace(version=self._version)

    def __narwhals_lazyframe__(self):
        return self

    def _with_version(self, version):
        return PlateletLazyFrame(self._native_frame, version=version)

    def _with_native(self, frame):
        return PlateletLazyFrame(frame, version=self._version)

    @property
    def native(self):
        return self._native_frame

    def _iter_columns(self):
        import platelet as pl

        return (pl.col(name) for name in self.columns)

    def _evaluate_single_output_expr(self, expr: PlateletExpr):
        result = evaluate_exprs(self, expr)
        if len(result) != 1:
            raise ValueError("multi-output expressions are not allowed in this context")
        return result[0]

    @property
    def columns(self) -> list[str]:
        return self._native_frame.columns

    @property
    def schema(self) -> dict[str, Any]:
        return {name: native_to_narwhals_dtype(dtype, self._version) for name, dtype in self._native_frame.schema.items()}

    def collect_schema(self):
        return self.schema

    def simple_select(self, *column_names: str):
        return self._with_native(self._native_frame.select(*column_names))

    def select(self, *exprs):
        if not exprs:
            raise ValueError("select needs at least one expression")
        return self._with_native(self._native_frame.select(*evaluate_exprs(self, *exprs)))

    def aggregate(self, *exprs):
        return self.select(*exprs)

    def with_columns(self, *exprs):
        return self._with_native(self._native_frame.with_columns(*evaluate_exprs(self, *exprs)))

    def filter(self, predicate):
        return self._with_native(self._native_frame.filter(self._evaluate_single_output_expr(predicate)))

    def drop(self, columns, *, strict: bool = True):
        missing = [name for name in columns if name not in self.columns]
        if strict and missing:
            from narwhals.exceptions import ColumnNotFoundError

            raise ColumnNotFoundError(f"no column {missing[0]!r}")
        keep = [name for name in columns if name in self.columns]
        return self._with_native(self._native_frame.drop(*keep) if keep else self._native_frame)

    def drop_nulls(self, subset):
        import platelet as pl

        names = list(self.columns if subset is None else subset)
        frame = self._native_frame
        for name in names:
            frame = frame.filter(pl.col(name).is_not_null())
        return self._with_native(frame)

    def rename(self, mapping):
        return self._with_native(self._native_frame.rename(mapping))

    def head(self, n: int):
        return self._with_native(self._native_frame.head(n))

    def tail(self, n: int):
        return self._with_native(self._native_frame.tail(n))

    def sort(self, *by: str, descending: bool | list[bool], nulls_last: bool):
        if not by:
            return self
        return self._with_native(self._native_frame.sort(list(by), descending=descending, nulls_last=nulls_last))

    def unique(self, subset, *, keep: str, order_by):
        frame = self._native_frame
        if order_by:
            frame = frame.sort(list(order_by))
        keep_native = "first" if keep == "any" else keep
        return self._with_native(frame.unique(subset, keep=keep_native))

    def join(self, other, *, how: str, left_on, right_on, suffix: str):
        native_other = other.native
        if how == "cross":
            joined = self._native_frame.join(native_other, how="cross", suffix=suffix)
        else:
            joined = self._native_frame.join(native_other, how=how, left_on=list(left_on), right_on=list(right_on), suffix=suffix)
        return self._with_native(joined)

    def group_by(self, keys, *, drop_null_keys: bool):
        return PlateletGroupBy(self, keys, drop_null_keys=drop_null_keys)

    def unpivot(self, on, index, variable_name: str, value_name: str):
        return self._with_native(self._native_frame.unpivot(on, index=index, variable_name=variable_name, value_name=value_name))

    def collect(self, backend, **kwargs):
        collected = self._native_frame.collect()
        impl = getattr(backend, "value", backend)
        name = None if backend is None else str(getattr(backend, "name", backend)).lower()
        if backend is None or name in {None, "pyarrow", "arrow"} or impl is Implementation.PYARROW:
            import pyarrow as pa
            from narwhals._arrow.dataframe import ArrowDataFrame

            return ArrowDataFrame(pa.table(collected), version=self._version, validate_column_names=True, validate_backend_version=True)
        if name == "pandas" or impl is Implementation.PANDAS:
            import pyarrow as pa
            from narwhals._pandas_like.dataframe import PandasLikeDataFrame

            return PandasLikeDataFrame(
                pa.table(collected).to_pandas(),
                implementation=Implementation.PANDAS,
                validate_backend_version=True,
                version=self._version,
                validate_column_names=True,
            )
        if name == "polars" or impl is Implementation.POLARS:
            import pyarrow as pa
            import polars as pl
            from narwhals._polars.dataframe import PolarsDataFrame

            return PolarsDataFrame(pl.from_arrow(pa.table(collected)), validate_backend_version=True, version=self._version)
        raise ValueError(f"Unsupported backend value: {backend}")

    def sink_parquet(self, file):
        if not isinstance(file, (str, bytes)):
            raise TypeError("Narwhals sink_parquet for Platelet takes a filesystem path")
        self._native_frame.sink_parquet(file)

    def explode(self, columns):
        raise NotImplementedError("explode is not supported for Platelet")

    def with_row_index(self, name: str, order_by):
        raise NotImplementedError("with_row_index is not supported for Platelet")

    def join_asof(self, other, *, left_on, right_on, by_left, by_right, strategy, suffix):
        raise NotImplementedError("join_asof is not supported for Platelet")
