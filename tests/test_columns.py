"""Work on whole columns in memory that has a way of its own for many rows: the first rows of a sort, quantiles, aggregates of all rows, division by one number, and
text short enough to lie in its view. Python says what is right."""

import math
import random
import statistics
from fractions import Fraction

import pyarrow as pa
import pytest

from harness import import_platelet

pl = import_platelet()
NAN, INF = float("nan"), float("inf")


def with_nulls(rng, values, share=0.1):
    return [None if rng.random() < share else v for v in values]


def one(frame, expr):
    return frame.select(expr.alias("x")).collect().to_dict()["x"][0]


def same(a, b):
    return a is b or (a is not None and b is not None and ((a != a and b != b) or (a == b and math.copysign(1, a) == math.copysign(1, b))))


COLUMNS = {
    "random": lambda rng, n: [rng.randrange(-(1 << 40), 1 << 40) for _ in range(n)],
    "ties": lambda rng, n: [rng.randrange(20) for _ in range(n)],
    "one value": lambda rng, n: [7] * n,
    "ascends": lambda rng, n: list(range(n)),
    "descends": lambda rng, n: list(range(n, 0, -1)),
    "extremes": lambda rng, n: [rng.choice([-(1 << 63), (1 << 63) - 1, 0]) for _ in range(n)],
    "floats": lambda rng, n: [rng.choice([rng.gauss(0, 1), NAN, INF, -INF]) for _ in range(n)],
    "texts": lambda rng, n: [f"{rng.choice(['same beginning', 'x', ''])}{rng.randrange(n)}" for _ in range(n)],
}


@pytest.mark.parametrize("nulls", [0, 0.1, 0.9])
@pytest.mark.parametrize("name", COLUMNS)
def test_first_rows_of_a_sort(name, nulls):
    """They are the first of all rows in order, ties included."""
    rng = random.Random(f"{name} {nulls}")
    n = 60_000
    a, row = with_nulls(rng, COLUMNS[name](rng, n), nulls), list(range(n))
    b = [rng.randrange(5) for _ in range(n)]
    frame = pl.from_arrow(pa.table({"a": a, "b": b, "row": row}))
    places = {v: i for i, v in enumerate(sorted({v for v in a if v is not None and v == v}, key=lambda v: v.encode() if isinstance(v, str) else v))}
    for down in False, True:
        for last in False, True:
            # NaN is the largest number.
            rank = [((v is None) == last, 0 if v is None else (-1 if down else 1) * places.get(v, len(places))) for v in a]
            for more in False, True:
                want = sorted(row, key=lambda i: (rank[i], b[i]) if more else rank[i])
                ordered = frame.lazy().sort("a", *["b"] * more, descending=[down] + [False] * more, nulls_last=last)
                for skip, k in (0, 1), (0, 10), (5, 300), (0, 0):
                    got = ordered.slice(skip, k).select("row").collect().to_dict()["row"]
                    assert got == want[skip : skip + k], (down, last, more, skip, k)
                assert ordered.rename({"row": "r"}).head(3).collect().to_dict()["r"] == want[:3]


@pytest.mark.parametrize("nulls", [0, 0.2])
@pytest.mark.parametrize("name", [n for n in COLUMNS if n != "texts"])
def test_quantiles_of_many_rows(name, nulls):
    rng = random.Random(f"{name} {nulls}")
    n = 300_000
    values = with_nulls(rng, COLUMNS[name](rng, n), nulls)
    frame = pl.from_arrow(pa.table({"a": values}))
    order = sorted((v for v in values if v is not None), key=lambda v: (v != v, v))
    for q in 0.0, 0.001, 0.25, 0.5, 0.9, 1.0:
        place = (len(order) - 1) * q
        low, part = order[int(place)], place - int(place)
        high = order[int(place) + 1] if part else low
        want = float(low) if low == high or part == 0 else part * (float(high) - float(low)) + float(low)
        got = one(frame, pl.col("a").quantile(q, interpolation="linear"))
        assert (got != got and want != want) or got == want or math.isclose(got, want, rel_tol=1e-12), (q, got, want)


def test_quantiles_of_values_that_a_sample_misses():
    """Every row that is sampled has one value, and most others don't."""
    n = 65536 * 8
    a = [0 if i % 8 == 0 else 1 + i for i in range(n)]
    order = sorted(a)
    assert one(pl.DataFrame({"a": a}), pl.col("a").median()) == (order[n // 2 - 1] + order[n // 2]) / 2
    a = [n if i % 8 == 0 else i for i in range(n)]
    order = sorted(a)
    assert one(pl.DataFrame({"a": a}), pl.col("a").median()) == (order[n // 2 - 1] + order[n // 2]) / 2
    empty = pl.from_arrow(pa.table({"a": pa.array([None] * n, pa.float64())}))
    assert one(empty, pl.col("a").median()) is None


@pytest.mark.parametrize("n", [1, 15, 16, 17, 64, 65, 1000])
def test_aggregates_of_all_rows(n):
    rng = random.Random(n)
    for t in range(60):
        kind = t % 4
        values = [
            lambda: [rng.randrange(-(1 << 62), 1 << 62) for _ in range(n)],
            lambda: [rng.gauss(rng.choice([0, 1e9]), 1) for _ in range(n)],
            lambda: [rng.choice([0.0, -0.0, 1.0, -1.0, INF, -INF, NAN]) for _ in range(n)],
            lambda: [rng.choice([0.1, 0.1, 1e300]) for _ in range(n)],
        ][kind]()
        if t % 3:
            values = with_nulls(rng, values, 0.4)
        frame = pl.from_arrow(pa.table({"a": pa.array(values, pa.int64() if kind == 0 else pa.float64())}))
        some = [v for v in values if v is not None]
        # NaN is the largest number, and -0.0 is less than 0.0.
        order = sorted(some, key=lambda v: (v != v, v, math.copysign(1, v)))
        a = pl.col("a")
        assert same(one(frame, a.min()), order[0] if some else None)
        assert same(one(frame, a.max()), order[-1] if some else None)
        assert same(one(frame, a.first()), values[0]) and same(one(frame, a.last()), values[-1])
        if kind < 2:
            got = one(frame, a.var())
            assert (got is None and len(some) < 2) or math.isclose(got, statistics.variance(map(Fraction, some)), rel_tol=1e-9), (got, some)


def test_variance_of_equal_values_is_zero():
    for v in 0.1, 1e300, -7.3:
        frame = pl.DataFrame({"a": [v] * 1001, "g": [0] * 1001})
        assert one(frame, pl.col("a").std()) == 0.0
        assert frame.group_by("g").agg(pl.col("a").var()).collect().to_dict()["a"] == [0.0]


def test_text_aggregates_of_all_rows():
    rng = random.Random(3)
    for n in 1, 10, 3000:
        for _ in range(20):
            s = with_nulls(rng, ["".join(rng.choice("ab\0é") for _ in range(rng.choice([0, 2, 8, 9, 14]))) for _ in range(n)], 0.3)
            frame = pl.from_arrow(pa.table({"s": pa.array(s, pa.string())}))
            some = sorted((v for v in s if v is not None), key=str.encode) or [None]
            got = [one(frame, e) for e in (pl.col("s").min(), pl.col("s").max(), pl.col("s").first(), pl.col("s").last(), pl.col("s").n_unique())]
            assert got == [some[0], some[-1], s[0], s[-1], len(set(s))]


def test_different_floats():
    """Zeros of two signs are one value, and so is every NaN."""
    frame = pl.DataFrame({"g": [0, 0, 0, 1, 1, 1, 1], "a": [0.0, -0.0, 1.0, NAN, -NAN, None, 2.0]})
    assert one(frame, pl.col("a").n_unique()) == 5
    assert frame.group_by("g").agg(pl.col("a").n_unique()).sort("g").collect().to_dict()["a"] == [2, 3]


def test_division_by_one_number():
    rng = random.Random(5)
    edges = [0, 1, -1, (1 << 63) - 1, -(1 << 63), 1 << 62, -(1 << 62)]
    for d in [2, 3, 5, 7, 10, 64, 100, 641, 1000, 86400, (1 << 31) - 1, 1 << 31, (1 << 32) + 1, 10**15, 1 << 62, (1 << 62) + 1, (1 << 63) - 1, 1, -1, -7, 0] + [rng.randrange(2, 1 << rng.randrange(2, 63)) for _ in range(60)]:
        near = [m * d + o for m in (rng.randrange(-1000, 1000), rng.randrange(-(1 << 63), 1 << 63) // (d or 1)) for o in (-1, 0, 1)]
        a = edges + [v for v in near if -(1 << 63) <= v < 1 << 63] + [rng.randrange(-(1 << 63), 1 << 63) for _ in range(150)]
        if d == -1:
            a = [v for v in a if v != -(1 << 63)]
        got = pl.from_arrow(pa.table({"a": pa.array(a, pa.int64())})).select((pl.col("a") // d).alias("q"), (pl.col("a") % d).alias("r")).collect().to_dict()
        assert got["q"] == [v // d if d else None for v in a], d
        assert got["r"] == [v % d if d else None for v in a], d


def test_membership_of_few_and_many():
    rng = random.Random(6)
    for size in 1, 2, 16, 17, 40:
        for values in [rng.randrange(60) for _ in range(500)], [rng.choice([0.0, -0.0, NAN, 1.5, 2.0, 3.0 * rng.randrange(20)]) for _ in range(500)]:
            of = rng.sample(sorted({v for v in values if v == v}), min(size, len({v for v in values if v == v})))
            a = with_nulls(rng, values)
            got = pl.from_arrow(pa.table({"a": a})).select(pl.col("a").is_in(of)).collect().to_dict()["a"]
            assert got == [None if v is None else v in of for v in a]


def test_short_texts():
    """Text of up to 12 bytes lies in its view."""
    rng = random.Random(7)
    letters = "azAZ@[`{mM09 é日\U0001f600\0"
    a = ["".join(rng.choice(letters) for _ in range(rng.randrange(16))) for _ in range(4000)] + ["ß", "İ", "x" * 12, "y" * 13]
    b = with_nulls(rng, rng.sample(a, len(a)))
    frame = pl.from_arrow(pa.table({"a": a, "b": pa.array(b, pa.string())}))
    s = pl.col("a").str
    got = frame.select(s.to_uppercase().alias("up"), s.to_lowercase().alias("low"), (pl.col("a") + pl.col("b")).alias("both"), s.len_chars().alias("n")).collect().to_dict()
    assert got["up"] == [x.upper() for x in a]
    assert got["low"] == [x.lower() for x in a]
    assert got["both"] == [None if y is None else x + y for x, y in zip(a, b)]
    assert got["n"] == [len(x) for x in a]
    for start in "", "a", "az", "é", "aé", "azAZ", "azAZ@", "日\U0001f600", a[5]:
        got = frame.select(pl.col("b").str.starts_with(start).alias("x")).collect().to_dict()["x"]
        assert got == [None if y is None else y.startswith(start) for y in b], start


@pytest.mark.parametrize("n", [5, 70_000, 200_000])
def test_shift_by_moving_blocks(n):
    a, s = list(range(n)), [f"text number {i}" for i in range(n)]
    frame = pl.from_arrow(pa.table({"a": a, "s": s})).lazy().filter(pl.col("a") >= 0).collect()
    for k in 1, -1, 3, -4, n - 1, 1 - n, n, -n, n + 7, 0:
        def moved(v, fill=None):
            return ([fill] * min(k, n) + v[: max(n - k, 0)]) if k >= 0 else v[min(-k, n) :] + [fill] * min(-k, n)
        got = frame.select("a", pl.col("a").shift(k).alias("b"), pl.col("s").shift(k).alias("t"), pl.col("a").shift(k, fill_value=9).alias("c"),
                           pl.col("s").shift(k, fill_value="-").alias("u"), (pl.col("a") + 1).shift(k).alias("d")).collect().to_dict()
        assert got == {"a": a, "b": moved(a), "t": moved(s), "c": moved(a, 9), "u": moved(s, "-"), "d": moved([x + 1 for x in a])}, k


@pytest.mark.parametrize("nulls", [0, 0.1])
def test_sorted_keys_are_read_back(nulls):
    """Beyond half a million rows columns move along with the keys, and an integer key is read from the words that rows are sorted by."""
    rng = random.Random(f"back {nulls}")
    n = 600_000
    t = {"i": [rng.randrange(-1000, 1000) for _ in range(n)], "wide": [rng.randrange(-(1 << 63), 1 << 63) for _ in range(n)], "k": [rng.randrange(7) for _ in range(n)]}
    t = {name: with_nulls(rng, v, nulls) for name, v in t.items()}
    t["row"] = list(range(n))
    frame = pl.from_arrow(pa.table({k: pa.array(v, pa.int64()) for k, v in t.items()}))
    for keys in ["i"], ["k", "i"], ["wide"], ["k", "wide"]:
        down, last = [rng.random() < 0.5 for _ in keys], rng.random() < 0.5
        got = frame.sort(*keys, descending=down, nulls_last=last).collect().to_dict()
        ranks = list(zip(*([((v is None) == last, 0 if v is None else -v if d else v) for v in t[k]] for k, d in zip(keys, down))))
        want = sorted(range(n), key=ranks.__getitem__)
        for name, v in t.items():
            assert got[name] == [v[i] for i in want], (keys, down, last, name)


@pytest.mark.parametrize("size", [1, 2, 3, 7, 8, 9, 50, 63, 64, 65, 4096, 5000, 8191, 8192, 8193, 20_000, 80_000])
@pytest.mark.parametrize("center", [False, True])
def test_windows_of_many_rows(size, center):
    """Windows of up to 8192 rows are put together from narrower ones, a piece of the rows at a time, and longer ones from runs."""
    n = 70_000
    rng = random.Random(size)
    for nulls in 0, 0.3:
        ints = with_nulls(rng, [rng.randrange(-10**12, 10**12) for _ in range(n)], nulls)
        # Sums of these are exact, in whatever order they are added.
        floats = [None if v is None else float(v % 1000) for v in ints]
        frame = pl.from_arrow(pa.table({"i": ints, "f": pa.array(floats, pa.float64())}))
        ahead = (size - 1) // 2 if center else 0
        for least in {1, size}:
            def fold(x, name):
                return getattr(pl.col(x), f"rolling_{name}")(size, min_samples=least, center=center)
            got = frame.select(low=fold("i", "min"), high=fold("f", "max"), sum=fold("f", "sum"), mean=fold("f", "mean")).collect().to_dict()
            count, sums = [0], [0.0]
            for v in floats:
                count.append(count[-1] + (v is not None))
                sums.append(sums[-1] + (v or 0.0))
            for row in [*range(40), *(rng.randrange(n) for _ in range(150)), 16383, 16384, 32767, 32768, *range(n - 40, n)]:
                a, b = max(0, row + ahead + 1 - size), min(n, row + ahead + 1)
                seen = count[b] - count[a]
                if seen < least:
                    want = [None] * 4
                else:
                    total = sums[b] - sums[a]
                    want = [min(v for v in ints[a:b] if v is not None), max(v for v in floats[a:b] if v is not None), total, total / seen]
                assert [got[k][row] for k in ("low", "high", "sum", "mean")] == want, (row, least, nulls)


def test_slices_of_short_texts():
    """Texts of up to 12 bytes lie in their views, and are cut there if all of their characters have one byte."""
    texts = ["abcdefghijklmnop"[:k] for k in range(17)] + ["é", "aé", "abcdefghijé", "éabcdefghijk", "日本語", "abc日本語def", None]
    frame = pl.from_arrow(pa.table({"s": texts}))
    for start in range(-18, 19):
        for length in [None, *range(0, 18)]:
            got = frame.select(z=pl.col("s").str.slice(start, length)).collect().to_dict()["z"]
            for text, cut in zip(texts, got):
                if text is None:
                    assert cut is None
                    continue
                # A slice from before the beginning loses the characters that aren't there.
                a = start if start >= 0 else len(text) + start
                b = len(text) if length is None else a + length
                assert cut == text[max(a, 0) : max(b, 0)], (text, start, length)
