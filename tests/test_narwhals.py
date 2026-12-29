"""Narwhals wraps a Platelet frame, and importing Platelet does not import Narwhals."""

import importlib.metadata
import os
import re
import subprocess
import sys
from pathlib import Path

import pytest

from harness import import_platelet

ROOT = Path(__file__).parent.parent


def test_import_platelet_does_not_import_narwhals():
    tests = str(Path(__file__).parent)
    code = (
        "import sys; sys.path.insert(0, sys.argv[1]); from harness import import_platelet; "
        "pl = import_platelet(); "
        "assert 'narwhals' not in sys.modules, sorted(n for n in sys.modules if n == 'narwhals' or n.startswith('narwhals.')); "
        "assert 'platelet._narwhals' not in sys.modules; "
        "print(pl.__file__)"
    )
    done = subprocess.run([sys.executable, "-c", code, tests], check=True, cwd=ROOT, capture_output=True, text=True)
    assert done.stdout.strip() == import_platelet().__file__


nw = pytest.importorskip("narwhals")


@pytest.fixture(scope="module")
def pl():
    return import_platelet()


@pytest.fixture
def sales(pl):
    return pl.DataFrame({"store": ["north", "south", "north", "south"], "units": [3, 5, 4, 2], "price": [4.0, 2.5, 9.0, 10.0]})


def test_from_native_is_lazy_and_to_native_is_platelet(pl, sales):
    frame = nw.from_native(sales)
    assert isinstance(frame, nw.LazyFrame)
    assert nw.to_native(frame) is sales
    assert dict(frame.collect_schema())["units"] == nw.Int64


def test_select_filter_with_columns_and_expressions(sales):
    out = (
        nw.from_native(sales)
        .filter(nw.col("units") >= 3)
        .with_columns(revenue=nw.col("units") * nw.col("price"), label=nw.col("store").str.to_uppercase())
        .select("store", "revenue", "label")
        .sort("store")
        .collect()
    )
    assert out.to_dict(as_series=False) == {
        "store": ["north", "north", "south"],
        "revenue": [12.0, 36.0, 12.5],
        "label": ["NORTH", "NORTH", "SOUTH"],
    }


def test_group_by_join_unique_and_head(pl, sales):
    grouped = nw.from_native(sales).group_by("store").agg(nw.col("units").sum().alias("units"), nw.len().alias("n")).sort("store")
    assert grouped.collect().to_dict(as_series=False) == {"store": ["north", "south"], "units": [7, 7], "n": [2, 2]}

    keys = pl.DataFrame({"store": ["north", "south"], "region": ["east", "west"]})
    joined = nw.from_native(sales).join(nw.from_native(keys), on="store", how="left").sort("store", "units")
    assert joined.collect().to_dict(as_series=False)["region"] == ["east", "east", "west", "west"]

    unique = nw.from_native(sales).unique("store").sort("store").collect()
    assert unique.to_dict(as_series=False)["store"] == ["north", "south"]
    assert nw.from_native(sales).head(2).collect().shape == (2, 3)
    assert nw.from_native(sales).tail(1).collect().to_dict(as_series=False)["store"] == ["south"]


def test_when_alias_and_over(sales):
    out = (
        nw.from_native(sales)
        .with_columns(
            size=nw.when(nw.col("units") >= 4).then(nw.lit("big")).otherwise(nw.lit("small")),
            share=nw.col("units") / nw.col("units").sum().over("store"),
        )
        .sort("store", "units")
        .collect()
        .to_dict(as_series=False)
    )
    assert out["size"] == ["small", "big", "small", "big"]
    assert out["share"] == pytest.approx([3 / 7, 4 / 7, 2 / 7, 5 / 7])


def test_scan_parquet_backend(tmp_path, sales):
    path = tmp_path / "sales.parquet"
    sales.write_parquet(path)
    import platelet._narwhals as plugin

    out = nw.scan_parquet(str(path), backend=plugin).select("store", "units").collect()
    assert out.to_dict(as_series=False)["units"] == [3, 5, 4, 2]
    found = importlib.metadata.entry_points(group="narwhals.plugins")
    plugin_entry = next((e for e in found if e.name == "narwhals-platelet"), None)
    if plugin_entry is not None:
        loaded = plugin_entry.load()
        assert loaded.is_native(sales)
        again = nw.scan_parquet(str(path), backend="narwhals-platelet").select("units").collect()
        assert again.to_dict(as_series=False)["units"] == [3, 5, 4, 2]


def test_collect_schema_does_not_need_rows(pl):
    frame = nw.from_native(pl.DataFrame({"n": [1, 2], "s": ["a", "b"]}))
    schema = frame.collect_schema()
    assert schema["n"] == nw.Int64 and schema["s"] == nw.String


def test_strings_clip_nulls_and_horizontals(pl):
    text = pl.DataFrame({"s": ["cat", "dog", "scatter"]})
    out = nw.from_native(text).select(
        nw.col("s").str.contains("cat", literal=True).alias("has"),
        nw.col("s").str.starts_with("do").alias("start"),
        nw.col("s").str.replace("cat", "x", literal=True).alias("one"),
        nw.col("s").str.replace_all("t", "T", literal=True).alias("all"),
    ).collect().to_dict(as_series=False)
    assert out["has"] == [True, False, True]
    assert out["start"] == [False, True, False]
    assert out["one"] == ["x", "dog", "sxter"]
    assert out["all"] == ["caT", "dog", "scaTTer"]

    nums = nw.from_native(pl.DataFrame({"a": [1, 5, 10]}))
    assert nums.select(nw.col("a").clip(3, 8)).collect().to_dict(as_series=False)["a"] == [3, 5, 8]
    assert nums.select(nw.col("a").clip(lower_bound=4)).collect().to_dict(as_series=False)["a"] == [4, 5, 10]
    with pytest.raises(TypeError, match="None by itself"):
        nums.select(nw.lit(None)).collect()

    wide = nw.from_native(pl.DataFrame({"a": [1, None, None], "b": [None, 2, None]}))
    got = wide.select(
        nw.sum_horizontal("a", "b").alias("s"),
        nw.min_horizontal("a", "b").alias("lo"),
        nw.max_horizontal("a", "b").alias("hi"),
    ).collect().to_dict(as_series=False)
    assert got["s"] == [1, 2, 0]
    assert got["lo"] == [1, 2, None]
    assert got["hi"] == [1, 2, None]


def test_nulls_sort_and_collect_backends(pl):
    frame = nw.from_native(pl.DataFrame({"k": ["b", None, "a"], "n": [1, 2, 3]}))
    assert frame.filter(nw.col("k").is_null()).collect().to_dict(as_series=False)["n"] == [2]
    ordered = frame.sort("k", nulls_last=True).collect().to_dict(as_series=False)
    assert ordered["k"] == ["a", "b", None]
    arrow = frame.collect()
    polars_backend = frame.collect(backend="polars")
    assert list(arrow["n"]) == list(polars_backend["n"]) == [1, 2, 3]
    pandas_backend = frame.collect(backend="pandas")
    assert list(pandas_backend["n"]) == [1, 2, 3]


def test_a_number_on_the_left_gives_the_name(pl):
    """`10 - n` is called "literal" in every backend, so that with_columns adds a column and doesn't replace n."""
    data = {"n": [1, 2, 4]}
    for expr in (10 - nw.col("n"), 1 / nw.col("n"), 7 // nw.col("n"), 7 % nw.col("n"), 1 + nw.col("n"), 2 * nw.col("n")):
        ours = nw.from_native(pl.DataFrame(data)).with_columns(expr).collect().to_dict(as_series=False)
        assert ours == nw.from_native(pytest.importorskip("polars").LazyFrame(data)).with_columns(expr).collect().to_dict(as_series=False)


def test_collect_without_pyarrow():
    """It says what to install. Polars takes the frame without PyArrow."""
    code = """
import sys
class Absent:
    def find_spec(self, name, path=None, target=None):
        if name.split(".")[0] == "pyarrow":
            raise ModuleNotFoundError(f"No module named {name!r}", name=name)
sys.meta_path.insert(0, Absent())
sys.path.append(sys.argv[1])
import platelet as pl, narwhals as nw
frame = nw.from_native(pl.DataFrame({"n": [1, 2]})).filter(nw.col("n") > 1)
for backend in (None, "pyarrow", "pandas"):
    try:
        frame.collect(backend)
    except ModuleNotFoundError as e:
        assert "install pyarrow" in str(e) and e.name == "pyarrow", e
    else:
        raise AssertionError(backend)
print(frame.collect("polars").to_dict(as_series=False), nw.to_native(frame).collect().rows())
"""
    done = subprocess.run([sys.executable, "-c", code, str(ROOT / "src")], cwd=ROOT / "tests", capture_output=True, text=True)
    assert done.stdout.strip() == "{'n': [2]} [(2,)]", done.stderr


def test_the_plugin_uses_no_private_module_of_narwhals():
    import platelet

    for path in Path(platelet.__file__).parent.rglob("*.py"):
        assert not re.search(r"(from|import) narwhals\._|narwhals import _", path.read_text()), path


def test_stable_versions_and_what_is_missing(pl, sales):
    import narwhals.stable.v1 as v1
    import narwhals.stable.v2 as v2

    for stable in (v1, v2):
        for backend in (None, "polars", "pandas"):
            assert type(stable.from_native(sales).select("units").collect(backend)) is stable.DataFrame
    with pytest.raises(NotImplementedError, match="selectors"):
        nw.from_native(sales).select(nw.selectors.numeric())
