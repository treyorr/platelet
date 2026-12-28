"""Narwhals group-by over Platelet."""

from __future__ import annotations

from narwhals._utils import Implementation

from ._utils import evaluate_exprs


class PlateletGroupBy:
    _implementation = Implementation.UNKNOWN

    def __init__(self, frame, keys, *, drop_null_keys: bool):
        self._compliant_frame = frame
        native = frame.native
        native_keys = []
        for key in keys:
            if isinstance(key, str):
                native_keys.append(key)
            else:
                native_keys.extend(evaluate_exprs(frame, key))
        if drop_null_keys:
            names = [key if isinstance(key, str) else None for key in keys]
            if any(name is None for name in names):
                raise NotImplementedError("drop_null_keys with expression keys is not supported for Platelet")
            native = frame.drop_nulls(names).native
        self._native_keys = native_keys
        self._native_frame = native

    @property
    def compliant(self):
        return self._compliant_frame

    def agg(self, *exprs):
        native = self._native_frame.group_by(*self._native_keys).agg(*evaluate_exprs(self._compliant_frame, *exprs))
        return self._compliant_frame._with_native(native)
