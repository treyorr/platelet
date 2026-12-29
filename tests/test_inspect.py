"""Day-one inspect: shape, to_dicts, and DataFrame of row dicts."""

import math
import os
import subprocess
import sys

import polars
import pytest
from harness import import_platelet


@pytest.fixture(scope="module")
def pl():
    return import_platelet()


def nan_same(got, want):
    if isinstance(want, float) and math.isnan(want):
        return isinstance(got, float) and math.isnan(got)
    if isinstance(want, list):
        return isinstance(got, list) and len(got) == len(want) and all(nan_same(a, b) for a, b in zip(got, want))
    if isinstance(want, dict):
        return isinstance(got, dict) and got.keys() == want.keys() and all(nan_same(got[k], want[k]) for k in want)
    return got == want and type(got) is type(want)


def test_shape_matches_height_and_columns(pl):
    empty = pl.DataFrame({})
    assert empty.shape == (0, 0) == (empty.height, len(empty.columns)) == (len(empty), 0)
    one = pl.DataFrame({"a": [1, 2], "b": ["x", "y"]})
    assert one.shape == (2, 2) == (one.height, len(one.columns))
    lazy = one.filter(pl.col("a") > 1)
    assert lazy.shape == (1, 2)
    assert lazy.collect().shape == (1, 2)
    assert one.head(0).shape == (0, 2)
    assert pl.DataFrame([{}, {}]).shape == (2, 0)


def test_to_dicts_keeps_null_and_nan(pl):
    f = pl.DataFrame({"a": [1, None, 3], "x": [0.5, float("nan"), None], "s": ["x", None, ""]})
    got = f.to_dicts()
    assert nan_same(got, f.rows(named=True))
    assert got[0] == {"a": 1, "x": 0.5, "s": "x"}
    assert got[1]["a"] is None and math.isnan(got[1]["x"]) and got[1]["s"] is None
    assert got[2] == {"a": 3, "x": None, "s": ""}
    assert pl.DataFrame({}).to_dicts() == []
    assert pl.DataFrame([{}, {}]).to_dicts() == [{}, {}]
    assert pl.DataFrame({"a": []}, schema={"a": pl.Int64}).to_dicts() == []


def test_row_dicts_match_column_dicts(pl):
    rows = [{"city": "Oslo", "km": 3.5, "n": 1}, {"city": "Lima", "km": None, "n": 2}]
    by_row = pl.DataFrame(rows)
    by_col = pl.DataFrame({"city": ["Oslo", "Lima"], "km": [3.5, None], "n": [1, 2]})
    assert by_row.schema == by_col.schema
    assert by_row.to_dicts() == by_col.to_dicts()
    assert by_row.to_dict() == by_col.to_dict()


def test_row_dicts_fill_missing_keys_and_keep_first_seen_order(pl):
    f = pl.DataFrame([{"b": 2}, {"a": 1, "c": 3}, {"b": None, "a": 4}])
    assert f.columns == ["b", "a", "c"]
    assert f.to_dicts() == [
        {"b": 2, "a": None, "c": None},
        {"b": None, "a": 1, "c": 3},
        {"b": None, "a": 4, "c": None},
    ]
    want = polars.DataFrame([{"b": 2}, {"a": 1, "c": 3}, {"b": None, "a": 4}])
    assert f.columns == want.columns
    assert nan_same(f.to_dicts(), want.to_dicts())


def test_row_dicts_empty_null_nan_and_schema(pl):
    assert pl.DataFrame([]).schema == {} and pl.DataFrame([]).shape == (0, 0)
    assert pl.DataFrame([], schema={"a": pl.Int64}).to_dict() == {"a": []}
    assert pl.DataFrame([{}, {}], schema={"a": pl.Int64}).to_dicts() == [{"a": None}, {"a": None}]
    mixed = pl.DataFrame([{"x": 1.0}, {"x": float("nan")}, {"x": None}])
    assert mixed.schema["x"] == pl.Float64
    assert mixed.to_dicts()[0]["x"] == 1.0 and math.isnan(mixed.to_dicts()[1]["x"]) and mixed.to_dicts()[2]["x"] is None
    assert pl.DataFrame([{"a": 1}], schema={"a": pl.Float64}).schema["a"] == pl.Float64
    assert pl.DataFrame([{"a": None}], schema={"a": pl.Int64}).to_dicts() == [{"a": None}]
    from datetime import date
    assert pl.DataFrame([{"d": date(2024, 1, 2), "n": 1}]).to_dicts() == [{"d": date(2024, 1, 2), "n": 1}]
    assert pl.DataFrame(({"a": 1}, {"a": 2})).to_dicts() == [{"a": 1}, {"a": 2}]
    assert pl.DataFrame(iter([{"a": 1}])).to_dicts() == [{"a": 1}]


def test_row_dicts_agree_with_polars_where_platelet_has_no_rule(pl):
    cases = [
        [],
        [{}],
        [{}, {}],
        [{"a": 1}],
        [{"a": 1}, {"b": 2}],
        [{"a": 1, "b": None}, {"a": None, "b": "x"}],
        [{"a": 1.0}, {"a": float("nan")}],
        [{"a": 1, "b": 2.0}],
        [{"n": None, "s": "x"}, {"n": 2, "s": None}],
    ]
    for rows in cases:
        got, want = pl.DataFrame(rows), polars.DataFrame(rows)
        assert got.columns == want.columns
        assert got.shape == want.shape
        assert nan_same(got.to_dicts(), want.to_dicts())
    empty = pl.DataFrame([], schema={"a": pl.Int64})
    assert empty.schema["a"] == pl.Int64 and empty.shape == (0, 1)


def test_column_constructor_edge_cases(pl):
    assert pl.DataFrame({}).shape == (0, 0)
    assert pl.DataFrame({"a": []}, schema={"a": pl.Int64}).shape == (0, 1)
    assert pl.DataFrame({"a": [None, None]}, schema={"a": pl.Int64}).to_dicts() == [{"a": None}, {"a": None}]
    promoted = pl.DataFrame({"x": [1, 2.5]})
    assert promoted.schema["x"] == pl.Float64 and promoted.to_dicts() == [{"x": 1.0}, {"x": 2.5}]
    nan = pl.DataFrame({"x": [1.0, float("nan"), None]})
    assert nan.to_dicts()[2]["x"] is None and math.isnan(nan.to_dict()["x"][1])


def test_constructor_errors(pl):
    cases = [
        (1, TypeError, "DataFrame takes"),
        ([1, 2], pl.UnsupportedError, "DataFrame takes"),
        ([[1, 2]], pl.UnsupportedError, "DataFrame takes"),
        ([{"a": 1}, {"a": "x"}], pl.TypeMismatchError, "mixes values"),
        ([{"a": 1}, {"a": True}], pl.TypeMismatchError, "isn't Int64"),
        ([{"a": None}], pl.UnsupportedError, "holds nothing that tells its type"),
        ([{"a": [1]}], pl.UnsupportedError, "no type for yet"),
        ({"a": [1], "b": [1, 2]}, ValueError, "different lengths"),
        ({"a": [1, "x"]}, pl.TypeMismatchError, "mixes values"),
        ({"a": []}, pl.UnsupportedError, "holds nothing that tells its type"),
    ]
    for data, error, says in cases:
        with pytest.raises(error, match=says):
            pl.DataFrame(data)


def test_schema_must_name_columns_that_are_there(pl):
    with pytest.raises(ValueError, match="isn't among the data"):
        pl.DataFrame([{"a": 1}], schema={"b": pl.Int64})
    with pytest.raises(ValueError, match="isn't among the data"):
        pl.DataFrame({"a": [1]}, schema={"b": pl.Int64})
    with pytest.raises(pl.UnsupportedError, match="schema takes"):
        pl.DataFrame({"a": [1]}, schema=["a"])


def test_constructed_frames_are_deterministic(pl):
    rows = [{"k": i % 7, "v": None if i % 11 == 0 else float(i), "s": f"n{i}"} for i in range(200)]
    a, b = pl.DataFrame(rows), pl.DataFrame(list(rows))
    assert a.to_dicts() == b.to_dicts()
    assert a.to_dict() == b.to_dict()
    script = (
        "import sys; sys.path.insert(0, sys.argv[1]); from harness import import_platelet; pl = import_platelet(); "
        "rows = [{'k': i % 7, 'v': None if i % 11 == 0 else float(i)} for i in range(200)]; "
        "print(pl.__file__); print(pl.DataFrame(rows).to_dicts())"
    )
    tests = os.path.dirname(__file__)
    seen = set()
    for threads in ("1", "10"):
        done = subprocess.run([sys.executable, "-c", script, tests], capture_output=True, text=True,
                              env={**os.environ, "BLOOD_THREADS": threads})
        assert done.returncode == 0, done.stderr
        path, _, rows = done.stdout.partition("\n")
        assert path == pl.__file__
        seen.add(rows)
    assert len(seen) == 1


def test_repr_does_not_run_shape(pl):
    f = pl.DataFrame({"a": [2**63 - 1]}).select(pl.col("a") + 1)
    assert "a" in repr(f) and f.columns == ["a"]
    with pytest.raises(pl.OverflowError):
        f.shape
