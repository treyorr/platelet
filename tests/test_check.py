"""Data contracts: `DataFrame.check` against what Polars says about every rule, in memory, over files, and into files."""

import datetime as dt
import json
import os
import subprocess
import sys

import numpy as np
import polars
import pyarrow as pa
import pyarrow.parquet as pq
import pytest

from compare import compare, normalise, to_table
from harness import import_platelet
from test_memory import MB, in_use, limit  # noqa: F401

pl = import_platelet()
SRC = os.path.dirname(os.path.dirname(pl.__file__))


@pytest.fixture(name="pl", scope="module")
def for_limit():
    return pl


def table(rows, seed=0, bad=0.02):
    """Columns of all kinds of storage, with nulls, where few rows break the rules below."""
    rng = np.random.default_rng(seed)
    some = lambda p: rng.random(rows) < p  # noqa: E731
    day = np.datetime64("2024-01-01")
    return pa.table({
        "id": pa.array(np.arange(rows), mask=some(bad)),
        "price": pa.array(np.where(some(bad), -1.0, np.round(rng.random(rows) * 100, 2)), mask=some(0.05)),
        "units": pa.array(np.where(some(bad / 2), 1000, rng.integers(0, 100, rows)).astype("i4")),
        "city": pa.array(np.where(some(bad / 4), "Atlantis, which nobody has found", rng.choice(["Oslo", "Rome", "Llanfairpwllgwyngyll"], rows)), mask=some(0.1)),
        "note": pa.array([f"row {i} has a text of its own" if i % 7 else "" for i in range(rows)], pa.string()),
        "paid": pa.array(some(1 - bad), mask=some(bad)),
        "day": pa.array(day + rng.integers(0, 400, rows)),
    })


def rules(x):
    """The same rules for either library."""
    c = x.col
    errors = {"id": c("id").is_not_null(), "price is positive": c("price") > 0, "paid": c("paid"), "known city": c("city").is_in(["Oslo", "Rome", "Llanfairpwllgwyngyll"])}
    warnings = {"few units": c("units") < 100, "has a note": c("note") != "", "in 2024": c("day") < dt.date(2025, 1, 1)}
    return errors, warnings


def expected(data, errors, warnings, names=("_errors", "_warnings")):
    """All rows with both reasons, and the summary, by Polars."""
    f = polars.from_arrow(data)
    n = f.height

    def broken(some):
        found = {k: f.select("id" if "id" in f.columns else f.columns[0], x__=e)["x__"].fill_null(True).to_list() for k, e in some.items()}
        return ["; ".join(k for k in found if not found[k][i]) or None for i in range(n)], {k: v.count(False) for k, v in found.items()}

    (bad, bads), (odd, odds) = broken(errors), broken(warnings)
    failed = sum(x is not None for x in bad)
    warned = sum(x is None and y is not None for x, y in zip(bad, odd))
    summary = {"rows": n, "passed": n - failed - warned, "warned": warned, "failed": failed, "errors": bads, "warnings": odds}
    return data.append_column(names[0], pa.array(bad, pa.string())).append_column(names[1], pa.array(odd, pa.string())), summary


def halves(annotated, names=("_errors", "_warnings")):
    good = pa.compute.is_null(annotated[names[0]])
    return annotated.filter(good).drop_columns(list(names)), annotated.filter(pa.compute.invert(good))


def agrees(checked, want, tmp_path, names=("_errors", "_warnings"), csv=False):
    """Every way to end a check says the same."""
    everything, summary = want
    good, rejected = halves(everything, names)
    compare(normalise(everything), to_table(checked.annotate().collect()))
    assert checked.summary() == summary
    a, b, told = checked.split()
    assert told == summary
    compare(normalise(good), to_table(a))
    compare(normalise(rejected), to_table(b))
    x, y = tmp_path / "good", tmp_path / "rejected"
    assert checked.sink_parquet(x, y) == summary
    compare(normalise(good), normalise(pq.read_table(x)))
    compare(normalise(rejected), normalise(pq.read_table(y)))
    if csv:
        assert checked.sink_csv(x, y) == summary
        for path, half in ((x, a), (y, b)):
            half.write_csv(tmp_path / "again")
            assert path.read_bytes() == (tmp_path / "again").read_bytes()
    assert sorted(os.listdir(tmp_path)) == sorted({"good", "rejected"} | ({"again"} if csv else set()) | {p for p in os.listdir(tmp_path) if p.startswith("in")})


@pytest.mark.parametrize("rows", [0, 1, 63, 64, 65, 5000, 16_384, 16_385, 150_000, 400_000])
def test_every_size(tmp_path, rows):
    data = table(rows, rows)
    agrees(pl.from_arrow(data).check(*rules(pl)), expected(data, *rules(polars)), tmp_path, csv=True)


@pytest.mark.parametrize("bad", [0.0, 0.0001, 0.5, 1.0])
def test_any_part_of_the_rows(tmp_path, bad):
    data = table(200_000, 5, bad)
    agrees(pl.from_arrow(data).check(*rules(pl)), expected(data, *rules(polars)), tmp_path)


@pytest.mark.parametrize("kind", ["parquet", "csv", "more steps"])
def test_many_files(tmp_path, kind):
    parts = [table(n, n) for n in (90_000, 1, 0, 130_000)]
    if kind == "csv":  # an empty text would come back as null
        parts = [t.set_column(4, "note", pa.array([x or "none" for x in t["note"].to_pylist()], pa.string())) for t in parts]
    paths = []
    for i, t in enumerate(parts):
        paths.append(tmp_path / f"in{i}.{'csv' if kind == 'csv' else 'parquet'}")
        polars.from_arrow(t).write_csv(paths[-1]) if kind == "csv" else pq.write_table(t, paths[-1], row_group_size=[1000, 200_000][i % 2])
    if kind == "csv":
        f = pl.scan_csv(paths[:2] + paths[3:])
        data = pa.concat_tables(parts[:2] + parts[3:])
        f = f.with_columns(units=pl.col("units").cast(pl.Int32), day=pl.col("day").str.to_date())
    else:
        f, data = pl.scan_parquet(paths), pa.concat_tables(parts)
    if kind == "more steps":
        keep = lambda x: x.col("units") != 7  # noqa: E731
        f = f.filter(keep(pl)).with_columns(units=pl.col("units") + 1)
        data = polars.from_arrow(data).filter(keep(polars)).with_columns(units=polars.col("units") + 1).to_arrow()
    agrees(f.check(*rules(pl)), expected(data, *rules(polars)), tmp_path)


def test_null_is_not_broken():
    f = pl.DataFrame({"a": [1, -1, None], "b": [None, True, False]})
    c = f.check([pl.col("a") > 0, pl.col("b"), pl.lit(None), pl.lit(True)], [~pl.col("b"), (pl.col("a") > 0) & pl.col("b")])
    assert c.annotate().rows() == [
        (1, None, None, None), (-1, True, "col('a') > 0", "~col('b'); (col('a') > 0) & col('b')"), (None, False, "col('b')", "(col('a') > 0) & col('b')")]
    assert f.check(pl.col("a").is_not_null()).summary()["failed"] == 1
    # A comparison with NaN has an answer.
    assert pl.DataFrame({"x": [float("nan"), 1.0]}).check(pl.col("x") <= 5).summary()["failed"] == 1


def test_names_of_rules():
    f = pl.DataFrame({"a": [0]})
    a = pl.col("a")
    name = lambda *rules, **more: list(f.check(*rules, **more).summary()["errors"])  # noqa: E731
    assert name([a > 0, (a > 1).alias("more"), (a + 1).is_null(), a.is_in(range(100))]) == [
        "col('a') > 0", "more", "(col('a') + 1).is_null()", "col('a').is_in(" + ", ".join(map(str, range(100)))[:82] + "..."]
    assert name({"é; ü": a > 0, "x" * 500: (a > 1).alias("unused")}) == ["é; ü", "x" * 500]
    assert f.check({"é; ü": a > 0, "x" * 500: a > 1}).annotate().rows() == [(0, "é; ü; " + "x" * 500, None)]
    assert name(a > 0) == name(x for x in [a > 0]) == ["col('a') > 0"]
    for errors, warnings in (([a > 0, a > 0], None), ({"x": a > 0}, {"x": a > 1}), ([(a > 0).alias("x")], [(a > 1).alias("x")])):
        with pytest.raises(ValueError, match="two rules have the name"):
            f.check(errors, warnings)


def test_columns_for_the_reasons(tmp_path):
    data = table(3000, 1)
    names = ("why", "beware")
    f = pl.from_arrow(data)
    agrees(f.check(*rules(pl), errors_column="why", warnings_column="beware"), expected(data, *rules(polars), names), tmp_path, names)
    # A frame that was checked can be checked again.
    twice = f.check(rules(pl)[0]).annotate()
    with pytest.raises(pl.DuplicateColumnError, match='has a column "_errors" already'):
        twice.check(rules(pl)[1])
    with pytest.raises(pl.DuplicateColumnError, match="warnings_column"):
        twice.check(rules(pl)[1], errors_column="more")
    assert twice.check(rules(pl)[1], errors_column="e", warnings_column="w").annotate().columns[-4:] == ["_errors", "_warnings", "e", "w"]
    with pytest.raises(ValueError, match="both"):
        f.check(rules(pl)[0], errors_column="x", warnings_column="x")
    # Names like those that a check uses itself.
    odd = pl.DataFrame({"_0": [1, 2], "__0": [3, 4], "___": [5, 6]})
    good, rejected, _ = odd.check({"a": pl.col("_0") > 1, "b": pl.col("__0") > 3}, errors_column="____1").split()
    assert good.rows() == [(2, 4, 6)] and rejected.rows(named=True) == [{"_0": 1, "__0": 3, "___": 5, "____1": "a; b", "_warnings": None}]


@pytest.mark.parametrize("count", [1, 63, 64, 65, 200])
def test_many_rules(tmp_path, count):
    data = pa.table({"a": np.random.default_rng(count).integers(0, count + 3, 20_000)})
    make = lambda x: ({f"not {i}": x.col("a") != i for i in range(count)}, {f"below {i}": x.col("a") < i for i in range(1, count + 1)})  # noqa: E731
    agrees(pl.from_arrow(data).check(*make(pl)), expected(data, *make(polars)), tmp_path)


def test_rules_about_more_than_a_row(tmp_path):
    rng = np.random.default_rng(2)
    data = pa.table({"key": rng.integers(0, 60_000, 50_000), "v": rng.random(50_000)})
    make = lambda x: ({"once": x.len().over("key") == 1, "near the mean": x.col("v") < x.col("v").mean() * 1.9}, {"many rows": x.len() > 60_000})  # noqa: E731
    pq.write_table(data, tmp_path / "in0.parquet")
    checked = pl.scan_parquet(tmp_path / "in0.parquet").check(*make(pl))
    agrees(checked, expected(data, *make(polars)), tmp_path)
    assert "holds all rows" in checked.annotate().explain()


def test_only_some_kinds_of_rules(tmp_path):
    data = table(9000, 3)
    f = pl.from_arrow(data)
    for errors, warnings in ((True, False), (False, True), (False, False)):
        pick = lambda x: [r if keep else {} for r, keep in zip(rules(x), (errors, warnings))]  # noqa: E731, B023
        agrees(f.check(*pick(pl)), expected(data, *pick(polars)), tmp_path)
    assert f.check(schema={"id": pl.Int64}).summary() == {"rows": 9000, "passed": 9000, "warned": 0, "failed": 0, "errors": {}, "warnings": {}}


def test_schema():
    f = pl.DataFrame({"a": [1], "s": ["x"]})
    f.check(schema={"a": pl.Int64, "s": pl.String})
    with pytest.raises(pl.TypeMismatchError, match='column "a" is Int64, not Int32'):
        f.check(schema={"a": pl.Int32})
    with pytest.raises(pl.ColumnNotFoundError) as e:
        f.check(schema={"b": pl.Date, "a": pl.Int32, "s": pl.String})
    assert 'column "b" (Date) is missing' in str(e.value) and 'column "a" is Int64, not Int32' in str(e.value)
    for bad in ([("a", pl.Int64)], {"a": int}, {"a": "Int64"}):
        with pytest.raises(TypeError):
            f.check(schema=bad)


@pytest.mark.parametrize("given, error, text", [
    ((), TypeError, "check needs something to check"),
    (("a",), TypeError, "conditions such as"),
    (([True],), TypeError, "conditions such as"),
    (({"x": "a"},), TypeError, "conditions such as"),
    (({1: pl.col("a") > 0},), TypeError, "names that are text"),
    (({"": pl.col("a") > 0},), ValueError, "empty name"),
    (([pl.col("a")],), pl.TypeMismatchError, "rule \"col\\('a'\\)\" needs a Boolean, not"),
    ((None, {"big": pl.col("a") + 1}), pl.TypeMismatchError, 'rule "big" needs a Boolean'),
    (([pl.col("zz") > 0],), pl.ColumnNotFoundError, "zz"),
    (([pl.col("s") > 0],), pl.TypeMismatchError, "compare"),
])
def test_wrong_rules_are_told_at_once(given, error, text):
    with pytest.raises(error, match=text):
        pl.DataFrame({"a": [1], "s": ["x"]}).check(*given)


def test_types_that_are_read_and_not_made(tmp_path):
    """The rows go through whatever the types of the columns are."""
    from test_parquet import TABLE, in_micros

    data = in_micros(TABLE).append_column("n", pa.array(range(TABLE.num_rows)))
    agrees(pl.from_arrow(data).check({"third": pl.col("n") % 3 != 0}, {"even": pl.col("n") % 2 == 0}),
           expected(data, {"third": polars.col("n") % 3 != 0}, {"even": polars.col("n") % 2 == 0}), tmp_path)


def test_two_files_or_none(tmp_path):
    good, rejected = tmp_path / "good", tmp_path / "rejected"
    f = pl.from_arrow(table(200_000, 4))
    for path in (good, rejected):
        path.write_text("as it was")
    fails = f.with_columns(boom=pl.col("note").str.slice(0, 3).cast(pl.Int64)).check(rules(pl)[0])
    for sink in ("sink_parquet", "sink_csv"):
        with pytest.raises(pl.CastError):
            getattr(fails, sink)(good, rejected)
        # Neither path may be a directory, or in one that isn't there.
        for a, b in ((good, tmp_path), (tmp_path, rejected), (good, tmp_path / "no" / "x"), (tmp_path / "no" / "x", rejected)):
            with pytest.raises(OSError):
                getattr(f.check(rules(pl)[0]), sink)(a, b)
        assert {p.name: p.read_text() for p in tmp_path.iterdir()} == {"good": "as it was", "rejected": "as it was"}
        link = tmp_path / "link"
        link.symlink_to(good)
        for a, b in ((good, good), (good, str(tmp_path) + "/./good"), (good, link), *([(good, tmp_path / "GOOD")] if sys.platform == "darwin" else [])):
            with pytest.raises(ValueError, match="needs two files"):
                getattr(f.check(rules(pl)[0]), sink)(a, b)
        link.unlink()
    with pytest.raises(ValueError, match="compression"):
        f.check(rules(pl)[0]).sink_parquet(good, rejected, compression="best")
    with pytest.raises(ValueError, match="separator"):
        f.check(rules(pl)[0]).sink_csv(good, rejected, separator="ab")
    f.check(rules(pl)[0]).sink_csv(good, rejected, separator=";", include_header=False)
    assert good.read_text().count("\n") + rejected.read_text().count("\n") == 200_000 and good.read_text()[0] != "i"


def test_a_source_may_be_replaced(tmp_path):
    data = table(50_000, 8)
    path = tmp_path / "in0"
    pq.write_table(data, path)
    want, summary = expected(data, *rules(polars))
    assert pl.scan_parquet(path).check(*rules(pl)).sink_parquet(path, tmp_path / "rejected") == summary
    compare(normalise(halves(want)[0]), normalise(pq.read_table(path)))


def test_the_plan_is_lazy_and_reads_only_what_it_needs():
    f = pl.from_arrow(table(100, 9)).lazy().filter(pl.col("units") > 1)
    c = f.check(*rules(pl))
    assert repr(c) == "<platelet.Checked: 4 rules for errors and 3 for warnings; call .annotate(), .split(), .sink_parquet(...), .sink_csv(...) or .summary()>"
    plan = c.annotate().select("id", "_errors").explain()
    assert "_warnings" not in plan.splitlines()[0] and "note" not in plan.splitlines()[0]
    assert '"price is positive": ("price" > 0)' in plan
    # More steps may follow, and a filter on the reasons is a filter.
    assert c.annotate().filter(pl.col("_errors").is_null()).drop("_errors", "_warnings").rows() == c.split()[0].rows()


def test_few_rejected_rows_do_not_keep_the_others():
    f = pl.from_arrow(table(1_000_000, 11, 0.0001))
    before = in_use()
    good, rejected, summary = f.check(*rules(pl)).split()
    want = rejected.rows()
    del good
    assert 0 < summary["failed"] < 2000 and in_use() - before < 10 * MB
    assert rejected.rows() == want


SCRIPT = """
import sys, hashlib, json
sys.path.insert(0, {src!r}); sys.path.insert(0, {tests!r})
import platelet as pl
from test_check import rules
path, out = sys.argv[1:]
c = pl.scan_parquet(path).check(*rules(pl))
told = [c.summary(), c.sink_parquet(out + "a", out + "b"), c.split()[2]]
print(json.dumps([told, [hashlib.sha256(open(out + x, "rb").read()).hexdigest() for x in "ab"], hashlib.sha256(repr(c.split()[1].rows()).encode()).hexdigest()]))
"""


def test_the_same_for_any_number_of_threads(tmp_path):
    pq.write_table(table(400_000, 12), tmp_path / "in.parquet", row_group_size=30_000)
    script = SCRIPT.format(src=SRC, tests=os.path.dirname(__file__))
    seen = set()
    for threads, seed in (("1", "1"), ("3", "1"), ("10", "1")):
        done = subprocess.run([sys.executable, "-c", script, str(tmp_path / "in.parquet"), str(tmp_path / "out")], capture_output=True, text=True,
                              env={**os.environ, "BLOOD_THREADS": threads, "PLATELET_HASH_SEED": seed})
        assert done.returncode == 0, done.stderr
        seen.add(done.stdout)
    assert len(seen) == 1
    assert json.loads(seen.pop())[0][0]["rows"] == 400_000


MEMORY = """
import sys, json
sys.path.insert(0, {src!r}); sys.path.insert(0, {tests!r})
import platelet as pl
from test_check import rules
path, out = sys.argv[1:]
c = pl.scan_parquet(path).check(*rules(pl))
pl.set_memory_limit(320_000_000)
print(json.dumps([c.summary(), c.sink_parquet(out + "a", out + "b"), c.sink_csv(out + "a", out + "b")]))
"""


def test_memory(tmp_path, limit):  # noqa: F811
    """Sinks and summaries need little, however many rows there are, and stop at the limit without a trace."""
    path = tmp_path / "in.parquet"
    pq.write_table(pa.concat_tables([table(500_000, i) for i in range(6)] * 3), path)
    assert sum(c.nbytes for c in pq.read_table(path).columns) > 600 * MB
    c = pl.scan_parquet(path).check(*rules(pl))
    summary = c.summary()
    # What is on its way grows with the threads, so their number is fixed.
    done = subprocess.run([sys.executable, "-c", MEMORY.format(src=SRC, tests=os.path.dirname(__file__)), str(path), str(tmp_path / "out")],
                          capture_output=True, text=True, env={**os.environ, "BLOOD_THREADS": "3"})
    assert done.returncode == 0, done.stderr
    assert json.loads(done.stdout) == [summary] * 3
    good, rejected = tmp_path / "good", tmp_path / "rejected"
    good.write_text("as it was")
    before = in_use()
    for bytes, runs in ((320 * MB, (c.split, lambda: c.annotate().collect())),
                        (5 * MB, (c.summary, lambda: c.sink_parquet(good, rejected), lambda: c.sink_csv(good, rejected)))):
        limit(before + bytes)
        for run in runs:
            with pytest.raises(pl.MemoryLimitError):
                run()
    assert good.read_text() == "as it was" and sorted(p.name for p in tmp_path.iterdir()) == ["good", "in.parquet", "outa", "outb"]
    limit(None)
    assert abs(in_use() - before) < 3 * MB
