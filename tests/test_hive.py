"""Folders such as `year=2026/month=1`: which files a query opens, what `explain` says of it, and random layouts and filters against Polars.

The cases in cases_hive.py say what comes out.
"""

import datetime
import io
import os
import random
import re
import subprocess
import sys
from contextlib import contextmanager

import numpy as np
import polars
import pyarrow as pa
import pyarrow.parquet as pq
import pytest

from cases_hive import NULL, tree
from compare import compare, to_table
from harness import import_platelet

pl = import_platelet()
YEAR, MONTH, X = pl.col("year"), pl.col("month"), pl.col("x")


@pytest.fixture
def sales(tmp_path):
    """12 files of 3 rows: x is year * 100 + month, three times."""
    for year in (2024, 2025, 2026):
        for month in ("01", "02", "03", "12"):
            folder = tmp_path / "sales" / f"year={year}" / f"month={month}"
            folder.mkdir(parents=True)
            polars.DataFrame({"x": [year * 100 + int(month)] * 3, "s": ["a", "b", None]}).write_parquet(folder / "part.parquet")
    return tmp_path / "sales"


def block(folder, but=()):
    """Makes a pipe of each file whose path has none of `but`. Whoever opens one waits forever, so a query that ends has opened none of them.
    Windows has no such pipe: there the file is emptied, so that a query that reads one fails."""
    for path in folder.rglob("*.parquet"):
        if not any(b in path.as_posix() for b in but):
            path.unlink()
            if sys.platform == "win32":
                path.write_bytes(b"")
            else:
                os.mkfifo(path)


def hollow(folder, but=()):
    """Overwrites all but the footer of each file whose path has none of `but`. A query that gives the right result has read no data there."""
    for path in folder.rglob("*.parquet"):
        if path.is_file() and not any(b in path.as_posix() for b in but):
            data = path.read_bytes()
            footer = int.from_bytes(data[-8:-4], "little") + 8
            path.write_bytes(b"\xff" * (len(data) - footer) + data[-footer:])


def files(q, analyze=True):
    """How many files `explain` says are read, of how many."""
    return [(int(a), int(b)) for a, b in re.findall(r", (\d+) of (\d+) files", q.explain(analyze=analyze))]


# --- What is opened ------------------------------------------------------------------------------


def test_a_scan_opens_only_the_first_file(sales):
    block(sales, ["year=2024/month=01"])
    f = pl.scan_parquet(sales)
    assert f.schema == {"x": pl.Int64, "s": pl.String, "year": pl.Int64, "month": pl.Int64}
    block(sales)
    assert "12 of 12 files" in repr(f) and files(f.filter(YEAR > 2025), analyze=False) == [(4, 12)]


DATES = {"year": [2024, 2025, 2026], "leap": [True, False, False]}
OPENED = {  # what must be opened, and the sum of x there
    "a filter": (lambda f: f.filter(YEAR == 2025), ["year=2025"]),
    "two filters": (lambda f: f.filter(YEAR == 2025).filter(MONTH == 3), ["year=2025/month=03"]),
    "a filter on both kinds": (lambda f: f.filter(YEAR == 2025, X > 0), ["year=2025"]),
    "one condition on both kinds": (lambda f: f.filter(((YEAR == 2025) & (X > 0)) | ((YEAR == 2026) & (MONTH == 12) & (X > 1))), ["year=2025", "year=2026/month=12"]),
    "a list": (lambda f: f.filter(MONTH.is_in([1, 12]), YEAR != 2025), ["2024/month=01", "2024/month=12", "2026/month=01", "2026/month=12"]),
    "something computed": (lambda f: f.with_columns(at=YEAR * 100 + MONTH).filter(pl.col("at") >= 202603), ["year=2026/month=03", "year=2026/month=12"]),
    "another name": (lambda f: f.rename({"year": "y"}).filter(pl.col("y") == 2026), ["year=2026"]),
    "a filter after groups": (lambda f: f.group_by("year").agg(X.sum()).filter(YEAR == 2024), ["year=2024"]),
    "nothing": (lambda f: f.filter(YEAR == 1999), []),
}


@pytest.mark.parametrize("name", OPENED)
def test_only_files_that_may_have_rows_are_opened(sales, name):
    query, opened = OPENED[name]
    q = query(pl.scan_parquet(sales))
    left = [p for p in sales.rglob("*.parquet") if any(o in p.as_posix() for o in opened)]
    block(sales, opened or ["none"])
    if not opened:
        block(sales)
    assert q.select(X.sum()).item() == sum(polars.read_parquet(p, hive_partitioning=False)["x"].sum() for p in left)
    assert files(q) == [(len(left), 12)]


JOINED = {
    "a semi join": (lambda f: f.join(pl.DataFrame({"year": [2026]}), on="year", how="semi"), ["year=2026"]),
    "an anti join": (lambda f: f.join(pl.DataFrame({"year": [2026, 2024]}), on="year", how="anti"), ["year=2025"]),
    "a join with filtered rows": (lambda f: f.join(pl.DataFrame(DATES).filter(pl.col("leap")), on="year"), ["year=2024"]),
    "filtered rows joined with it": (lambda f: pl.DataFrame(DATES).filter(pl.col("leap")).join(f, on="year"), ["year=2024"]),
}


@pytest.mark.parametrize("name", JOINED)
def test_a_join_reads_no_data_of_files_without_its_keys(sales, name):
    """It may look at a few footers, to see which side is smaller."""
    query, read = JOINED[name]
    f = pl.scan_parquet(sales)
    want = query(f).select(X.sum()).item()
    hollow(sales, read)
    assert query(f).select(X.sum()).item() == want and files(query(f)) == [(4, 12)]
    # Those that a filter leaves out aren't looked at, whatever comes after it.
    block(sales, ["month=02"])
    hollow(sales, [r + "/month=02" for r in read] or ["none"])
    assert query(f.filter(MONTH == 2)).height == 3


def test_plain_explain_counts_what_filters_leave(sales):
    f = pl.scan_parquet(sales)
    block(sales)
    assert files(f, False) == files(f.filter(X > 1), False) == [(12, 12)]
    assert files(f.filter(YEAR == 2025, X > 1).select("x"), False) == [(4, 12)]
    assert files(f.filter(YEAR == 2025).filter(MONTH == 1).group_by("s").agg(X.sum()), False) == [(1, 12)]
    assert files(f.filter(MONTH == 1).join(f.filter(YEAR == 2024), on="x"), False) == [(3, 12), (4, 12)]
    assert files(pl.concat([f.filter(YEAR == 2025), f]), False) == [(4, 12), (12, 12)]
    assert files(f.filter(YEAR == 1), False) == [(0, 12)]


def test_other_scans_explain_as_ever(sales):
    one = sales / "year=2024" / "month=01" / "part.parquet"
    for f in (pl.scan_parquet(one), pl.scan_parquet(sales, hive_partitioning=False), pl.scan_parquet(str(sales / "*/*/*"))):
        assert files(f) == files(f, False) == []


def test_damage_shows_only_in_files_that_are_read(sales):
    f = pl.scan_parquet(sales)
    (sales / "year=2025/month=02/part.parquet").write_bytes(b"not Parquet at all")
    polars.DataFrame({"x": ["text"], "s": ["a"]}).write_parquet(sales / "year=2025/month=03/part.parquet")
    (sales / "year=2026/month=01/part.parquet").unlink()
    assert f.filter(YEAR == 2024).height == 12 and f.filter(MONTH == 12).height == 9
    with pytest.raises(pl.ParseError, match=r"year=2025.month=02.part\.parquet"):
        f.filter(YEAR == 2025, MONTH == 2).collect()
    with pytest.raises(pl.PlateletError, match=r"year=2025.month=03.part\.parquet"):
        f.filter(YEAR == 2025, MONTH == 3).collect()
    with pytest.raises(FileNotFoundError, match=r"year=2026[\\/]+month=01[\\/]+part\.parquet"):
        f.filter(YEAR == 2026).collect()


def test_a_file_that_changed_since_is_noticed(sales):
    f = pl.scan_parquet(sales).filter(YEAR == 2024)
    polars.DataFrame({"y": [1.5]}).write_parquet(sales / "year=2024/month=01/part.parquet")
    with pytest.raises(pl.PlateletError, match=r"month=01.part\.parquet"):
        f.collect()


def test_a_failing_filter_fails_as_on_any_column(sales):
    f = pl.scan_parquet(sales)
    with pytest.raises(pl.OverflowError):
        f.filter(YEAR * 2**62 > 0).collect()
    assert f.filter(YEAR * 2**62 > 0).explain()
    # A file without rows has no values that could fail.
    for path in (sales / "year=2026").rglob("*.parquet"):
        polars.DataFrame(schema={"x": polars.Int64, "s": polars.String}).write_parquet(path)
    assert f.filter(YEAR + (2**63 - 1 - 2025) > 0).height == 24


def test_row_groups_are_still_skipped(tmp_path):
    for k in (1, 2):
        (tmp_path / f"k={k}").mkdir()
        polars.DataFrame({"x": range(100_000), "s": ["text"] * 100_000}).write_parquet(tmp_path / f"k={k}" / "a.parquet", row_group_size=10_000)
    q = pl.scan_parquet(tmp_path).filter(pl.col("k") == 2, X >= 95_000)
    assert q.height == 5000 and q.select(pl.col("k").sum()).item() == 10_000
    read = [line for line in q.explain(analyze=True).splitlines() if "scan_parquet" in line]
    assert len(read) == 1 and "10,000" in read[0] and "1 of 2 files" in read[0]


def test_one_file_whose_pages_are_opened_ahead(tmp_path):
    """One with fewer pages than there are workers has them opened first, those of the filter's columns before the others."""
    for k in (1, 2):
        (tmp_path / f"k={k}").mkdir()
        table = {"a": range(60_000), "b": [f"{i % 1000}" for i in range(60_000)], "x": np.arange(60_000) % 977}
        pq.write_table(pa.table(table), tmp_path / f"k={k}" / "a.parquet", data_page_size=2**26)
    ours, theirs = (lib.scan_parquet(tmp_path).filter(lib.col("k") == 2, lib.col("x") < 40) for lib in (pl, polars))
    compare(to_table(theirs.collect()), to_table(ours))
    compare(to_table(theirs.select("k", "b").collect()), to_table(ours.select("k", "b")))


# --- With contracts, and columns of which only the nulls count --------------------------------------


@pytest.fixture
def orders(tmp_path):
    """The files have a column `k` of their own in front, which the folders replace. Those of k=2 have nulls in x."""
    for k in ("1", "2", NULL):
        (tmp_path / "orders" / f"k={k}").mkdir(parents=True)
        x = [None if k == "2" and i % 3 == 0 else i for i in range(1000)]
        table = {"k": [9] * 1000, "x": x, "s": [f"text {i % 40}" for i in range(1000)], "y": [i / 8 for i in range(1000)]}
        polars.DataFrame(table).write_parquet(tmp_path / "orders" / f"k={k}" / "a.parquet", row_group_size=300)
    return tmp_path / "orders"


@pytest.mark.parametrize("query", [
    lambda lib, f: f.select("k", lib.col("x").is_null().alias("n"), "s"),
    lambda lib, f: f.select(lib.col("k").is_null().alias("n"), "x", "s"),
    lambda lib, f: f.select("k", "s", "y").filter(lib.col("s") != "text 3"),
    lambda lib, f: f.filter(lib.col("x").is_null()).select("k", "y"),
    lambda lib, f: f.filter(lib.col("x").is_not_null(), lib.col("k").is_null()).select("s"),
    lambda lib, f: f.group_by("k").agg(lib.col("x").count().cast(lib.Int64), lib.col("s").max()).sort("k"),
    lambda lib, f: f.select(lib.col("k").count().cast(lib.Int64), lib.col("x").null_count().cast(lib.Int64) if lib is polars else lib.col("x").is_null().sum(), lib.col("y").sum()),
])
def test_columns_that_are_only_asked_for_nulls(orders, query):
    compare(to_table(query(polars, polars.scan_parquet(orders)).collect()), to_table(query(pl, pl.scan_parquet(orders))))


def test_a_contract_over_folders(orders, tmp_path):
    contract = pl.Contract({"k": pl.Int64, "x": pl.Int64, "s": pl.String, "y": pl.Float64}, errors={"k below 2": pl.col("k") < 2, "s known": pl.col("s") != "text 3"}, warnings={"y small": pl.col("y") < 100})
    f, held = pl.scan_parquet(orders), pl.DataFrame(polars.read_parquet(orders))
    assert f.check(contract).rows() == held.check(contract).rows()
    want = held.split(contract)
    assert want.counts["errors"]["k must not be null"] == 1000 and want.counts["errors"]["k below 2"] == 1000
    for got in (f.split(contract), f.split(contract, good=tmp_path / "good.parquet", rejected=tmp_path / "bad.parquet"), f.split(contract, good=tmp_path / "good.csv", rejected=tmp_path / "bad.csv")):
        assert got.counts == want.counts
        assert (got.good.rows(), got.rejected.rows()) == (want.good.rows(), want.rejected.rows())


def test_a_contract_after_a_filter_opens_no_more_files(orders):
    f = pl.scan_parquet(orders).filter(pl.col("k") == 1)
    block(orders, ["k=1"])
    contract = pl.Contract({"k": pl.Int64, "x": pl.Int64}, errors={"x small": pl.col("x") < 990})
    good, rejected, counts = f.split(contract)
    assert counts["rows"] == 1000 and rejected.height == 10 and good.select("k").unique().rows() == [(1,)]
    marked = f.check(contract)
    assert files(marked) == files(marked, False) == [(1, 3)] and files(marked.filter(pl.col("_errors").is_null())) == [(1, 3)]


def test_a_contract_that_the_folders_break(sales):
    with pytest.raises(pl.TypeMismatchError, match='column "month" is Int64, not String'):
        pl.scan_parquet(sales).check(pl.Contract({"month": pl.String}))
    assert pl.scan_parquet(sales, hive_schema={"month": pl.String}).split(pl.Contract({"month": pl.String})).counts["good"] == 36


# --- Sources -------------------------------------------------------------------------------------


def test_links_are_followed(sales, tmp_path):
    os.symlink(sales, tmp_path / "link")
    (tmp_path / "all").mkdir()
    os.symlink(sales / "year=2024", tmp_path / "all" / "year=7")
    assert pl.scan_parquet(tmp_path / "link").rows() == pl.scan_parquet(sales).rows()
    assert pl.scan_parquet(tmp_path / "all").select("year").unique().rows() == [(7,)]


def test_a_link_that_leads_back_up_is_an_error(sales):
    os.symlink(sales, sales / "year=2024" / "month=09")
    with pytest.raises(OSError, match="month=09"):
        pl.scan_parquet(sales)


def test_a_folder_holds_only_parquet(sales):
    (sales / "README.md").write_text("notes")
    with pytest.raises(pl.ParseError, match="README.md is not a Parquet file"):
        pl.scan_parquet(sales)
    (sales / "README.md").unlink()
    (sales / "year=2024/month=01/notes.txt").write_text("x")
    with pytest.raises(pl.ParseError, match="notes.txt is not a Parquet file"):
        pl.scan_parquet(sales)
    (sales / "year=2024/month=01/notes.txt").unlink()
    (sales / "_SUCCESS").write_text("")
    assert pl.scan_parquet(sales).height == 36


def test_a_folder_that_cannot_be_read(sales, tmp_path):
    (tmp_path / "empty" / "k=1").mkdir(parents=True)
    with pytest.raises(FileNotFoundError, match="empty"):
        pl.scan_parquet(tmp_path / "empty")
    with pytest.raises(IsADirectoryError):
        pl.scan_csv(tmp_path / "empty")
    with unreadable(sales / "year=2025"), pytest.raises(PermissionError, match="year=2025"):
        pl.scan_parquet(sales)


@contextmanager
def unreadable(folder):
    """A folder that may not be listed. On Windows a rule that denies it to everyone does that, where a mode has no say. Root, and on Windows an
    account that holds the privilege to back up files, reads it all the same: then the test is skipped."""
    if sys.platform == "win32":
        subprocess.run(["icacls", str(folder), "/deny", "*S-1-1-0:(RD)"], check=True, capture_output=True)
    else:
        os.chmod(folder, 0)
    try:
        try:
            os.listdir(folder)
        except PermissionError:
            yield
        else:
            pytest.skip("this account lists folders that it was denied")
    finally:
        if sys.platform == "win32":
            subprocess.run(["icacls", str(folder), "/remove:d", "*S-1-1-0"], check=True, capture_output=True)
        else:
            os.chmod(folder, 0o755)


def test_a_folder_name_that_is_not_utf_8(tmp_path):
    folder = os.fsencode(tmp_path) + b"/a/k=%FF"
    os.makedirs(folder)
    polars.DataFrame({"x": [1]}).write_parquet(os.fsdecode(folder) + "/a.parquet")
    with pytest.raises(pl.ParseError, match="not UTF-8"):
        pl.scan_parquet(tmp_path / "a")
    assert pl.scan_parquet(tmp_path / "a", hive_partitioning=False).rows() == [(1,)]


def test_files_in_memory_have_no_partitions(sales):
    data = (sales / "year=2024/month=01/part.parquet").read_bytes()
    assert pl.scan_parquet(data, hive_partitioning=True).columns == ["x", "s"]
    assert pl.scan_parquet(io.BytesIO(data), hive_partitioning=True).height == 3
    with pytest.raises(pl.ParseError, match="a file in memory is in no folder"):
        pl.scan_parquet([data, sales / "year=2024/month=01/part.parquet"], hive_partitioning=True)


def test_columns_of_other_types_stay_out_of_the_way(tmp_path):
    (tmp_path / "k=1").mkdir()
    pq.write_table(pa.table({"list": [[1], None], "x": [1, 2]}), tmp_path / "k=1" / "a.parquet")
    f = pl.scan_parquet(tmp_path)
    assert f.columns == ["list", "x", "k"] and f.schema["list"].name == pl.scan_parquet(tmp_path / "k=1/a.parquet").schema["list"].name
    assert f.select("x", "k").rows() == [(1, 1), (2, 1)]
    with pytest.raises(pl.UnsupportedError, match="list"):
        f.collect().rows()


def test_wrong_arguments(sales):
    for bad in (1, "yes"):
        with pytest.raises(TypeError, match="hive_partitioning"):
            pl.scan_parquet(sales, hive_partitioning=bad)
    for bad in ([("year", pl.Int64)], "year", 5):
        with pytest.raises(TypeError, match="hive_schema"):
            pl.scan_parquet(sales, hive_schema=bad)
    for bad in ("Int65", None):
        with pytest.raises(TypeError, match=str(bad)):
            pl.scan_parquet(sales, hive_schema={"year": bad})
    with pytest.raises(pl.UnsupportedError, match="year"):
        pl.scan_parquet(sales, hive_schema={"year": pl.Duration})
    with pytest.raises(pl.ColumnNotFoundError, match="partitions: none"):
        pl.scan_parquet(sales / "year=2024/month=01", hive_schema={"year": pl.Int64})


def test_what_is_written_reads_back(sales, tmp_path):
    f = pl.scan_parquet(sales)
    f.write_parquet(tmp_path / "all.parquet")
    f.write_csv(tmp_path / "all.csv")
    assert pl.scan_parquet(tmp_path / "all.parquet").rows() == pl.scan_csv(tmp_path / "all.csv").rows() == f.rows()
    # Partitions are written one by one.
    for (year,) in f.select("year").unique().rows():
        (tmp_path / "again" / f"year={year}").mkdir(parents=True)
        f.filter(YEAR == year).drop("year").write_parquet(tmp_path / "again" / f"year={year}" / "a.parquet")
    assert pl.scan_parquet(tmp_path / "again").select(f.columns).rows() == f.rows()


# --- Random layouts and filters ------------------------------------------------------------------

KEYS = {"i": ["1", "02", "-3", "40", NULL], "s": ["a", "B c", "é", "0", NULL], "d": ["2024-01-01", "2023-12-31", "2025-06-01"], "f": ["0.5", "2", "-1e2", NULL], "b": ["true", "false", NULL]}
LITERALS = {"i": [1, 2, 0, 40], "s": ["a", "B c", "z"], "d": [datetime.date(2024, 1, 1)], "f": [0.5, 2.0, -7.5], "x": [0, 50, 200, 999]}


def condition(rng, lib, keys, depth=0):
    """The same condition for either library, if `rng` is in the same state."""
    pick = rng.random()
    if depth < 3 and pick < 0.45:
        a, b = condition(rng, lib, keys, depth + 1), condition(rng, lib, keys, depth + 1)
        return a & b if rng.random() < 0.5 else a | b
    if depth < 3 and pick < 0.55:
        return ~condition(rng, lib, keys, depth + 1)
    key = rng.choice([*keys, "x"])
    c = lib.col(key)
    if key == "b":
        return c
    if rng.random() < 0.15:
        return c.is_null() if rng.random() < 0.5 else c.is_not_null()
    value = rng.choice(LITERALS[key])
    if rng.random() < 0.2 and key in "ix":
        return c.is_in([value, 3])
    return rng.choice([c.__eq__, c.__ne__, c.__lt__, c.__ge__, c.__gt__])(value)


@pytest.mark.parametrize("part", range(4))
def test_random_layouts_and_filters(part):
    for seed in range(part * 15, part * 15 + 15):
        rng = random.Random(seed)
        keys = rng.sample(sorted(KEYS), rng.randint(1, 3))
        paths = sorted({"/".join(f"{k}={rng.choice(KEYS[k])}" for k in keys) + f"/{rng.randint(0, 3)}.parquet" for _ in range(rng.randint(1, 40))})
        paths = sorted({*paths, "/".join(f"{k}={KEYS[k][0]}" for k in keys) + "/last.parquet"})  # a key that is always null would be text
        sizes = [rng.choice([0, 1, 7, 100, 3000]) for _ in paths]
        folder = tree(f"random {seed}", *((p, {"x": np.arange(n) + 10 * i, "y": polars.Series([f"{i}"] * n, dtype=polars.String)}) for i, (p, n) in enumerate(zip(paths, sizes))))
        ours, theirs = pl.scan_parquet(folder), polars.scan_parquet(folder)
        assert {k: str(v) for k, v in ours.schema.items()} == {k: str(v).partition("(")[0] for k, v in theirs.collect_schema().items()}, (seed, paths)
        for n in range(12):
            a, b = (ours.filter(condition(random.Random(f"{seed} {n}"), pl, keys)), theirs.filter(condition(random.Random(f"{seed} {n}"), polars, keys)))
            if n % 3 == 1:
                a, b = (f.select(keys[0], "x") for f in (a, b))
            if n % 3 == 2:
                a, b = a.group_by(keys).agg(X.sum()), b.group_by(keys, maintain_order=True).agg(polars.col("x").sum())
            try:
                compare(to_table(b.collect(engine="streaming" if n % 2 else "in-memory")), to_table(a))
            except AssertionError as e:
                raise AssertionError(f"seed {seed}, filter {n}: {a.explain()}") from e
