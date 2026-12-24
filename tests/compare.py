"""The comparator: are two frames the same, down to names, order, dtypes, nulls and bits?

Shared by the parity suite and bench/run.py. test_judge.py proves that it can say no.
"""

from concurrent.futures import ThreadPoolExecutor

import numpy as np
import pyarrow as pa
import pyarrow.compute as pc

STRINGS = (pa.string(), pa.large_string(), pa.string_view())


class Mismatch(AssertionError):
    pass


def to_table(frame) -> pa.Table:
    """Read a frame through the Arrow C stream, and check that the buffers are well formed."""
    table = pa.RecordBatchReader.from_stream(frame).read_all()
    table.validate(full=True)
    return normalise(table)


def normalise(table: pa.Table) -> pa.Table:
    """The three Arrow string layouts are one type here. Nothing else is unified."""
    fields = [pa.field(f.name, pa.large_string() if f.type in STRINGS else f.type) for f in table.schema]
    return table.cast(pa.schema(fields))


def compare(expected: pa.Table, actual: pa.Table, *, approx: dict[str, float] | None = None, sort_by=(), floor=0.0) -> None:
    """Raise Mismatch unless the tables are equal.

    `approx` maps float columns to a relative tolerance. `sort_by` names columns that identify a row,
    for results whose row order is not promised. Below `floor`, the tolerance no longer shrinks with the
    value: for results that cancel to almost nothing, such as a correlation near zero.
    """
    approx = approx or {}
    if expected.column_names != actual.column_names:
        raise Mismatch(f"column names: expected {expected.column_names}, got {actual.column_names}")
    for want, got in zip(expected.schema, actual.schema):
        if want.type != got.type:
            raise Mismatch(f"dtype of {want.name!r}: expected {want.type}, got {got.type}")
    for name in approx:
        if not pa.types.is_floating(expected.schema.field(name).type):
            raise ValueError(f"a tolerance on {name!r}, which is not a float column")
    if expected.num_rows != actual.num_rows:
        raise Mismatch(f"row count: expected {expected.num_rows}, got {actual.num_rows}")
    names = expected.column_names
    if not sort_by:
        for i, name in enumerate(names):
            _compare_column(name, expected.column(i), actual.column(i), approx.get(name), floor)
        return
    want_rows, got_rows = (pc.sort_indices(t, sort_keys=[(k, "ascending") for k in sort_by]) for t in (expected, actual))

    def compare_sorted(i):
        want, got = expected.column(i).take(want_rows), actual.column(i).take(got_rows)
        _compare_column(names[i], want, got, approx.get(names[i]), floor)

    with ThreadPoolExecutor(4) as pool:  # gathering 10M rows of strings is slow, and a benchmark waits for it
        list(pool.map(compare_sorted, range(len(names))))


def _compare_column(name, want, got, rtol, floor):
    _report(name, "null positions", want, got, _numpy(pc.xor(want.is_null(), got.is_null())))
    if pa.types.is_floating(want.type):
        a, b = _numpy(want.fill_null(0)), _numpy(got.fill_null(0))
        bits = f"u{a.dtype.itemsize}"
        differs = (a.view(bits) != b.view(bits)) & ~(np.isnan(a) & np.isnan(b))
        if rtol is not None:
            with np.errstate(invalid="ignore", over="ignore"):
                close = np.abs(a - b) <= rtol * np.maximum(np.maximum(np.abs(a), np.abs(b)), floor)
            differs &= ~(close & np.isfinite(a) & np.isfinite(b))
    elif pa.types.is_nested(want.type):  # only Polars makes these
        differs = np.array([repr(a) != repr(b) for a, b in zip(want.to_pylist(), got.to_pylist())])
    else:
        differs = _numpy(pc.not_equal(want, got).fill_null(False))
    _report(name, "values", want, got, differs)


def _numpy(column):
    return column.to_numpy() if len(column) else np.empty(0, column.type.to_pandas_dtype())


def _report(name, what, want, got, differs):
    rows = np.flatnonzero(differs)
    if len(rows):
        i = int(rows[0])
        raise Mismatch(
            f"{what} of {name!r} differ in {len(rows)} of {len(want)} rows; "
            f"first at row {i}: expected {want[i].as_py()!r}, got {got[i].as_py()!r}"
        )


def compare_values(expected, actual, path="value") -> None:
    """The same strictness for plain Python results: types count, NaN equals NaN, -0.0 is not 0.0."""
    if type(expected) is not type(actual):
        raise Mismatch(f"{path}: expected {type(expected).__name__}, got {type(actual).__name__}")
    if isinstance(expected, np.ndarray):
        if expected.dtype != actual.dtype or expected.shape != actual.shape:
            raise Mismatch(f"{path}: expected {expected.dtype}{expected.shape}, got {actual.dtype}{actual.shape}")
        compare_values(expected.tolist(), actual.tolist(), path)
    elif isinstance(expected, dict):
        compare_values(list(expected), list(actual), f"{path} keys")
        for key in expected:
            compare_values(expected[key], actual[key], f"{path}[{key!r}]")
    elif isinstance(expected, (list, tuple)):
        if len(expected) != len(actual):
            raise Mismatch(f"{path}: expected {len(expected)} items, got {len(actual)}")
        for i, pair in enumerate(zip(expected, actual)):
            compare_values(*pair, f"{path}[{i}]")
    elif repr(expected) != repr(actual):  # repr is exact for floats, and treats NaN and -0.0 as we want
        raise Mismatch(f"{path}: expected {expected!r}, got {actual!r}")
