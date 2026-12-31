"""`union_by_name`: files whose columns differ are one table, and `schema_diff` says how they differ.

Polars' `concat(how="diagonal_relaxed")` over frames in memory says what the values are, where no rule of types differs.
"""

import io
import itertools
import os
import random
import subprocess
import sys
from datetime import date, datetime

import numpy as np
import polars
import pyarrow as pa
import pyarrow.parquet as pq
import pytest

from compare import compare, normalise, to_table
from harness import import_platelet

pl = import_platelet()


def parquet(table, **options) -> bytes:
    out = io.BytesIO()
    pq.write_table(table if isinstance(table, pa.Table) else pa.table(table), out, **options)
    return out.getvalue()


def oracle(files):
    frames = [polars.read_parquet(io.BytesIO(f)) for f in files]
    return polars.concat(frames, how="diagonal_relaxed")


def want(frame) -> pa.Table:
    """Polars counts in UInt32."""
    return normalise(frame.with_columns(polars.col(polars.UInt32).cast(polars.Int64)).to_arrow())


def union(files, **options):
    return pl.scan_parquet(files, union_by_name=True, **options)


# --- Columns -----------------------------------------------------------------------------------------


def parts(n=40_000):
    """Files that lack the first, a middle or the last column, or have more, of every kind of type."""
    r = np.random.default_rng(3)

    def table(names, rows):
        made = {
            "i": pa.array(r.integers(-50, 50, rows), pa.int64(), mask=r.random(rows) < 0.1),
            "s": pa.array([f"a text that is long {v}" if v % 2 else str(v) for v in r.integers(0, 30, rows).tolist()], mask=r.random(rows) < 0.1),
            "x": pa.array(r.integers(-40, 40, rows) / 4),
            "b": pa.array(r.random(rows) < 0.5, mask=r.random(rows) < 0.1),
            "d": pa.array(r.integers(19000, 19040, rows), pa.int32()).cast(pa.date32()),
            "t": pa.array(r.integers(0, 10**15, rows), pa.int64()).cast(pa.timestamp("us")),
        }
        return pa.table({name: made[name] for name in names})

    return [
        parquet(table("i s x".split(), n), row_group_size=7_000),
        parquet(table("s x b".split(), n // 2), use_dictionary=False),
        parquet(table("i x".split(), 3)),
        parquet(table("t i s".split(), n), data_page_version="2.0", data_page_size=1000),
        parquet(table("d b x s i".split(), 1000)),
        parquet(table("s".split(), 0)),
        parquet(table("t d".split(), 20_000), use_dictionary=False, data_page_size=800),
    ]


QUERIES = {
    "all": lambda pl, f: f,
    "one": lambda pl, f: f.select("b"),
    "only a late one": lambda pl, f: f.select("t"),
    "len": lambda pl, f: f.select(pl.len()),
    "counts": lambda pl, f: f.select(pl.col("s").count(), pl.col("b").count(), pl.col("t").count()),
    "head": lambda pl, f: f.head(50_000),
    "slice": lambda pl, f: f.slice(59_990, 20),
    "tail": lambda pl, f: f.tail(1_500),
    "is null": lambda pl, f: f.filter(pl.col("s").is_null()),
    "is not null": lambda pl, f: f.filter(pl.col("b").is_not_null()).select("b", "i"),
    "nulls of a column": lambda pl, f: f.select(pl.col("d").is_null(), pl.col("t").is_null()),
    "integer": lambda pl, f: f.filter(pl.col("i") == 7),
    "integer range": lambda pl, f: f.filter(pl.col("i") > 3, pl.col("x") < 2.0).select("s", "i"),
    "not equal": lambda pl, f: f.filter(pl.col("i") != 7).select("i"),
    "boolean": lambda pl, f: f.filter(pl.col("b")),
    "date": lambda pl, f: f.filter(pl.col("d") > date(2022, 1, 20)).select("d", "i"),
    "time": lambda pl, f: f.filter(pl.col("t") < datetime(1980, 1, 1)),
    "text": lambda pl, f: f.filter(pl.col("s") == "a text that is long 7"),
    "texts": lambda pl, f: f.filter(pl.col("s").is_in(["4", "a text that is long 9", None])),
    "contains": lambda pl, f: f.filter(pl.col("s").str.contains("long 1")),
    "after": lambda pl, f: f.with_columns(y=pl.col("i") * 2 + 1, u=pl.col("s").str.to_uppercase()).filter(pl.col("y") > 5),
    "no row of most": lambda pl, f: f.filter(pl.col("t") >= datetime(1970, 1, 1), pl.col("i") >= -50).select("t", "i"),
    "groups": lambda pl, f: f.group_by("s").agg(pl.len(), pl.col("i").sum(), pl.col("x").max(), pl.col("d").min()),
    "groups of a lacking one": lambda pl, f: f.group_by("b", "d").agg(pl.len(), pl.col("i").sum()),
    "sorted": lambda pl, f: f.sort("d", "s", "i", "x", "b", "t", nulls_last=True).head(3_000),
    "joined": lambda pl, f: f.filter(pl.col("i") == 1).join(f.group_by("s").agg(n=pl.len()), on="s", how="left"),
    "over": lambda pl, f: f.select("d", "i", n=pl.len().over("d"), m=pl.col("i").sum().over("b")),
    "unique": lambda pl, f: f.select("b", "d").unique(),
}


@pytest.fixture(scope="module")
def mixed():
    files = parts()
    return files, oracle(files)


@pytest.mark.parametrize("name", QUERIES)
def test_columns_that_files_lack(mixed, name):
    files, whole = mixed
    query = QUERIES[name]
    if name == "unique":
        expected = whole.select("b", "d").unique(maintain_order=True)
    elif name == "groups":
        expected = query(polars, whole.lazy().with_columns(polars.col("i"))).collect()
        expected = whole.group_by("s", maintain_order=True).agg(polars.len(), polars.col("i").sum(), polars.col("x").max(), polars.col("d").min())
    elif name == "groups of a lacking one":
        expected = whole.group_by("b", "d", maintain_order=True).agg(polars.len(), polars.col("i").sum())
    elif name == "joined":
        counts = whole.group_by("s", maintain_order=True).agg(n=polars.len())
        expected = whole.filter(polars.col("i") == 1).join(counts, on="s", how="left", maintain_order="left")
    else:
        expected = query(polars, whole.lazy()).collect()
    compare(want(expected), to_table(query(pl, union(files))))


def test_the_order_of_columns_is_that_of_the_files(mixed):
    files, whole = mixed
    assert union(files).columns == whole.columns == ["i", "s", "x", "b", "t", "d"]
    assert union(files[::-1]).columns == ["t", "d", "s", "b", "x", "i"]
    assert dict(union(files[::-1]).schema) == dict(union(files).schema)


@pytest.mark.parametrize("lacks", ["a", "b", "c"])
def test_the_first_a_middle_and_the_last_column(lacks):
    full = {"a": [1, 2], "b": ["x", "y"], "c": [0.5, None]}
    files = [parquet(full), parquet({k: v for k, v in full.items() if k != lacks})]
    for order in (files, files[::-1]):
        compare(want(oracle(order)), to_table(union(order)))


def test_every_source(tmp_path):
    tables = [pa.table({"a": [1]}), pa.table({"b": ["x"]}), pa.table({"a": [2], "c": [True]})]
    paths = [tmp_path / f"{i}.parquet" for i in range(3)]
    for p, t in zip(paths, tables):
        pq.write_table(t, p)
    expected = want(polars.concat([polars.from_arrow(t) for t in tables], how="diagonal_relaxed"))
    held = [p.read_bytes() for p in paths]
    for source in (tmp_path, str(tmp_path / "*.parquet"), paths, held, [io.BytesIO(held[0]), paths[1], held[2]]):
        compare(expected, to_table(union(source)))
    compare(want(polars.read_parquet(paths[0])), to_table(union(paths[0])))
    compare(want(polars.read_parquet(paths[1])), to_table(union(held[1])))
    assert union(paths).explain().splitlines()[0].startswith("scan_parquet ") and "3 columns" in union(paths).explain()


# --- Types -------------------------------------------------------------------------------------------

NUMBERS = {
    "Int8": pa.int8(), "Int16": pa.int16(), "Int32": pa.int32(), "Int64": pa.int64(),
    "UInt8": pa.uint8(), "UInt16": pa.uint16(), "UInt32": pa.uint32(), "UInt64": pa.uint64(),
    "Float32": pa.float32(), "Float64": pa.float64(),
}


def held(names):
    """The type that holds numbers of all these, or None."""
    floats = [n for n in names if n[0] == "F"]
    signed = [int(n[3:]) for n in names if n[0] == "I"]
    unsigned = [int(n[4:]) for n in names if n[0] == "U"]
    if floats:
        return "Float64" if "Float64" in floats or max(signed + unsigned, default=0) > 16 else "Float32"
    if not unsigned:
        return f"Int{max(signed)}"
    if not signed:
        return f"UInt{max(unsigned)}"
    width = max(max(signed), 2 * max(unsigned))
    return f"Int{width}" if width <= 64 else None


def values(name):
    """The ends of the type, and some between."""
    ty = NUMBERS[name]
    if name[0] == "F":
        return [-1.5, 0.0, 2.25, 100.0, -0.0]
    bits = ty.bit_width
    low, high = (-(2 ** (bits - 1)), 2 ** (bits - 1) - 1) if name[0] == "I" else (0, 2**bits - 1)
    near = [2**53 + 1] if bits == 64 else []
    return [low, 0, high, 1, high - 1, *near]


def variants(name):
    """The same type as dictionary codes, as values at rest and with nulls, which reach the engine in different ways."""
    v, ty = values(name) * 4, NUMBERS[name]
    nulls = [None if i % 3 == 0 else x for i, x in enumerate(v)]
    return [
        (v, parquet({"n": pa.array(v, ty)})),
        (v, parquet({"n": pa.array(v, ty)}, use_dictionary=False)),
        (nulls, parquet({"n": pa.array(nulls, ty)})),
        (nulls, parquet({"n": pa.array(nulls, ty)}, use_dictionary=False)),
    ]


MADE = {name: variants(name) for name in NUMBERS}


def check_numbers(picks):
    names = [name for name, _ in picks]
    files = [MADE[name][k][1] for name, k in picks]
    ty = held(names)
    if ty is None:
        with pytest.raises(pl.ParseError, match="no type holds both"):
            union(files)
        return
    frame = union(files)
    assert str(frame.schema["n"]) == ty, names
    every = [v for name, k in picks for v in MADE[name][k][0]]
    expected = [None if v is None else float(v) if ty[0] == "F" else v for v in every]
    assert repr(frame.to_dict()["n"]) == repr(expected), picks


@pytest.mark.parametrize("one, two", list(itertools.combinations_with_replacement(NUMBERS, 2)))
def test_every_pair_of_numbers(one, two):
    for a, b in itertools.product(range(4), repeat=2):
        check_numbers([(one, a), (two, b)])
        check_numbers([(two, b), (one, a)])


def test_every_order_of_three_types_is_the_same():
    for three in itertools.combinations(NUMBERS, 3):
        for order in itertools.permutations(three):
            check_numbers([(name, 0) for name in order])


@pytest.mark.parametrize("types", [("Int64", "Float64"), ("Int8", "UInt8"), ("UInt32", "Int64"), ("UInt64", "Float32"), ("Int32", "Float32"), ("Float32", "Float64")])
def test_widened_numbers_work_like_others(types):
    r = np.random.default_rng(5)

    def table(name, rows):
        low = 0 if name[0] == "U" else -20
        v = pa.array(r.integers(low, 20, rows), pa.int64(), mask=r.random(rows) < 0.05).cast(NUMBERS[name])
        return pa.table({"k": pa.array(r.integers(0, 5, rows)), "n": v})

    files = [parquet(table(types[0], 30_000), row_group_size=9_000), parquet(table(types[1], 30_000).select(["n", "k"]), use_dictionary=False, data_page_size=700),
             parquet(table(types[0], 5_000).select(["n"])), parquet(table(types[1], 5_000), data_page_version="2.0")]
    whole = oracle(files).with_columns(n=polars.col("n").cast(getattr(polars, held(types))))
    for query in (
        lambda pl, f: f,
        lambda pl, f: f.filter(pl.col("n") == 3),
        lambda pl, f: f.filter(pl.col("n") > 10, pl.col("k") == 2),
        lambda pl, f: f.filter(pl.col("n").is_in([1.0, 5.0] if held(types)[0] == "F" else [1, 5])),
        lambda pl, f: f.filter(pl.col("n").is_not_null()).select("k"),
        lambda pl, f: f.select(a=pl.col("n") + 1, b=pl.col("n") * pl.col("k"), c=pl.col("n").abs()),
        lambda pl, f: f.select(pl.col("n").sum(), top=pl.col("n").max(), least=pl.col("n").min(), many=pl.col("n").count()),
        lambda pl, f: f.sort("n", "k", nulls_last=True),
        lambda pl, f: f.head(100).join(f.select("n").unique(), on="n", how="semi"),
    ):
        compare(want(query(polars, whole.lazy()).collect()), to_table(query(pl, union(files))))
    got = union(files).group_by("n").agg(pl.len()).sort("n")
    compare(want(whole.group_by("n").agg(polars.len()).sort("n")), to_table(got))


@pytest.mark.parametrize("dictionary", [True, False])
def test_an_integer_that_a_float_cannot_hold_is_compared_as_a_float(dictionary):
    """2**53 + 1 rounds to 2**53, which the statistics of the file, being integers, would rule out."""
    big = 2**53
    files = [parquet({"n": pa.array([big + 1] * 100, pa.int64())}, use_dictionary=dictionary), parquet({"n": pa.array([float(big), 1.0])}),
             parquet({"n": pa.array([big - 1, big + 3] * 50, pa.int64())}, use_dictionary=dictionary), parquet({"m": [1]})]
    whole = oracle(files)
    for condition in (lambda c: c == float(big), lambda c: c <= float(big), lambda c: c >= float(big + 4), lambda c: c < float(big), lambda c: c > float(big)):
        compare(want(whole.filter(condition(polars.col("n")))), to_table(union(files).filter(condition(pl.col("n")))))


def test_statistics_of_a_narrow_column_in_a_wide_one():
    """A Float32 file has statistics in Float32, which a Float64 column is compared with exactly."""
    files = [parquet({"x": pa.array([0.1, 0.2], pa.float32())}), parquet({"x": [0.1, 7.0]}), parquet({"x": pa.array([3, -3], pa.int16())})]
    whole = oracle(files)
    near = float(np.float32(0.1))
    for v in (0.1, near, 0.2, 3.0, -3.0, 7.0):
        for condition in (lambda c: c == v, lambda c: c < v, lambda c: c > v, lambda c: c <= v, lambda c: c >= v):
            compare(want(whole.filter(condition(polars.col("x")))), to_table(union(files).filter(condition(pl.col("x")))))


# --- Dictionaries ------------------------------------------------------------------------------------


def shifted():
    """Each pair of files has a column of a few texts at another place among the columns that are read, after a column without a dictionary:
    so a count of dictionaries that goes by place gives two of them the same number, and what was found in one would be taken for the other.
    Codes are equal, and entries differ."""
    def texts(words, rows=3000):
        return pa.array([words[i % len(words)] for i in range(rows)])

    plain = lambda rows=3000: pa.array(range(rows), pa.int64())
    one = lambda t: parquet(t, use_dictionary=["u", "v"])
    return [
        one({"k": plain(), "u": texts(["apple", "pear", "plum"]), "v": pa.array([1, 2, 3] * 1000, pa.int32())}),
        one({"u": texts(["pear", "apple", "fig"]), "v": pa.array([7, 8, 9] * 1000, pa.int32())}),
        one({"k": plain(), "u": texts(["fig", "plum", "apple"]), "v": pa.array([4, 5, 6] * 1000, pa.int32())}),
        one({"u": texts(["plum", "fig", "pear"]), "v": pa.array([2, 9, 4] * 1000, pa.int32())}),
        one({"v": pa.array([0.5, 1.5] * 1500)}),
        one({"k": plain(10), "u": texts(["apple"], 10)}),
    ]


DICTIONARY_QUERIES = """
    f.filter(pl.col("u") == "apple")
    f.filter(pl.col("u") != "pear")
    f.filter(pl.col("u") > "fig").select("u")
    f.filter(pl.col("u").is_in(["apple", "fig"])).select("u")
    f.filter(pl.col("u").str.contains("p[el]")).select("u")
    f.filter(pl.col("u").str.starts_with("p")).select("u", "v")
    f.filter(pl.col("u").str.to_uppercase() == "FIG")
    f.filter(pl.col("v") == 2.0)
    f.filter(pl.col("v") > 4.0).select("v")
    f.filter(pl.col("v").is_in([1.0, 9.0])).select("v")
    f.filter((pl.col("v") * 2.0) > 9.0).select("v")
    f.filter(pl.col("u") == "apple", pl.col("k") > 5).select("k")
    f.select("v")
    f.select("u", "v")
    f.group_by("u").agg(pl.len(), pl.col("v").sum()).sort("u", nulls_last=True)
    f.group_by("v").agg(pl.len()).sort("v", nulls_last=True)
"""


def dictionary_answers(folder):
    """What each query gives, for a process that has one thread, so that it reads all files with the same buffers."""
    files = [f"{folder}/{i}.parquet" for i in range(len(shifted()))]
    out = []
    for line in DICTIONARY_QUERIES.split("\n"):
        if line.strip():
            out.append(eval(line.strip(), {"pl": pl, "f": union(files)}).to_dict())
    return out


def test_dictionaries_of_files_that_lack_columns(tmp_path):
    files = shifted()
    for i, data in enumerate(files):
        (tmp_path / f"{i}.parquet").write_bytes(data)
    whole = oracle(files)
    queries = [line.strip() for line in DICTIONARY_QUERIES.split("\n") if line.strip()]
    expected = [eval(q, {"pl": polars, "f": whole}).to_dict(as_series=False) for q in queries]
    code = "import sys; sys.path.insert(0, sys.argv[1]); import test_union; print(repr(test_union.dictionary_answers(sys.argv[2])))"
    for threads in ("1", "3"):
        run = subprocess.run([sys.executable, "-c", code, os.path.dirname(__file__), str(tmp_path)], capture_output=True, text=True, env={**os.environ, "BLOOD_THREADS": threads})
        assert run.returncode == 0, run.stderr
        for query, got, right in zip(queries, eval(run.stdout), expected, strict=True):
            assert got == right, query


# --- Null and other types ----------------------------------------------------------------------------


def test_a_column_of_nothing_but_none_takes_no_part_in_the_type():
    files = [parquet({"a": pa.nulls(3), "b": pa.nulls(3), "c": [1, 2, 3]}), parquet({"a": ["x"], "c": [4]}), parquet({"a": pa.nulls(2), "c": [5, 6]})]
    for order in itertools.permutations(files):
        f = union(list(order))
        assert f.schema["a"] == pl.String
        compare(want(oracle(list(order)).select("a", "c")), to_table(f.select("a", "c")))
        assert sorted(f.select("a").to_dict()["a"], key=str) == [None] * 5 + ["x"]
        # A column that every file has as Null stays one, which nobody can read.
        with pytest.raises(pl.UnsupportedError, match="Null"):
            f.select("b").collect()


def test_types_that_platelet_cannot_read():
    decimal = pa.array([None, None], pa.decimal128(5, 2))
    listed = pa.array([[1], [2]])
    files = [parquet({"d": decimal, "a": [1, 2]}), parquet({"d": listed, "a": [3, 4]}), parquet({"a": [5]})]
    f = union(files)
    assert f.select("a").to_dict() == {"a": [1, 2, 3, 4, 5]}
    with pytest.raises(pl.UnsupportedError):
        f.select("d").collect()
    for other in (parquet({"d": [1.5]}), parquet({"d": ["1.5"]})):
        with pytest.raises(pl.ParseError, match='column "d" is (Float64|String)'):
            union([files[0], other])


@pytest.mark.parametrize("one, two", [
    (pa.array([1]), pa.array(["1"])),
    (pa.array([date(2024, 1, 1)]), pa.array([datetime(2024, 1, 1)])),
    (pa.array([datetime(2024, 1, 1)]), pa.array([datetime(2024, 1, 1)], pa.timestamp("us", "UTC"))),
    (pa.array([datetime(2024, 1, 1)], pa.timestamp("us", "Europe/Paris")), pa.array([datetime(2024, 1, 1)], pa.timestamp("us", "UTC"))),
    (pa.array([1], pa.uint64()), pa.array([1], pa.int8())),
    (pa.array([None], pa.decimal128(5, 2)), pa.array([1.0])),
    (pa.array([True]), pa.array([1])),
])
def test_types_that_nothing_holds(one, two):
    files = [parquet({"zip": one}), parquet({"zip": two})]
    for order in (files, files[::-1]):
        with pytest.raises(pl.ParseError) as error:
            union(order)
        first, second = str(error.value).split("\n")
        assert first.startswith('column "zip" is ') and " in file 2 (in memory) and " in first and first.endswith(" in file 1 (in memory)")
        assert second == "  no type holds both; pl.schema_diff(..) lists what differs between the files"
    diff = pl.schema_diff(files, format="parquet").to_dict()
    assert diff["column"] == ["zip", "zip"] and diff["union_type"] == [None, None]


def test_the_text_of_a_conflict(tmp_path):
    for name, table in (("a", {"zip": [1], "n": [1]}), ("b", {"zip": ["1"], "n": [1]}), ("c", {"n": ["x"], "zip": [2]})):
        pq.write_table(pa.table(table), tmp_path / f"{name}.parquet")
    with pytest.raises(pl.ParseError) as error:
        union(tmp_path)
    a, b, c = (tmp_path / f"{n}.parquet" for n in "abc")
    assert str(error.value) == (f'column "zip" is String in {b} and Int64 in {a}\ncolumn "n" is String in {c} and Int64 in {a}\n'
                                "  no type holds both; pl.schema_diff(..) lists what differs between the files")


def test_only_five_conflicts_are_named():
    files = [parquet({f"c{i}": [1] for i in range(8)}), parquet({f"c{i}": ["x"] for i in range(8)})]
    with pytest.raises(pl.ParseError) as error:
        union(files)
    lines = str(error.value).split("\n")
    assert [line.split()[1] for line in lines[:5]] == [f'"c{i}"' for i in range(5)] and lines[5] == "and 3 more columns" and len(lines) == 7


def test_a_column_twice_in_one_file():
    twice = parquet(pa.Table.from_arrays([pa.array([1]), pa.array([2])], names=["a", "a"]))
    with pytest.raises(pl.DuplicateColumnError, match="file 2"):
        union([parquet({"b": [1]}), twice])
    with pytest.raises(pl.DuplicateColumnError):
        pl.schema_diff([parquet({"b": [1]}), twice], format="parquet")


def test_without_union_files_need_the_same_columns():
    files = [parquet({"a": [1]}), parquet({"a": [1], "b": [2]})]
    for read in (lambda: pl.scan_parquet(files), lambda: pl.scan_parquet(files, union_by_name=False)):
        with pytest.raises(pl.ParseError) as error:
            read()
        assert str(error.value).split("\n")[1:] == ["  files that are read together need the same columns",
                                                     "  union_by_name=True fills what a file lacks with nulls, and pl.schema_diff(..) lists what differs"]
    with pytest.raises(pl.ParseError, match="is String in .* and Int64"):
        pl.scan_parquet([files[0], parquet({"a": ["x"]})])
    for bad in ("yes", 1, None):
        with pytest.raises(TypeError):
            pl.scan_parquet(files, union_by_name=bad)


# --- Many files, pages and threads -------------------------------------------------------------------


def test_many_files_and_few_descriptors(tmp_path):
    r = random.Random(1)
    for i in range(300):
        columns = {"a": [i * 3, i * 3 + 1, i * 3 + 2], "s": [str(i)] * 3, "x": pa.array([i] * 3, r.choice([pa.int16(), pa.float64()])), f"e{i % 7}": [True] * 3}
        for name in r.sample(["a", "s", "x"], r.randrange(2)):
            del columns[name]
        pq.write_table(pa.table(columns), tmp_path / f"{i:03}.parquet")
    paths = sorted(tmp_path.glob("*.parquet"))
    whole = polars.concat([polars.read_parquet(p) for p in paths], how="diagonal_relaxed")
    for name in ("all", "filtered"):
        query = (lambda pl, f: f) if name == "all" else (lambda pl, f: f.filter(pl.col("s") == "150").select("a", "x", "e3"))
        compare(want(query(polars, whole)), to_table(query(pl, union(paths))))
    code = """
import os, sys
sys.path.insert(0, sys.argv[1])
from harness import import_platelet
pl = import_platelet()
def limit():  # Windows has no limit on open files to set, and no folder that lists them
    if sys.platform != "win32":
        import resource
        resource.setrlimit(resource.RLIMIT_NOFILE, (100, 100))
def descriptors():
    return 0 if sys.platform == "win32" else len(os.listdir("/dev/fd"))
limit()
f = pl.scan_parquet(sys.argv[2] + "/*.parquet", union_by_name=True)
before = descriptors()
for _ in range(2):
    assert f.select(pl.len(), pl.col("a").count()).rows() == [(900, int(sys.argv[3]))]
    assert f.filter(pl.col("e3")).height == 129
assert descriptors() == before
"""
    run = subprocess.run([sys.executable, "-c", code, os.path.dirname(__file__), str(tmp_path), str(whole["a"].count())], capture_output=True, text=True)
    assert run.returncode == 0, run.stderr


def test_the_same_for_any_number_of_threads(tmp_path):
    (tmp_path / "files").mkdir()
    for i, data in enumerate(parts(150_000)):
        (tmp_path / "files" / f"{i}.parquet").write_bytes(data)
    code = """
import sys
sys.path.insert(0, sys.argv[1])
from harness import import_platelet
pl = import_platelet()
from test_union import QUERIES
for query in QUERIES.values():
    query(pl, pl.scan_parquet(sys.argv[2], union_by_name=True)).write_csv(sys.argv[3])
    with open(sys.argv[3], "rb") as f:
        sys.stdout.buffer.write(f.read())
"""
    runs = [subprocess.run([sys.executable, "-c", code, os.path.dirname(__file__), str(tmp_path / "files"), str(tmp_path / f"out{n}")], capture_output=True,
                           env={**os.environ, "BLOOD_THREADS": n}) for n in ("1", "3")]
    assert all(r.returncode == 0 for r in runs), runs[0].stderr
    assert len(runs[0].stdout) > 1_000_000 and runs[0].stdout == runs[1].stdout


# --- Folders -----------------------------------------------------------------------------------------


def folders(tmp_path):
    sales = tmp_path / "sales"
    for year, table in (("2024", {"x": pa.array([1, 2], pa.int8()), "s": ["a", "b"]}), ("2025", {"s": ["c", "d"], "y": [1.5, None]}),
                        ("2026", {"x": [30, 40], "year": [1, 2]})):
        (sales / f"year={year}").mkdir(parents=True)
        pq.write_table(pa.table(table), sales / f"year={year}" / "part.parquet")
    return sales


def test_folders_and_union(tmp_path):
    sales = folders(tmp_path)
    f = union(sales)
    assert f.schema == {"x": pl.Int64, "s": pl.String, "y": pl.Float64, "year": pl.Int64}
    assert f.to_dict() == {"x": [1, 2, None, None, 30, 40], "s": ["a", "b", "c", "d", None, None], "y": [None, None, 1.5, None, None, None],
                           "year": [2024, 2024, 2025, 2025, 2026, 2026]}
    assert f.filter(pl.col("x") == 40).to_dict() == {"x": [40], "s": [None], "y": [None], "year": [2026]}
    assert f.filter(pl.col("y").is_not_null(), pl.col("year") == 2025).to_dict()["s"] == ["c"]
    assert f.select("year", "y").filter(pl.col("year") != 2025).to_dict() == {"year": [2024, 2024, 2026, 2026], "y": [None] * 4}
    one = f.filter(pl.col("year") == 2024)
    assert one.to_dict() == {"x": [1, 2], "s": ["a", "b"], "y": [None, None], "year": [2024, 2024]}
    assert "1 of 3 files" in one.explain() and f.filter(pl.col("year") == 1).height == 0


def test_files_may_disagree_about_a_column_that_folders_tell(tmp_path):
    for year, table in ((2024, {"x": [1], "year": ["old"]}), (2025, {"x": [2], "year": [2.5]}), (2026, {"y": [3], "year": [True]})):
        (tmp_path / f"year={year}").mkdir()
        pq.write_table(pa.table(table), tmp_path / f"year={year}" / "a.parquet")
    f = union(tmp_path, hive_schema={"year": pl.Int32})
    assert f.to_dict() == {"x": [1, 2, None], "year": [2024, 2025, 2026], "y": [None, None, 3]}
    # Without `hive_schema`, the first file gives the type, as it does without a union.
    assert union(tmp_path).schema["year"] == pl.String
    with pytest.raises(pl.ParseError, match='column "year"'):
        union(tmp_path, hive_partitioning=False)


def test_files_that_a_filter_on_folders_leaves_are_not_opened(tmp_path):
    sales = folders(tmp_path)
    f = union(sales)
    (sales / "year=2025" / "part.parquet").write_bytes(b"not a file")
    assert f.filter(pl.col("year") != 2025).to_dict()["x"] == [1, 2, 30, 40]
    with pytest.raises(pl.ParseError):
        f.collect()


@pytest.mark.parametrize("changed, fits", [
    ({"x": [5]}, True),                                       # fewer columns: the others are null
    ({"x": pa.array([5], pa.int32())}, True),                 # a narrower type
    ({"x": pa.nulls(1)}, True),
    ({"x": pa.array([5], pa.uint32()), "y": [1]}, True),
    ({"x": [5], "new": [1]}, False),
    ({"x": ["5"]}, False),
    ({"x": [5.0]}, False),
    ({"x": pa.array([5], pa.uint64())}, False),
])
def test_a_file_that_changed_after_the_scan(tmp_path, changed, fits):
    sales = folders(tmp_path)
    f = union(sales).filter(pl.col("year") == 2025)
    pq.write_table(pa.table(changed), sales / "year=2025" / "part.parquet")
    if fits:
        assert f.to_dict()["x"] == [None if pa.array(changed["x"]).type == pa.null() else 5]
    else:
        with pytest.raises(pl.ParseError, match="changed after"):
            f.collect()


def test_a_changed_file_without_folders(tmp_path):
    for i, table in enumerate(({"a": [1]}, {"b": [2]})):
        pq.write_table(pa.table(table), tmp_path / f"{i}.parquet")
    f = union(tmp_path)
    pq.write_table(pa.table({"c": [2]}), tmp_path / "1.parquet")
    with pytest.raises(pl.ParseError, match="changed after"):
        f.collect()


# --- CSV ---------------------------------------------------------------------------------------------

CSVS = [b"a,b\n1,x\n2,y\n", b"c,a\n,1.5\n,3\n", b"b,d\n", b"d,b,a\ntrue,z,\n"]


def test_csv(tmp_path):
    f = pl.scan_csv(CSVS, union_by_name=True)
    assert f.schema == {"a": pl.Float64, "b": pl.String, "c": pl.String, "d": pl.Boolean}
    assert f.to_dict() == {"a": [1.0, 2.0, 1.5, 3.0, None], "b": ["x", "y", None, None, "z"], "c": [None] * 5, "d": [None, None, None, None, True]}
    assert f.filter(pl.col("a") > 1.0).select("b").to_dict() == {"b": ["y", None, None]}
    assert f.filter(pl.col("d").is_null()).height == 4 and f.select("c").height == 5 and f.select(pl.len()).item() == 5
    assert f.group_by("b").agg(pl.col("a").sum()).sort("b").to_dict() == {"b": [None, "x", "y", "z"], "a": [4.5, 1.0, 2.0, 0.0]}
    for i, data in enumerate(CSVS):
        (tmp_path / f"{i}.csv").write_bytes(data)
    compare(to_table(f), to_table(pl.scan_csv(tmp_path / "*.csv", union_by_name=True)))
    assert f.filter(pl.col("a") == 3.0).to_dict()["a"] == [3.0]


def test_csv_without_a_header_goes_by_place():
    f = pl.scan_csv([b"1,x\n", b"2\n3\n", b"4,y,5\n"], has_header=False, union_by_name=True)
    assert f.to_dict() == {"column_0": [1, 2, 3, 4], "column_1": ["x", None, None, "y"], "column_2": [None, None, None, 5]}


def test_csv_types_of_a_later_file():
    given = pl.scan_csv(CSVS, union_by_name=True, schema_overrides={"d": pl.String, "c": pl.Int32})
    assert given.schema["d"] == pl.String and given.schema["c"] == pl.Int32 and given.to_dict()["d"][-1] == "true"
    with pytest.raises(pl.ColumnNotFoundError, match="columns: a, b, c, d"):
        pl.scan_csv(CSVS, union_by_name=True, schema_overrides={"e": pl.String})


def test_csv_that_is_empty():
    with pytest.raises(pl.ParseError, match="file 2 .* is empty"):
        pl.scan_csv([b"a\n1\n", b""], union_by_name=True)


def test_csv_strict_hint():
    with pytest.raises(pl.ParseError, match="union_by_name=True fills"):
        pl.scan_csv([b"a\n1\n", b"b\n1\n"])
    with pytest.raises(pl.ParseError, match="union_by_name=True fills"):
        pl.scan_csv([b"a\n1\n", b"a,b\n1,2\n"], union_by_name=False)


def test_csv_large_files_that_lack_columns(tmp_path):
    n = 400_000
    (tmp_path / "a.csv").write_text("k,v\n" + "".join(f"{i},{i % 7}\n" for i in range(n)))
    (tmp_path / "b.csv").write_text("v,w\n" + "".join(f"{i % 5},t{i % 3}\n" for i in range(n)))
    f = pl.scan_csv(tmp_path / "*.csv", union_by_name=True)
    whole = polars.concat([polars.read_csv(tmp_path / "a.csv"), polars.read_csv(tmp_path / "b.csv")], how="diagonal_relaxed")
    for query in (lambda pl, f: f.filter(pl.col("v") == 3), lambda pl, f: f.filter(pl.col("w") == "t1").select("v", "k"), lambda pl, f: f.sort("v", "k", "w").tail(5)):
        compare(want(query(polars, whole)), to_table(query(pl, f)))


def test_contracts_on_csv_that_lack_columns(tmp_path):
    (tmp_path / "a.csv").write_text("id,price\n1,2.5\n2,N/A\n")
    (tmp_path / "b.csv").write_text("id,note\nx,hello\n4,\n")
    contract = pl.Contract({"id": pl.Int64, "price": pl.Float64, "note": pl.String.nullable()})
    f = pl.scan_csv(tmp_path / "*.csv", union_by_name=True)
    checked = f.check(contract).to_dict()
    assert checked["_errors"] == [None, "price must be Float64", "id must be Int64; price must not be null", "price must not be null"]
    split = f.split(contract)
    assert split.good.to_dict() == {"id": [1], "price": [2.5], "note": [None]}
    assert split.rejected.to_dict()["id"] == ["2", "x", "4"] and split.rejected.to_dict()["price"] == ["N/A", None, None]
    assert split.counts["errors"] == {"id must be Int64": 1, "price must be Float64": 1, "id must not be null": 0, "price must not be null": 2}
    (tmp_path / "out").mkdir()
    split = f.split(contract, good=tmp_path / "out" / "good.csv", rejected=tmp_path / "out" / "bad.csv")
    assert split.good.to_dict() == {"id": [1], "price": [2.5], "note": [None]} and split.rejected.height == 3
    # A declared column that only a later file has, and that a type of its own judges.
    assert pl.scan_csv(tmp_path / "*.csv", union_by_name=True).split(pl.Contract({"note": pl.Int64.nullable()})).counts["rejected"] == 1
    with pytest.raises(pl.ParseError, match="same columns"):
        pl.scan_csv(tmp_path / "*.csv")


# --- schema_diff -------------------------------------------------------------------------------------


def test_schema_diff(tmp_path):
    for name, table in (("a", {"id": [1], "v": pa.array([1], pa.int8()), "s": ["x"]}), ("b", {"v": [1.5], "id": [1], "n": pa.nulls(1)}),
                        ("c", {"id": [1], "v": pa.array([1], pa.int8()), "s": ["y"]})):
        pq.write_table(pa.table(table), tmp_path / f"{name}.parquet")
    a, b, c = (str(tmp_path / f"{n}.parquet") for n in "abc")
    got = pl.schema_diff(tmp_path)
    assert got.schema == {"column": pl.String, "type": pl.String, "union_type": pl.String, "count": pl.Int64, "files": pl.String}
    assert got.rows() == [
        ("v", "Int8", "Float64", 2, f"{a}, {c}"), ("v", "Float64", "Float64", 1, b),
        ("s", "String", "String", 2, f"{a}, {c}"), ("s", None, "String", 1, b),
        ("n", None, "Null", 2, f"{a}, {c}"), ("n", "Null", "Null", 1, b),
    ]
    for source in (str(tmp_path / "*.parquet"), str(tmp_path / "*"), [a, b, c]):
        assert pl.schema_diff(source).rows() == got.rows()
    held = [open(p, "rb").read() for p in (a, b, c)]
    assert pl.schema_diff(held, format="parquet").to_dict()["files"][1] == "file 2 (in memory)"


def test_schema_diff_without_a_difference():
    files = [parquet({"a": [1], "b": ["x"]}), parquet({"b": ["y"], "a": [2]})]
    for source in (files, files[0]):
        got = pl.schema_diff(source, format="parquet")
        assert got.height == 0 and got.columns == ["column", "type", "union_type", "count", "files"]


def test_schema_diff_of_csv(tmp_path):
    (tmp_path / "a.csv").write_text("x;y\n1;\n2;\n")
    (tmp_path / "b.csv").write_text("x;y\n1.5;t\n")
    (tmp_path / "c.tsv").write_text("x;y\nN;t\n")
    a, b, c = (str(tmp_path / n) for n in ("a.csv", "b.csv", "c.tsv"))
    got = pl.schema_diff(tmp_path / "*.csv", separator=";").rows()
    assert got == [("x", "Int64", "Float64", 1, a), ("x", "Float64", "Float64", 1, b), ("y", "Null", "String", 1, a), ("y", "String", "String", 1, b)]
    nulls = pl.schema_diff([a, b, c], format="csv", separator=";", null_values="N", schema_overrides={"y": pl.String}).rows()
    assert nulls == [("x", "Int64", "Float64", 1, a), ("x", "Float64", "Float64", 1, b), ("x", "Null", "Float64", 1, c)]
    assert pl.schema_diff(a, separator=";").height == 0
    assert pl.schema_diff([b"1\n", b"1,2\n"], format="csv", has_header=False).to_dict()["column"] == ["column_1", "column_1"]
    with pytest.raises(pl.ColumnNotFoundError):
        pl.schema_diff(a, separator=";", schema_overrides={"z": pl.String})


def test_schema_diff_refuses(tmp_path):
    (tmp_path / "a.csv").write_text("a\n1\n")
    (tmp_path / "a.txt").write_text("a\n1\n")
    pq.write_table(pa.table({"a": [1]}), tmp_path / "a.parquet")
    for source in (b"a\n1\n", io.BytesIO(b"a\n1\n"), tmp_path / "a.txt", [tmp_path / "a.csv", b"a\n1\n"]):
        with pytest.raises(ValueError, match="pass format="):
            pl.schema_diff(source)
    for source in ([tmp_path / "a.csv", tmp_path / "a.parquet"], str(tmp_path / "a.[cp]*")):
        with pytest.raises(ValueError, match="one format"):
            pl.schema_diff(source)
    with pytest.raises(ValueError, match="format must be"):
        pl.schema_diff(tmp_path / "a.csv", format="orc")
    with pytest.raises(TypeError, match="'separator'"):
        pl.schema_diff(tmp_path / "a.parquet", separator=",")
    with pytest.raises(TypeError, match="'sep'"):
        pl.schema_diff(tmp_path / "a.csv", sep=",")
    with pytest.raises(ValueError, match="separator"):
        pl.schema_diff(tmp_path / "a.csv", separator="ab")
    with pytest.raises(ValueError, match="empty list"):
        pl.schema_diff([])
    with pytest.raises(FileNotFoundError):
        pl.schema_diff(tmp_path / "gone.parquet")


def test_schema_diff_names_every_conflict():
    files = [parquet({f"c{i}": [1] for i in range(8)}), parquet({f"c{i}": ["x"] for i in range(8)})]
    got = pl.schema_diff(files, format="parquet").to_dict()
    assert got["column"] == [f"c{i}" for i in range(8) for _ in range(2)] and set(got["union_type"]) == {None}


def test_schema_diff_of_types_that_platelet_cannot_read():
    files = [parquet({"d": pa.array([None], pa.decimal128(5, 2))}), parquet({"d": pa.array([[1]])})]
    got = pl.schema_diff(files, format="parquet").to_dict()
    assert len(set(got["type"])) == 2 and set(got["union_type"]) == {got["type"][0]}
