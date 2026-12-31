"""Data contracts: `DataFrame.check` and `DataFrame.split` against what Polars says about every rule, in memory, over files, and into files."""

import datetime as dt
import json
import os
import random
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
NULLABLE = {"price", "city"}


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
    """The same rules for either library, each with the columns that it uses."""
    c = x.col
    errors = {"price must be positive": (c("price") > 0, "price"), "must be paid": (c("paid"), "paid"),
              "city must be known": (c("city").is_in(["Oslo", "Rome", "Llanfairpwllgwyngyll"]), "city")}
    warnings = {"few units": (c("units") < 100, "units"), "has a note": (c("note") != "", "note"), "in 2024": (c("day") < dt.date(2025, 1, 1), "day")}
    return errors, warnings


def contract(schema, given, nullable=NULLABLE, **more):
    errors, warnings = ({k: r[0] for k, r in some.items()} for some in given)
    return pl.Contract({k: t.nullable() if k in nullable else t for k, t in schema.items()}, errors=errors, warnings=warnings, **more)


def expected(data, given, nullable=NULLABLE, names=("_errors", "_warnings"), declared=None):
    """All rows with both reasons, and the counts, by Polars: a rule that is null is only broken if no column of it is."""
    f, (errors, warnings) = polars.from_arrow(data), given
    n, col = f.height, polars.col
    errors = {**{f"{c} must not be null": (col(c).is_not_null(), c) for c in declared or f.columns if c not in nullable}, **errors}

    def broken(some):
        found = {}
        for name, (rule, *used) in some.items():
            excuse = polars.any_horizontal([col(u).is_null() for u in used]) if used else polars.lit(False)
            row = f.with_columns(r__=rule).select(r__=polars.when(col("r__").is_null()).then(excuse).otherwise(col("r__")))
            found[name] = row["r__"].to_list()
        return ["; ".join(k for k in found if not found[k][i]) or None for i in range(n)], {k: v.count(False) for k, v in found.items()}

    (bad, bads), (odd, odds) = broken(errors), broken(warnings)
    rejected = sum(x is not None for x in bad)
    counts = {"rows": n, "good": n - rejected, "rejected": rejected, "errors": bads, "warnings": odds}
    return data.append_column(names[0], pa.array(bad, pa.string())).append_column(names[1], pa.array(odd, pa.string())), counts


def halves(marked, names=("_errors", "_warnings")):
    good = pa.compute.is_null(marked[names[0]])
    return marked.filter(good).drop_columns(list(names)), marked.filter(pa.compute.invert(good))


def agrees(f, c, want, tmp_path, csv=False):
    """Every way to use a contract says the same."""
    everything, counts = want
    good, rejected = halves(everything, c.reasons)
    compare(normalise(everything), to_table(f.check(c).collect()))
    a, b, told = f.split(c)
    assert told == counts and list(told["errors"]) == list(counts["errors"])
    compare(normalise(good), to_table(a))
    compare(normalise(rejected), to_table(b))
    x, y = tmp_path / "good.parquet", tmp_path / "rejected.parquet"
    done = f.split(c, good=x, rejected=y)
    assert done.counts == counts
    compare(normalise(good), normalise(pq.read_table(x)))
    compare(normalise(rejected), normalise(pq.read_table(y)))
    compare(normalise(good), to_table(done.good.collect()))
    compare(normalise(rejected), to_table(done.rejected.collect()))
    made = {"good.parquet", "rejected.parquet"}
    if csv:
        x, y = tmp_path / "good.csv", tmp_path / "rejected.csv"
        assert f.split(c, good=x, rejected=y).counts == counts
        for path, half in ((x, a), (y, b)):
            half.write_csv(tmp_path / "again")
            assert path.read_bytes() == (tmp_path / "again").read_bytes()
        made |= {"good.csv", "rejected.csv", "again"}
    assert made == {p for p in os.listdir(tmp_path) if not p.startswith("in")}


@pytest.mark.parametrize("rows", [0, 1, 63, 64, 65, 5000, 16_384, 16_385, 150_000, 400_000])
def test_every_size(tmp_path, rows):
    data = table(rows, rows)
    f = pl.from_arrow(data)
    agrees(f, contract(f.schema, rules(pl)), expected(data, rules(polars)), tmp_path, csv=True)


@pytest.mark.parametrize("bad", [0.0, 0.0001, 0.5, 1.0])
def test_any_part_of_the_rows(tmp_path, bad):
    data = table(200_000, 5, bad)
    f = pl.from_arrow(data)
    agrees(f, contract(f.schema, rules(pl)), expected(data, rules(polars)), tmp_path)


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
    agrees(f, contract(f.schema, rules(pl)), expected(data, rules(polars)), tmp_path)


def test_null():
    """A null in a column is that column's affair and no rule's. A rule that is null for another reason is broken."""
    f = pl.DataFrame({"a": [1, -1, None], "b": [2, None, 0]})
    a, b = pl.col("a"), pl.col("b")
    less = {"a must be below b": a < b}
    assert f.check(pl.Contract({"a": pl.Int64, "b": pl.Int64.nullable()}, errors=less)).rows() == [
        (1, 2, None, None), (-1, None, None, None), (None, 0, "a must not be null", None)]
    assert f.check(pl.Contract({"a": pl.Int64, "b": pl.Int64}, errors=less)).rows()[1:] == [
        (-1, None, "b must not be null", None), (None, 0, "a must not be null", None)]
    both = {"a": pl.Int64.nullable(), "b": pl.Int64.nullable()}
    # 1 / 0 is infinite, 0 / 0 is NaN, and a remainder of zero is null.
    broken = lambda rule: f.split(pl.Contract(both, errors={"it": rule})).counts["rejected"]  # noqa: E731
    assert broken(a % b == 0) == 1 and broken(a % 0 == 0) == 2 and broken(pl.lit(None).cast(pl.Boolean)) == 3
    assert broken(a.is_not_null()) == broken(b.is_not_null()) == 1 and broken(a.is_not_null() | b.is_not_null()) == 0
    # A text that is no number is broken, and one that isn't there isn't.
    s = pl.DataFrame({"s": ["1", "n/a", None]})
    assert s.split(pl.Contract({"s": pl.String.nullable()}, errors={"s must be positive": pl.col("s").cast(pl.Int64, strict=False) > 0})).rejected.rows() == [
        ("n/a", "s must be positive", None)]
    # NaN is a value, and compares as in `filter`.
    x = pl.DataFrame({"x": [float("nan"), 1.0]})
    assert x.split(pl.Contract({"x": pl.Float64}, errors={"small": pl.col("x") <= 5})).counts["rejected"] == 1


def forms(x):
    """Rules of all kinds, with the columns that they use."""
    a, b, s = (x.col(c) for c in "abs")
    return {
        "positive": (a > 0, "a"), "less": (a < b, "a", "b"), "known": (s.is_in(["x", "y"]), "s"), "either": ((a > 0) | (b > 0), "a", "b"),
        "given": ((s != "x") | b.is_not_null(), "s", "b"), "ratio": (a / b > 0.5, "a", "b"), "not": (~(b > 2), "b"),
        "when": (x.when(s == "x").then(a > 0).otherwise(b > 0), "s", "a", "b"), "cast": (s.cast(x.Int64, strict=False) > 0, "s"),
        "shift": (a >= a.shift(1), "a"), "unique": (x.len().over("a") < 4, "a"), "divides": (a % b == 0, "a", "b"), "text": (s.str.contains("[xy]"), "s"),
        "filled": (b.fill_null(-1) > 0, "b"), "both": ((a > 0) & (s.str.len_chars() < 2), "a", "s"),
    }


def test_random_contracts(tmp_path):
    rnd = random.Random(1)
    for turn in range(120):
        rows = rnd.choice([0, 1, 50, 700])
        pick = lambda values, p: [None if rnd.random() < p else rnd.choice(values) for _ in range(rows)]  # noqa: E731, B023
        data = pa.table({"a": pa.array(pick([-2, -1, 1, 2, 3], 0.1), pa.int64()), "b": pa.array(pick([-3, -1, 0, 1, 2, 4], 0.2), pa.int64()),
                         "s": pa.array(pick(["x", "y", "z", "7"], 0.1), pa.string())})
        names = rnd.sample(sorted(forms(pl)), rnd.randint(1, 6))
        k, nullable = rnd.randint(0, len(names)), {c for c in "abs" if rnd.random() < 0.5}
        ours, theirs = (tuple({n: forms(x)[n] for n in some} for some in (names[:k], names[k:])) for x in (pl, polars))
        f = pl.from_arrow(data)
        if turn % 2:
            pq.write_table(data, tmp_path / f"in{turn}", row_group_size=20 if rows else None)
            f = pl.scan_parquet(tmp_path / f"in{turn}")
        agrees(f, contract(f.schema, ours, nullable), expected(data, theirs, nullable), tmp_path)


def test_what_a_contract_is(tmp_path):
    c = contract(pl.from_arrow(table(1)).schema, rules(pl))
    assert repr(c) == "<platelet.Contract: 7 columns, 3 errors, 3 warnings>"
    assert repr(c.columns["price"]) == "Float64.nullable()" and c.columns["id"] == pl.Int64 and c.reasons == ("_errors", "_warnings")
    # It can't change, and dicts that it was made of may.
    columns = {"a": pl.Int64}
    one = pl.Contract(columns)
    columns["b"] = pl.Int64
    assert list(one.columns) == ["a"]
    for change in (lambda: c.columns.update(a=1), lambda: setattr(c, "extra", 1), lambda: c.errors.clear(), lambda: setattr(c, "errors", {})):
        with pytest.raises((AttributeError, TypeError)):
            change()
    # So another is made of it, with more or less in it.
    more = pl.Contract({**c.columns, "b": pl.Int64}, errors={**c.errors, "b must be 1": pl.col("b") == 1}, warnings=c.warnings)
    data = table(3000, 2)
    f = pl.from_arrow(data).with_columns(b=pl.lit(1))
    assert f.split(more).counts == {**(want := expected(data, rules(polars))[1]), "errors": {
        **{k: v for k, v in want["errors"].items() if "null" in k}, "b must not be null": 0, **{k: v for k, v in want["errors"].items() if "null" not in k}, "b must be 1": 0}}
    # The schema of a frame that is as it should be will do.
    assert pl.Contract(f.schema).columns == f.schema


def test_names_of_rules():
    f, a = pl.DataFrame({"a": [0]}), pl.col("a")
    make = lambda **more: pl.Contract({"a": pl.Int64}, **more)  # noqa: E731
    assert f.check(make(errors={"é: ü": a > 0, "x" * 500: (a > 1).alias("unused")})).rows() == [(0, "é: ü; " + "x" * 500, None)]
    for errors, warnings in (({"x": a > 0}, {"x": a > 1}), ({"a must not be null": a > 0}, {})):
        with pytest.raises(ValueError, match="two rules are called"):
            make(errors=errors, warnings=warnings)
    for name in ("", "a; b"):
        with pytest.raises(ValueError, match="names are what tells rules apart"):
            make(errors={name: a > 0})


def test_columns_for_the_reasons(tmp_path):
    data = table(3000, 1)
    names = ("why", "beware")
    f = pl.from_arrow(data)
    agrees(f, contract(f.schema, rules(pl), reasons=names), expected(data, rules(polars), names=names), tmp_path)
    # A frame that was checked can be checked again.
    twice = f.check(contract(f.schema, rules(pl)))
    with pytest.raises(pl.DuplicateColumnError, match='has a column "_errors" already'):
        twice.check(contract(f.schema, rules(pl)))
    assert twice.check(contract(f.schema, rules(pl), reasons=["e", "w"])).columns[-4:] == ["_errors", "_warnings", "e", "w"]
    # Names like those that `split` uses itself.
    odd = pl.DataFrame({"_0": [1, 2], "__0": [3, 4], "___": [5, 6]})
    c = pl.Contract({"_0": pl.Int64, "__0": pl.Int64}, errors={"a": pl.col("_0") > 1, "b": pl.col("__0") > 3}, reasons=("____1", "_warnings"))
    good, rejected, _ = odd.split(c)
    assert good.rows() == [(2, 4, 6)] and rejected.rows(named=True) == [{"_0": 1, "__0": 3, "___": 5, "____1": "a; b", "_warnings": None}]


@pytest.mark.parametrize("count", [1, 62, 63, 64, 200])
def test_many_rules(tmp_path, count):
    data = pa.table({"a": np.random.default_rng(count).integers(0, count + 3, 20_000)})
    make = lambda x: ({f"not {i}": (x.col("a") != i, "a") for i in range(count)}, {f"below {i}": (x.col("a") < i, "a") for i in range(1, count + 1)})  # noqa: E731
    f = pl.from_arrow(data)
    agrees(f, contract(f.schema, make(pl)), expected(data, make(polars)), tmp_path)


def test_rules_about_more_than_a_row(tmp_path):
    rng = np.random.default_rng(2)
    data = pa.table({"key": rng.integers(0, 60_000, 50_000), "v": rng.random(50_000)})
    make = lambda x: ({"once": (x.len().over("key") == 1, "key"), "near the mean": (x.col("v") < x.col("v").mean() * 1.9, "v")}, {"many rows": (x.len() > 60_000,)})  # noqa: E731
    pq.write_table(data, tmp_path / "in0.parquet")
    f = pl.scan_parquet(tmp_path / "in0.parquet")
    c = contract(f.schema, make(pl))
    agrees(f, c, expected(data, make(polars)), tmp_path)
    assert "holds all rows" in f.check(c).explain()


def test_only_some_kinds_of_rules(tmp_path):
    data = table(9000, 3)
    f = pl.from_arrow(data)
    for errors, warnings in ((True, False), (False, True), (False, False)):
        pick = lambda x: [r if keep else {} for r, keep in zip(rules(x), (errors, warnings))]  # noqa: E731, B023
        agrees(f, contract(f.schema, pick(pl)), expected(data, pick(polars)), tmp_path)
        agrees(f, contract(f.schema, pick(pl), f.columns), expected(data, pick(polars), f.columns), tmp_path)
    # Nothing at all is asked for.
    assert f.split(pl.Contract({})).counts == {"rows": 9000, "good": 9000, "rejected": 0, "errors": {}, "warnings": {}}
    agrees(f, pl.Contract({}), expected(data, ({}, {}), f.columns), tmp_path)


def test_columns(tmp_path):
    f = pl.DataFrame({"a": [1], "more": [2], "s": ["x"]})
    # Columns that the contract doesn't have go through, and the order doesn't matter.
    assert f.split(pl.Contract({"s": pl.String, "a": pl.Int64})).good.rows() == [(1, 2, "x")]
    wrong = pl.Contract({"b": pl.Date, "a": pl.Int32, "s": pl.String.nullable(), "more": pl.Int8.nullable()})
    for use in (f.check, f.split, f.lazy().filter(pl.col("a") > 1).check, lambda c: f.split(c, good=tmp_path / "a.csv", rejected=tmp_path / "b.csv")):
        with pytest.raises(pl.ColumnNotFoundError) as e:
            use(wrong)
        assert str(e.value).splitlines()[1:] == ['  column "b" (Date) is missing', '  column "a" is Int64, not Int32', '  column "more" is Int64, not Int8']
    with pytest.raises(pl.TypeMismatchError, match='column "a" is Int64, not Int32'):
        f.check(pl.Contract({"a": pl.Int32}))
    assert not os.listdir(tmp_path)


A = pl.col("a")


@pytest.mark.parametrize("given, error, text", [
    (dict(columns=[("a", pl.Int64)]), TypeError, "columns takes a dict such as"),
    (dict(columns={"a": int}), TypeError, 'the column "a" takes a type such as pl.Int64, not the class int'),
    (dict(columns={"a": "Int64"}), TypeError, 'the column "a" takes a type'),
    (dict(columns={1: pl.Int64}), TypeError, "names that are text"),
    (dict(errors=A > 0), TypeError, "errors takes a dict such as"),
    (dict(errors=[A > 0]), TypeError, "errors takes a dict such as"),
    (dict(warnings=[A > 0]), TypeError, "warnings takes a dict such as"),
    (dict(errors={"x": True}), TypeError, 'the rule "x" takes a condition'),
    (dict(errors={"x": "a"}), TypeError, 'the rule "x" takes a condition'),
    (dict(errors={1: A > 0}), TypeError, "names that are text"),
    (dict(errors={"x": A}), pl.TypeMismatchError, 'the rule "x" is Int64, not a condition'),
    (dict(warnings={"big": A + 1}), pl.TypeMismatchError, 'the rule "big" is Int64'),
    (dict(errors={"x": pl.col("zz") > 0}), pl.ColumnNotFoundError, 'the rule "x" uses column "zz", which the contract doesn\'t declare'),
    (dict(errors={"x": pl.len().over("zz") == 1}), pl.ColumnNotFoundError, "zz"),
    (dict(errors={"x": pl.col("s") > 0}), pl.TypeMismatchError, 'in the rule "x": cannot compare'),
    (dict(reasons="ab"), TypeError, "two names"),
    (dict(reasons=("x",)), ValueError, "two names"),
    (dict(reasons=("x", "x")), ValueError, "two names"),
    (dict(reasons=(1, 2)), TypeError, "two names"),
    (dict(reasons=None), TypeError, "two names"),
    (dict(reasons=("a", "b")), pl.DuplicateColumnError, 'has a column "a"'),
])
def test_wrong_contracts_are_told_at_once(given, error, text):
    with pytest.raises(error, match=text):
        pl.Contract(**{"columns": {"a": pl.Int64, "s": pl.String}, **given})


def test_wrong_calls(tmp_path):
    f, c = pl.DataFrame({"a": [1]}), pl.Contract({"a": pl.Int64})
    for use in (f.check, f.split):
        for wrong in ({"a": pl.Int64}, A > 0, None, pl.Contract):
            with pytest.raises(TypeError, match="pl.Contract"):
                use(wrong)
    file = lambda name: tmp_path / name  # noqa: E731
    for paths in ({"good": file("a.csv")}, {"rejected": file("a.csv")}):
        with pytest.raises(TypeError, match="both files or none"):
            f.split(c, **paths)
    for a, b in (("a.csv", "b.parquet"), ("a", "b"), ("a.txt", "b.txt"), ("a.csv.gz", "b.csv.gz")):
        with pytest.raises(ValueError, match="two .parquet files or two .csv files"):
            f.split(c, good=file(a), rejected=file(b))
    with pytest.raises(TypeError):
        f.split(c, good=1, rejected=2)
    with pytest.raises(TypeError):
        f.split(c, file("a.csv"), file("b.csv"))
    # A type that may hold nulls is for contracts only.
    for wrong in (lambda: A.cast(pl.Int64.nullable()), lambda: pl.DataFrame({"a": [1]}, schema={"a": pl.Int64.nullable()})):
        with pytest.raises(TypeError, match="[Nn]ullable"):
            wrong()
    assert not os.listdir(tmp_path)
    assert f.split(c, good=str(file("a.CSV")), rejected=file("b.csv")).good.rows() == [(1,)]


def test_types_that_are_read_and_not_made(tmp_path):
    """The rows go through whatever the types of the columns are, and any type can be declared."""
    from test_parquet import TABLE, in_micros

    data = in_micros(TABLE).append_column("n", pa.array(range(TABLE.num_rows)))
    f = pl.from_arrow(data)
    make = lambda x: ({"third": (x.col("n") % 3 != 0, "n")}, {"even": (x.col("n") % 2 == 0, "n")})  # noqa: E731
    nullable = set(f.columns[::2]) - {"n"}
    agrees(f, contract(f.schema, make(pl), nullable), expected(data, make(polars), nullable), tmp_path)


def test_two_files_or_none(tmp_path):
    f = pl.from_arrow(table(200_000, 4))
    c = contract(f.schema, rules(pl))
    fails = f.with_columns(boom=pl.col("note").str.slice(0, 3).cast(pl.Int64))
    for end in (".parquet", ".csv"):
        good, rejected = tmp_path / f"good{end}", tmp_path / f"rejected{end}"
        for path in (good, rejected):
            path.write_text("as it was")
        with pytest.raises(pl.CastError):
            fails.split(c, good=good, rejected=rejected)
        # Neither path may be a directory, or in one that isn't there.
        there = tmp_path / f"in{end}"
        there.mkdir()
        for a, b in ((good, there), (there, rejected), (good, tmp_path / "no" / f"x{end}"), (tmp_path / "no" / f"x{end}", rejected)):
            with pytest.raises(OSError):
                f.split(c, good=a, rejected=b)
        there.rmdir()
        assert {p.name: p.read_text() for p in tmp_path.iterdir()} == {good.name: "as it was", rejected.name: "as it was"}
        link = tmp_path / f"link{end}"
        link.symlink_to(good)
        for a, b in ((good, good), (good, f"{tmp_path}/./good{end}"), (good, link), *([(good, tmp_path / f"GOOD{end}")] if sys.platform in ("darwin", "win32") else [])):
            with pytest.raises(ValueError, match="needs two files"):
                f.split(c, good=a, rejected=b)
        for path in (link, good, rejected):
            path.unlink()


def test_a_source_may_be_replaced(tmp_path):
    data = table(50_000, 8)
    path = tmp_path / "in.parquet"
    pq.write_table(data, path)
    want, counts = expected(data, rules(polars))
    f = pl.scan_parquet(path)
    assert f.split(contract(f.schema, rules(pl)), good=path, rejected=tmp_path / "rejected.parquet").counts == counts
    compare(normalise(halves(want)[0]), normalise(pq.read_table(path)))


def test_the_plan_is_lazy_and_reads_only_what_it_needs():
    f = pl.from_arrow(table(100, 9)).lazy().filter(pl.col("units") > 1)
    c = contract(f.schema, rules(pl))
    marked = f.check(c)
    plan = marked.select("id", "_errors").explain()
    assert "_warnings" not in plan.splitlines()[0]
    assert '"price must be positive": ("price" > 0)' in plan
    # More steps may follow, and a filter on the reasons is a filter.
    good, rejected, counts = f.split(c)
    assert marked.filter(pl.col("_errors").is_null()).drop("_errors", "_warnings").rows() == good.rows()
    assert marked.filter(pl.col("_errors").is_not_null()).rows() == rejected.rows()
    assert sum(n for _, _, n in marked.group_by("_errors", "_warnings").len().rows()) == counts["rows"]


def test_few_rejected_rows_do_not_keep_the_others():
    f = pl.from_arrow(table(1_000_000, 11, 0.0001))
    before = in_use()
    good, rejected, counts = f.split(contract(f.schema, rules(pl)))
    want = rejected.rows()
    del good
    assert 0 < counts["rejected"] < 2000 and in_use() - before < 10 * MB
    assert rejected.rows() == want


SCRIPT = """
import sys, hashlib, json
sys.path.insert(0, {src!r}); sys.path.insert(0, {tests!r})
import platelet as pl
from test_contracts import contract, rules
path, out = sys.argv[1:]
f = pl.scan_parquet(path)
c = contract(f.schema, rules(pl))
a, b, counts = f.split(c)
told = [counts, f.split(c, good=out + "a.parquet", rejected=out + "b.parquet").counts]
print(json.dumps([told, [hashlib.sha256(open(out + x + ".parquet", "rb").read()).hexdigest() for x in "ab"], hashlib.sha256(repr(b.rows()).encode()).hexdigest()]))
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
from test_contracts import contract, rules
path, out = sys.argv[1:]
f = pl.scan_parquet(path)
c = contract(f.schema, rules(pl))
pl.set_memory_limit(320_000_000)
print(json.dumps([f.split(c, good=out + "a" + end, rejected=out + "b" + end).counts for end in (".parquet", ".csv")]))
"""


def test_memory(tmp_path, limit):  # noqa: F811
    """Files need little, however many rows there are, and an audit too. Both stop at the limit without a trace."""
    path = tmp_path / "in.parquet"
    pq.write_table(pa.concat_tables([table(500_000, i) for i in range(6)] * 3), path)
    assert sum(c.nbytes for c in pq.read_table(path).columns) > 600 * MB
    f = pl.scan_parquet(path)
    c = contract(f.schema, rules(pl))
    audit = f.check(c).group_by("_errors", "_warnings").len()
    rows = audit.rows()
    # What is on its way grows with the threads, so their number is fixed.
    done = subprocess.run([sys.executable, "-c", MEMORY.format(src=SRC, tests=os.path.dirname(__file__)), str(path), str(tmp_path / "out")],
                          capture_output=True, text=True, env={**os.environ, "BLOOD_THREADS": "3"})
    assert done.returncode == 0, done.stderr
    counts, again = json.loads(done.stdout)
    assert counts == again and counts["rows"] == 9_000_000 == sum(r[2] for r in rows) and counts["rejected"] == sum(r[2] for r in rows if r[0])
    good, rejected = tmp_path / "good", tmp_path / "rejected"
    good.with_suffix(".csv").write_text("as it was")
    into = lambda end: f.split(c, good=good.with_suffix(end), rejected=rejected.with_suffix(end))  # noqa: E731
    before = in_use()
    for bytes, runs in ((320 * MB, (lambda: f.split(c), lambda: f.check(c).collect())), (5 * MB, (audit.collect, lambda: into(".parquet"), lambda: into(".csv")))):
        limit(before + bytes)
        for run in runs:
            with pytest.raises(pl.MemoryLimitError):
                run()
    assert good.with_suffix(".csv").read_text() == "as it was"
    assert sorted(p.name for p in tmp_path.iterdir()) == ["good.csv", "in.parquet", "outa.csv", "outa.parquet", "outb.csv", "outb.parquet"]
    limit(None)
    assert abs(in_use() - before) < 3 * MB
