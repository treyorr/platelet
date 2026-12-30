"""Promises of DESIGN.md that Polars can't be the reference for."""

import copy
import hashlib
import inspect
import os
import pickle
import subprocess
import sys
from pathlib import Path

import polars
import pyarrow as pa
import pytest

from compare import to_table
from cases_large import folders, matches, rows
from files import kept
from harness import CASES, Library, import_platelet, judge, reference

SURFACE = {
    "module": """DataFrame read_parquet read_csv read_ndjson read_json scan_parquet scan_csv scan_ndjson scan_json schema_diff from_arrow col lit when len sum mean min max concat coalesce
        Boolean Int8 Int16 Int32 Int64 UInt8 UInt16 UInt32 UInt64 Float32 Float64 String Date Datetime Duration
        PlateletError ColumnNotFoundError TypeMismatchError DuplicateColumnError OverflowError CastError ParseError EngineError Contract""",
    "frame": """select with_columns filter group_by join sort unique head tail slice drop rename collect explain schema
        columns height shape to_dict to_dicts rows item to_numpy write_parquet write_csv sink_parquet sink_csv unpivot describe check split lazy __arrow_c_stream__ __arrow_c_schema__ _repr_html_""",
    "expr": """not_ alias cast sum mean min max count len n_unique unique filter std var median quantile first last is_null is_not_null is_nan
        is_in is_between fill_null fill_nan abs round clip over shift diff pct_change forward_fill backward_fill cum_sum cum_min cum_max cum_count
        rolling_sum rolling_mean rolling_min rolling_max rank str dt""",
    "group_by": "agg len",
    "str": "contains starts_with ends_with replace slice to_lowercase to_uppercase strip_chars len_chars to_date to_datetime",
    "dt": "year month day hour weekday truncate",
}
OWNERS = {
    "module": lambda pl: pl,
    "frame": lambda pl: pl.DataFrame,
    "expr": lambda pl: type(pl.col("a")),
    "group_by": lambda pl: pl.DataFrame({"a": [1]}).group_by("a"),
    "str": lambda pl: pl.col("a").str,
    "dt": lambda pl: pl.col("a").dt,
}


@pytest.fixture(scope="module")
def pl():
    return import_platelet()


@pytest.mark.parametrize("owner, name", [(o, n) for o, names in SURFACE.items() for n in names.split()])
def test_surface(pl, owner, name):
    getattr(OWNERS[owner](pl), name)


@pytest.mark.parametrize("name", ["Series", "SQLContext", "sql"])
def test_left_out(pl, name):
    pl.DataFrame
    assert not hasattr(pl, name)


def test_describe(pl):
    from datetime import date, datetime

    f = pl.DataFrame({"i": [1, 2, None], "x": [1.5, 2.5, 5.0], "s": ["b", "a", None], "b": [True, False, True], "d": [date(2024, 1, 1), date(2024, 1, 4), None]})
    got = f.describe().to_dict()
    assert got.pop("statistic") == ["count", "null_count", "mean", "std", "min", "25%", "50%", "75%", "max"]
    assert got == {
        "i": [2.0, 1.0, 1.5, 0.5**0.5, 1.0, 1.25, 1.5, 1.75, 2.0], "x": [3.0, 0.0, 3.0, pytest.approx(3.25**0.5), 1.5, 2.0, 2.5, 3.75, 5.0],
        "s": ["2", "1", None, None, "a", None, None, None, "b"], "b": [3.0, 0.0, 2 / 3, None, 0.0, None, None, None, 1.0],
        "d": ["2", "1", str(datetime(2024, 1, 2, 12)), None, "2024-01-01", str(datetime(2024, 1, 1, 18)), str(datetime(2024, 1, 2, 12)), str(datetime(2024, 1, 3, 6)), "2024-01-04"]}
    # What doesn't depend on how a quantile is found is what Polars says.
    assert f.describe(None).to_dict() == polars.DataFrame(f).describe(percentiles=None).to_dict(as_series=False)
    assert f.head(0).describe(0.5).to_dict()["i"] == [0.0, 0.0, None, None, None, None, None]
    assert f.describe([0.999, 0.1, 0.1]).to_dict()["statistic"][5:7] == ["10%", "99.9%"]
    for bad, error in ((pl.DataFrame({"statistic": [1]}), pl.DuplicateColumnError), (pl.DataFrame(), TypeError)):
        with pytest.raises(error):
            bad.describe()


def test_unpivot(pl):
    f = pl.DataFrame({"a": [1, 2], "s": ["x", "y"], "variable": [3, 4]})
    assert f.unpivot(["variable", "a"], index="s", variable_name="v").rows() == [("x", "variable", 3), ("y", "variable", 4), ("x", "a", 1), ("y", "a", 2)]
    for call, error in ((lambda: f.unpivot(["a", "s"]), pl.TypeMismatchError), (lambda: f.unpivot("zz"), pl.ColumnNotFoundError), (lambda: f.unpivot([1]), TypeError),
                        (lambda: f.unpivot([]), ValueError), (lambda: f.unpivot("a", index="variable"), pl.DuplicateColumnError)):
        with pytest.raises(error):
            call()


def test_there_is_one_frame(pl):
    f = pl.DataFrame({"a": [1]})
    assert f.lazy() is f and pl.LazyFrame is pl.DataFrame
    assert type(f.select("a")) is type(f.collect()) is pl.DataFrame
    assert pl.scan_parquet is pl.read_parquet and pl.scan_csv is pl.read_csv and pl.scan_ndjson is pl.read_ndjson and pl.scan_json is pl.read_json
    assert pl.DataFrame.sink_parquet is pl.DataFrame.write_parquet and pl.DataFrame.sink_csv is pl.DataFrame.write_csv


def test_errors_share_a_base(pl):
    for name in SURFACE["module"].split():
        if name.endswith("Error"):
            assert issubclass(getattr(pl, name), pl.PlateletError)


@pytest.mark.parametrize("name", ["sum", "mean", "min", "max"])
def test_a_shortcut_takes_one_column(pl, name):
    shortcut = getattr(pl, name)
    for several in (("a", "b"), (["a", "b"],), ("*",), ("^a$",)):
        with pytest.raises(pl.UnsupportedError, match=f"{name} takes one column name"):
            shortcut(*several)
    for wrong in ((), (pl.col("a"),), (1,)):
        with pytest.raises(TypeError, match=name):
            shortcut(*wrong)
    assert repr(shortcut(["a"])) == repr(getattr(pl.col("a"), name)())


def test_col_dot_name_is_a_column_and_nothing_else(pl):
    assert repr(pl.col.a) == repr(pl.col("a")) and repr(pl.col._a) == repr(pl.col("_a")) and repr(pl.col.name) == repr(pl.col("name"))
    for probe in ("__wrapped__", "__foo__", "_ipython_canary_method_should_not_exist_", "_repr_html_"):
        assert not hasattr(pl.col, probe)
    assert repr(copy.deepcopy(pl.col).a) == repr(pickle.loads(pickle.dumps(pl.col)).a) == repr(pl.col("a"))
    assert list(inspect.signature(pl.col).parameters) == ["name"] and inspect.unwrap(pl.col) is pl.col
    assert "platelet.col" in repr(pl.col)


def test_unique_keeps_the_order(pl):
    assert pl.DataFrame({"a": [3, 1, None, 3, 2, 1]}).select(pl.col("a").unique()).to_dict() == {"a": [3, 1, None, 2]}


def test_a_missing_file_is_reported_at_the_call(pl):
    for scan in (pl.scan_parquet, pl.scan_csv, pl.scan_ndjson, pl.scan_json):
        with pytest.raises(FileNotFoundError, match="no such file.parquet"):
            scan("no such file.parquet")


def test_html(pl):
    import xml.etree.ElementTree as xml

    f = pl.DataFrame({"n": [1, None], "<b>&": ["<script>", "é"], "x": [1.5, 2.0]})
    for shown in (f, f.filter(pl.col("n") > 0), pl.DataFrame({}), pl.DataFrame({"a": []}, schema={"a": pl.Int64}), pl.DataFrame({f"c{i}": range(1000) for i in range(100)}), pl.DataFrame({f"c{i}": [i] for i in range(100)}).select("c7")):
        xml.fromstring(shown._repr_html_())  # it closes what it opens, and escapes the rest
    table = xml.fromstring(f._repr_html_()).find("table")
    assert ["".join(c.itertext()) for c in table.iter("tr")] == ["n<b>&x", "Int64StringFloat64", "1<script>1.5", "nullé2.0"]
    assert [c.get("style") for c in table.find("tbody/tr")] == [None, "text-align:left", None]
    lazy = f.filter(pl.col("n") > 0)._repr_html_()
    assert "not collected" in lazy and "filter" in lazy and "<pre>" in lazy
    wide = xml.fromstring(pl.DataFrame({f"c{i}": range(1000) for i in range(100)})._repr_html_())
    assert len(wide.findall(".//tbody/tr")) == 11 and len(wide.findall(".//th")) == 13 and "1,000 rows x 100 columns" in wide.find("small").text


def test_repr_and_explain_never_run_the_query(pl):
    f = pl.from_arrow(pa.table({"a": [2**63 - 1]})).select(pl.col("a") + 1)
    assert "a" in repr(f) and f.explain()
    with pytest.raises(pl.OverflowError):
        f.collect()


def test_explain_says_what_holds_all_rows(pl):
    f, a = pl.from_arrow(pa.table({"a": [1, 2], "b": [1, 2]})), pl.col("a")
    holds = [f.sort("a"), f.unique(), f.with_columns(a - a.mean()), f.select(a.shift(1)), f.filter(a.rank() < 2), f.group_by("b").agg(a.median()), f.tail(1)]
    streams = [f.select(a.sum()), f.filter(a > 1), f.with_columns(a + 1), f.group_by("b").agg(a.mean()), f.head(1)]
    for q in holds:
        assert "holds all rows" in q.explain(), q.explain()
    for q in streams:
        assert "holds all rows" not in q.explain(), q.explain()


def test_data_leaves_without_collect(pl):
    f = pl.from_arrow(pa.table({"a": [1, 2, 3]})).filter(pl.col("a") > 1)
    assert to_table(f).to_pydict() == {"a": [2, 3]}
    assert f.to_dict() == {"a": [2, 3]} and f.rows() == [(2,), (3,)] and len(f) == 2


def test_a_collected_frame_holds_its_data(pl, tmp_path):
    path = tmp_path / "t.parquet"
    polars.DataFrame({"a": [1, 2]}).write_parquet(path)
    f = pl.read_parquet(path).collect()
    path.unlink()
    assert f.to_dict() == {"a": [1, 2]}


@pytest.mark.parametrize("source", [lambda t: t, lambda t: t.to_reader(max_chunksize=7), polars.from_arrow], ids=["table", "reader", "polars"])
def test_from_arrow_takes_any_capsule(pl, source):
    table = pa.table({"a": list(range(20)), "s": ["x", None] * 10})
    assert to_table(pl.from_arrow(source(table)).collect()).to_pydict() == table.to_pydict()


# --- Independence of the thread count --------------------------------------------------------------

# On 800,000 rows, which make several units of work.
ORDER_SENSITIVE = {
    "group_by with float sums": lambda pl, t, big: t.group_by("few").agg(pl.col("x").sum(), pl.col("y").mean()),
    "group_by, many groups": lambda pl, t, big: t.filter(pl.col("f") < 60).group_by("many").agg(pl.col("x").sum()),
    "group_by, skewed text": lambda pl, t, big: t.group_by("text_skewed").agg(pl.col("x").sum(), pl.len()),
    "group_by with std": lambda pl, t, big: t.group_by("few").agg(pl.col("x").std()),
    "float sum": lambda pl, t, big: t.select(pl.col("x").sum()),
    "join": lambda pl, t, big: t.select("many", "x").join(big, on="many"),
    "join with many duplicates": lambda pl, t, big: t.select("id", "few").join(t.select("few", "x").head(1000), on="few"),
    "sort with ties": lambda pl, t, big: t.select("id", "few", "f").sort("few", "f"),
    "multi-key top-n": lambda pl, t, big: t.select("id", "few", "many").sort("few", "many").head(10),
    "rolling and running float sums": lambda pl, t, big: t.select(a=pl.col("x").cum_sum(), b=pl.col("x").rolling_sum(1000), c=pl.col("x").rolling_mean(300_000, min_samples=1)),
    "windows in order": lambda pl, t, big: t.select(a=pl.col("x").cum_sum().over("few", order_by="f"), b=pl.col("x").rolling_mean(9).over("many", order_by="f")),
    "unique": lambda pl, t, big: t.select("text_few", "f").unique(),
    "folders with partitions": lambda pl, t, big: pl.scan_parquet(kept(folders)).filter(pl.col("m") > 3).group_by("few", "y").agg(pl.col("x").sum()),
    "unique, first row kept": lambda pl, t, big: t.select("id", "many").unique("many"),
}


def arrow_bytes(name) -> str:
    """A hash of the stream as delivered: values, null slots and batch boundaries."""
    pl = import_platelet()
    t, big = pl.scan_parquet(kept(rows, "dictionary")), pl.scan_parquet(kept(matches))
    out = ORDER_SENSITIVE[name](pl, t, big).collect()
    sink = pa.BufferOutputStream()
    reader = pa.RecordBatchReader.from_stream(out)
    with pa.ipc.new_stream(sink, reader.schema) as writer:
        for batch in reader:
            writer.write_batch(batch)
    return hashlib.sha256(sink.getvalue()).hexdigest()


def judge_partial_overflow() -> str:
    """Judge platelet on every case whose partial sums overflow but whose total fits."""
    import cases_exprs  # noqa: F401 (fills CASES)

    library = Library(import_platelet())
    chosen = [c for c in CASES if c.name.startswith("partial overflow/")]
    # Those that read Parquet first: they need less of platelet.
    for case in sorted(chosen, key=lambda c: "Parquet" not in c.name):
        judge(case, reference(case), library.run(case), lambda name: getattr(library.pl, name))
    return f"{len(chosen)} cases"


def in_fresh_processes(call, threads) -> list[str]:
    """The result of `call` in one new process per thread count."""
    processes = [
        subprocess.Popen([sys.executable, "-c", f"import test_design; print(test_design.{call})"], text=True, cwd=Path(__file__).parent,
                         env={**os.environ, "BLOOD_THREADS": str(n)}, stdout=subprocess.PIPE, stderr=subprocess.PIPE)
        for n in threads
    ]
    outputs = [(p.communicate(), p.returncode) for p in processes]
    for n, ((_, stderr), code) in zip(threads, outputs):
        assert code == 0, f"with BLOOD_THREADS={n}:\n{stderr}"
    return [stdout for (stdout, _), _ in outputs]


@pytest.mark.parametrize("name", ORDER_SENSITIVE)
def test_output_is_the_same_bytes_for_any_thread_count(pl, name):
    arrow_bytes(name)  # here first, so that a missing feature is reported as one
    assert len(set(in_fresh_processes(f"arrow_bytes({name!r})", (1, 3, 10)))) == 1


def test_partial_overflow_for_any_thread_count(pl):
    judge_partial_overflow()
    assert len(set(in_fresh_processes("judge_partial_overflow()", (1, 10)))) == 1
