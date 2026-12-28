"""Narwhals wraps a Platelet frame, and importing Platelet does not import Narwhals."""

import os
import subprocess
import sys
from pathlib import Path

import pytest

from harness import import_platelet

nw = pytest.importorskip("narwhals")

ROOT = Path(__file__).parent.parent
SOURCE = ROOT / "src"


def test_import_platelet_does_not_import_narwhals():
    env = os.environ.copy()
    env["PYTHONPATH"] = str(SOURCE) + (os.pathsep + env["PYTHONPATH"] if env.get("PYTHONPATH") else "")
    code = (
        "import sys, platelet; "
        "assert 'narwhals' not in sys.modules, sorted(n for n in sys.modules if n == 'narwhals' or n.startswith('narwhals.')); "
        "assert 'platelet._narwhals' not in sys.modules"
    )
    subprocess.run([sys.executable, "-c", code], check=True, env=env, cwd=ROOT)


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


def test_collect_schema_does_not_need_rows(pl):
    frame = nw.from_native(pl.DataFrame({"n": [1, 2], "s": ["a", "b"]}))
    schema = frame.collect_schema()
    assert schema["n"] == nw.Int64 and schema["s"] == nw.String
