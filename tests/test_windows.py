"""Windows, checked against a plain computation in Python: every place where a group, a block or a run of a window can begin or end."""

import datetime
import math
import random

import polars
import pyarrow as pa
import pytest

from harness import import_platelet

MAX = 2**63 - 1
NAN = math.nan


@pytest.fixture(scope="module")
def pl():
    return import_platelet()


def values(frame, name="z"):
    return pa.table(frame.collect())[name].to_pylist()


def windows(rows, size, ahead):
    for i in range(len(rows)):
        yield rows[max(i + ahead + 1 - size, 0):i + ahead + 1]


FOLDS = {"sum": sum, "min": min, "max": max, "mean": lambda xs: sum(xs) / len(xs)}


@pytest.mark.parametrize("center", [False, True])
@pytest.mark.parametrize("fold", FOLDS)
@pytest.mark.parametrize("nulls", [0, 0.3])
def test_every_window_size(pl, fold, center, nulls):
    """Sizes around the length of the table and of its groups, each with every limit on missing values."""
    r = random.Random(size_seed := 7)
    rows = [None if r.random() < nulls else r.randrange(-99, 99) for _ in range(23)]
    f = pl.DataFrame({"a": rows, "g": [i % 2 for i in range(23)], "o": r.sample(range(23), 23)})
    for size in [*range(1, 27), 10**6, 2**62]:
        ahead = (size - 1) // 2 if center else 0
        for least in {1, min(2, size), size}:
            def want(xs):
                seen = [[v for v in w if v is not None] for w in windows(xs, min(size, 60), min(ahead, 30))]
                return [None if len(w) < least else FOLDS[fold](w) for w in seen]
            e = getattr(pl.col("a"), f"rolling_{fold}")(size, min_samples=least, center=center)
            assert values(f.select(z=e)) == want(rows), (size, least, size_seed)
            table = pa.table(f.select("a", "g", "o", z=e.over("g", order_by="o")).sort("g", "o").collect()).to_pydict()
            assert table["z"] == want(table["a"][:12]) + want(table["a"][12:])


@pytest.mark.parametrize("n", [262_143, 262_144, 262_145, 700_000])
def test_windows_across_units(pl, n):
    """Rows as they lie are done in lots side by side. A window that reaches into another lot has all of its rows."""
    r = random.Random(n)
    f = polars.DataFrame({"i": [r.randrange(-99, 99) if r.random() < 0.9 else None for _ in range(n)]})
    mine = pl.from_arrow(f.to_arrow())
    empty = polars.when(polars.int_range(polars.len()).is_between(5, n - 5)).then(None).otherwise(polars.col("i"))

    def calls(x):
        i = x.col("i")
        return {"cum_sum": i.cum_sum(), "cum_min": i.cum_min(), "cum_max": i.cum_max(), "fill": i.forward_fill(), "back": i.backward_fill(1),
                "short": i.rolling_sum(3), "center": i.rolling_max(1000, center=True, min_samples=1), "mean": i.rolling_mean(100, min_samples=1),
                "long": i.rolling_min(300_000, min_samples=1), "longer": i.rolling_sum(500_000, min_samples=1, center=True)}
    for name in calls(pl):
        got, want = values(mine.select(z=calls(pl)[name])), f.select(z=calls(polars)[name])["z"].to_list()
        if name == "mean":
            got, want = ([None if v is None else round(v, 9) for v in x] for x in (got, want))
        assert got == want, name
    # Gaps that are longer than a lot.
    f = f.select(i=empty)
    mine = pl.from_arrow(f.to_arrow())
    for name in ("fill", "back", "cum_sum", "long"):
        assert values(mine.select(z=calls(pl)[name])) == f.select(z=calls(polars)[name])["z"].to_list(), name


def test_only_what_is_in_the_window_counts(pl):
    f = pl.DataFrame({"a": [1.0, NAN, math.inf, 1e16, 1.0, -1e16, 1.0, 1.0]})
    got = values(f.select(z=pl.col("a").rolling_sum(2)))
    assert got[0] is None and math.isnan(got[1]) and math.isnan(got[2]) and got[3:] == [math.inf, 1e16, 1 - 1e16, 1 - 1e16, 2.0]
    f = pl.DataFrame({"a": [MAX, 1, -5, MAX, -1, 1]})
    with pytest.raises(pl.OverflowError, match='rolling_sum of Int64 column "a"'):
        f.select(z=pl.col("a").rolling_sum(2)).collect()
    # Part of a window may be too large when all of it isn't.
    assert values(f.select(z=pl.col("a").rolling_sum(3))) == [None, None, MAX - 4, MAX - 4, MAX - 6, MAX]
    assert values(f.select(z=pl.col("a").rolling_mean(6)))[5] == pytest.approx((2 * MAX - 4) / 6)


def test_a_sum_across_lots_that_only_fits_as_a_whole(pl):
    """The rows before a lot are there for its windows, and what they come to by themselves is nobody's result."""
    n = 262_144
    rows = [0] * (2 * n)
    rows[n - 3:n + 1] = -5, MAX, 5, -5
    f = pl.DataFrame({"a": rows})
    got = values(f.select(z=pl.col("a").rolling_sum(3, min_samples=1)))
    assert got[n - 2:n + 2] == [MAX - 5, MAX, MAX, 0]
    with pytest.raises(pl.OverflowError):
        f.select(z=pl.col("a").rolling_sum(2)).collect()


def test_changes(pl):
    f = pl.from_arrow(pa.table({"a": pa.array([4, 2, 3, None, 6], pa.uint8()), "x": [1.0, 1.0 + 1e-12, 0.0, 5.0, None]}))
    assert values(f.select(z=pl.col("a").pct_change())) == [None, -0.5, 0.5, None, None]
    assert values(f.select(z=pl.col("x").pct_change()))[1:4] == [1.0 + 1e-12 - 1.0, -1.0, math.inf]
    assert values(f.select(z=pl.col("x").diff(-1)))[2:] == [-5.0, None, None]
    with pytest.raises(pl.OverflowError, match="cast to a wider type"):
        f.select(pl.col("a").diff()).collect()


def test_order_by(pl):
    f = pl.DataFrame({"k": [1, 1, 1, 1, 2, 2], "o": [3, 1, None, 2, 5, 4], "t": ["b", "b", None, "a much longer text", "z", "z"], "x": [1, 2, 3, None, 5, 6]})
    x, z = pl.col("x"), lambda e: values(f.select(z=e))
    assert z(x.cum_sum().over("k", order_by="o")) == [6, 5, 3, None, 11, 6]
    assert z(x.cum_sum().over("k", order_by="o", descending=True)) == [4, 6, 3, None, 5, 11]
    assert z(x.cum_sum().over("k", order_by="o", nulls_last=True)) == [3, 2, 6, None, 11, 6]
    assert z(x.cum_sum().over(order_by=pl.col("o") * -1)) == [15, 17, 3, None, 8, 14]
    # Rows that tie stay as they lie.
    assert z(x.shift(1).over("k", order_by="t")) == [None, 1, None, 3, None, 5]
    assert z(x.first().over("k", order_by="o")) == [3, 3, 3, 3, 6, 6] and z(x.last().over(order_by="o")) == [5] * 6
    assert z(x.sum().over(order_by="o")) == [17] * 6 and z((x - x.sum()).over(order_by="o")) == [-16, -15, -14, None, -12, -11]
    assert z(x.over("k", order_by="o")) == [1, 2, 3, None, 5, 6]


def test_no_rows(pl):
    f = pl.DataFrame({"a": [1], "g": [1]}).filter(pl.col("a") > 1)
    a = pl.col("a")
    for e in (a.cum_sum(), a.rolling_mean(3), a.forward_fill(), a.shift(1)):
        for w in (e, e.over("g"), e.over("g", order_by="a"), e.over(order_by="a")):
            assert values(f.select(z=w)) == []


def test_refusals(pl):
    f = pl.DataFrame({"a": [1], "s": ["x"], "d": [datetime.date(2024, 1, 1)]})
    a = pl.col("a")
    for e, error, text in [
        (lambda: a.rolling_sum(0), ValueError, "window_size must be at least 1"), (lambda: a.rolling_sum(-1), ValueError, "window_size"),
        (lambda: a.rolling_sum(2, min_samples=3), ValueError, "min_samples must be from 1 to window_size"), (lambda: a.rolling_sum(2, min_samples=0), ValueError, "min_samples"),
        (lambda: a.rolling_sum(1.5), TypeError, "window_size"), (lambda: a.forward_fill(-1), ValueError, "limit"), (lambda: a.over(), TypeError, "over takes a key"),
        (lambda: pl.col("s").rolling_sum(2), pl.TypeMismatchError, "rolling_sum"), (lambda: pl.col("d").cum_sum(), pl.TypeMismatchError, "cum_sum"),
        (lambda: pl.col("s").cum_max(), NotImplementedError, "cum_max of String"), (lambda: pl.col("d").rolling_mean(2), NotImplementedError, "rolling_mean of Date"),
        (lambda: a.cum_sum().over("s", order_by=a.sum()), NotImplementedError, "keys of over"), (lambda: a.cum_sum().over("s", order_by="zz"), pl.ColumnNotFoundError, "zz"),
    ]:
        with pytest.raises(error, match=text):
            f.select(z=e())


def test_how_they_print(pl):
    e = pl.col("a").cum_sum().over("g", order_by=["b", "c"], descending=True)
    assert repr(e) == "col('a').cum_sum().over(col('g'), order_by=[col('b'), col('c')], descending=True)"
    assert repr(pl.col("a").sum().over("g")) == "col('a').sum().over(col('g'))"
    f = pl.DataFrame({"a": [1], "g": [1]})
    assert '"a".sum().over("g") as z' in f.with_columns(z=pl.col("a").sum().over("g")).explain()
    assert '.over("g", order_by "a" descending) as z' in f.with_columns(z=pl.col("a").shift(1).over("g", order_by="a", descending=True)).explain()
