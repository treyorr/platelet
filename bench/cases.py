"""What bench/run.py measures: the input files, and one query per case that both libraries run.

Inputs are written by pyarrow with the settings below and a fixed seed, so that neither library reads a
layout of its own making; only the case that says so reads a file that Polars wrote. Integers are Int64 throughout, so that no difference in sum types gets measured.
"""

import json
from dataclasses import dataclass
from pathlib import Path
from typing import Callable

import numpy as np
import polars
import pyarrow as pa
import pyarrow.compute as pc
import pyarrow.csv
import pyarrow.parquet as pq

DATA = Path(__file__).parent.parent / ".cache" / "data" / "bench"
SEED = 20261224
ROW_GROUP = 1_000_000
PARQUET = {"compression": "snappy", "use_dictionary": True, "write_statistics": True, "version": "2.6", "data_page_version": "1.0"}


# --- Inputs --------------------------------------------------------------------------------------


def labels(prefix, numbers, width=0):
    """Strings such as id0042, made through a dictionary: formatting 10M Python strings takes a minute."""
    values, codes = np.unique(numbers, return_inverse=True)
    words = pa.array([f"{prefix}{v:0{width}}" for v in values.tolist()])
    return pa.DictionaryArray.from_arrays(pa.array(codes), words).cast(pa.string())


def events(rng, n, start):
    return pa.table({
        "id": rng.integers(0, 2**62, n),
        "k": rng.integers(0, 1000, n),
        "cat": labels("category-", rng.integers(0, 100, n), 3),
        "v": rng.random(n),
        "q": pa.array(rng.integers(1, 100, n), mask=rng.random(n) < 0.05),
    })


def events_by_time(rng, n, start):
    """events, with a column that rises through the file, as in a log."""
    return events(rng, n, start).append_column("at", pa.array(np.arange(start, start + n)))


def events_with_nulls(rng, n, start):
    """events, with 10% nulls in the key, the filter and the aggregated column."""
    table = events(rng, n, start)
    for name in ("k", "v", "q"):
        column = pc.if_else(rng.random(n) < 0.1, None, table[name])
        table = table.set_column(table.column_names.index(name), name, column)
    return table


def grouping(rng, n, start, total, k=100):
    """The db-benchmark group-by table, with K=100 and no nulls."""
    few, many = k, max(1, total // k)
    return pa.table({
        "id1": labels("id", rng.integers(1, few + 1, n), 3),
        "id2": labels("id", rng.integers(1, few + 1, n), 3),
        "id3": labels("id", rng.integers(1, many + 1, n), 10),
        "id4": rng.integers(1, few + 1, n),
        "id5": rng.integers(1, few + 1, n),
        "id6": rng.integers(1, many + 1, n),
        "v1": rng.integers(1, 6, n),
        "v2": rng.integers(1, 16, n),
        "v3": np.round(rng.random(n) * 100, 6),
    })


def join_tables(rng, total):
    """The db-benchmark join tables: x, and three to join with, whose keys overlap x's by about 90%."""
    sizes = {"small": max(1, total // 10**6), "medium": max(1, total // 10**3), "big": total}

    def keys(size, overlap=0.9):
        """`size` unique keys for x, and `size` for the other table that share `overlap` of them."""
        extra = max(1, round(size * (1 - overlap)))
        pool = rng.permutation(size + extra) + 1
        return pool[:size], rng.permutation(pool[extra:])

    left, right = zip(*(keys(size) for size in sizes.values()))
    # id3 is unique in x, so it identifies a row of every join.
    x = [rng.choice(left[0], total), rng.choice(left[1], total), left[2]]
    yield "x", pa.table({
        **{f"id{i + 1}": x[i] for i in range(3)},
        **{f"id{i + 4}": labels("id", x[i]) for i in range(3)},
        "v1": np.round(rng.random(total) * 100, 6),
    })
    for level, (name, size) in enumerate(sizes.items(), 1):
        ids = [rng.choice(right[i], size) for i in range(level - 1)] + [right[level - 1]]
        yield name, pa.table({
            **{f"id{i + 1}": ids[i] for i in range(level)},
            **{f"id{i + 4}": labels("id", ids[i]) for i in range(level)},
            "v2": np.round(rng.random(size) * 100, 6),
        })


def write_chunks(path, total, make):
    rng, writer = np.random.default_rng(SEED), None
    for start in range(0, total, ROW_GROUP):
        chunk = make(rng, min(ROW_GROUP, total - start), start)
        writer = writer or pq.ParquetWriter(path, chunk.schema, **PARQUET)
        writer.write_table(chunk, row_group_size=ROW_GROUP)
    writer.close()


def write_input(name, rows, folder):
    path = folder / f"{name}.parquet"
    if name == "events":
        write_chunks(path, rows, events)
    elif name == "events_x5":
        write_chunks(path, rows * 5, events)
    elif name == "events_by_time":
        write_chunks(path, rows, events_by_time)
    elif name == "events_with_nulls":
        write_chunks(path, rows, events_with_nulls)
    elif name == "events_polars":
        polars.read_parquet(ensure("events", rows)).write_parquet(path)
    elif name == "grouping":
        write_chunks(path, rows, lambda rng, n, start: grouping(rng, n, start, rows))
    elif name == "events_csv":
        events_file = pq.ParquetFile(ensure("events", rows))
        with pa.csv.CSVWriter(folder / "events_csv.csv", events_file.schema_arrow) as out:
            for batch in events_file.iter_batches():
                out.write_batch(batch)
    else:  # x, small, medium, big
        for table_name, table in join_tables(np.random.default_rng(SEED), rows):
            pq.write_table(table, folder / f"{table_name}.parquet", row_group_size=ROW_GROUP, **PARQUET)


def ensure(name, rows) -> str:
    """The path of an input file, written if it isn't there yet for this size, seed and settings."""
    folder = DATA / str(rows)
    folder.mkdir(parents=True, exist_ok=True)
    stamp = folder / "written.json"
    settings = json.dumps([SEED, ROW_GROUP, PARQUET, pa.__version__] + [polars.__version__] * (name == "events_polars"))
    written = json.loads(stamp.read_text()) if stamp.exists() else {}
    path = folder / (f"{name}.csv" if name == "events_csv" else f"{name}.parquet")
    if written.get(name) != settings or not path.exists():
        write_input(name, rows, folder)
        written = json.loads(stamp.read_text()) if stamp.exists() else {}
        done = ("x", "small", "medium", "big") if name in ("x", "small", "medium", "big") else (name,)
        stamp.write_text(json.dumps({**written, **dict.fromkeys(done, settings)}))
    return str(path)


# --- Queries -------------------------------------------------------------------------------------


@dataclass(frozen=True)
class Case:
    about: str
    inputs: tuple[str, ...]
    query: Callable  # (pl, inputs) -> frame. Inputs are paths if `files`, else frames in memory
    key: tuple[str, ...] = ()  # identifies a row, where row order isn't promised by both libraries
    approx: tuple[str, ...] = ()  # columns derived from float sums
    floor: float = 0.0  # below this magnitude, their tolerance is absolute
    counts: tuple[str, ...] = ()  # UInt32 in Polars, Int64 in platelet
    files: bool = False
    polars: Callable | None = None  # Polars' own spelling, where that is faster than the shared one


def spike(key, table="events"):
    return lambda pl, f: (
        pl.scan_parquet(f[table]).filter(pl.col("v") > 0.5).group_by(key)
        .agg(pl.col("v").sum().alias("v_sum"), pl.len()))


def slice_of_time(pl, f):
    """2% of the rows, all in one of ten row groups. Statistics let a reader skip the other nine."""
    at, rows = pl.col("at"), int(Path(f["events_by_time"]).parent.name)  # inputs are filed by row count
    return (
        pl.scan_parquet(f["events_by_time"]).filter((at >= rows * 45 // 100) & (at < rows * 47 // 100)).group_by("k")
        .agg(pl.col("v").sum().alias("v_sum"), pl.len()))


def r_squared(pl, f):
    """db-benchmark q9 is corr(v1, v2) squared. platelet has no corr, so it computes it from sums."""
    x, y = pl.col("v1"), pl.col("v2")
    return (
        f["grouping"].group_by("id2", "id4")
        .agg(pl.len().cast(pl.Float64).alias("n"), x.sum().alias("x"), y.sum().alias("y"),
             (x * x).sum().alias("xx"), (y * y).sum().alias("yy"), (x * y).sum().alias("xy"))
        .with_columns((pl.col("n") * pl.col("xy") - pl.col("x") * pl.col("y")).alias("c"),
                      (pl.col("n") * pl.col("xx") - pl.col("x") * pl.col("x")).alias("vx"),
                      (pl.col("n") * pl.col("yy") - pl.col("y") * pl.col("y")).alias("vy"))
        .select("id2", "id4", (pl.col("c") * pl.col("c") / (pl.col("vx") * pl.col("vy"))).alias("r2")))


def r_squared_polars(pl, f):
    return f["grouping"].group_by("id2", "id4").agg((pl.corr("v1", "v2") ** 2).alias("r2"))


def top_two(pl, f):
    """db-benchmark q8. This window form also suits Polars best: 106 ms, against 161 ms with top_k(2)."""
    rank = pl.col("v3").rank("ordinal", descending=True).over("id6")
    return f["grouping"].select("id6", "v3", rank.alias("n")).filter(pl.col("n") <= 2).select("id6", "v3")


def group(about, keys, *aggregates, approx=(), counts=()):
    return Case(about, ("grouping",), lambda pl, f: f["grouping"].group_by(*keys).agg(*(a(pl) for a in aggregates)),
                key=keys, approx=approx, counts=counts)


def join(about, other, on, how="inner"):
    return Case(about, ("x", other), lambda pl, f: f["x"].join(f[other], on=on, how=how), key=("id3" if on != "id3" else on,))


CASES = {
    "spike": Case("Parquet scan, filter, group by 1,000 integers", ("events",), spike("k"), ("k",), ("v_sum",), counts=("len",), files=True),
    "spike_str": Case("the same by 100 strings", ("events",), spike("cat"), ("cat",), ("v_sum",), counts=("len",), files=True),
    "spike_hc": Case("the same by a nearly unique integer", ("events",), spike("id"), ("id",), ("v_sum",), counts=("len",), files=True),
    "spike_polars": Case("spike on a file that Polars wrote with its defaults", ("events_polars",), spike("k", "events_polars"),
                         ("k",), ("v_sum",), counts=("len",), files=True),
    "spike_nulls": Case("spike with 10% nulls in the key, filter and value columns", ("events_with_nulls",), spike("k", "events_with_nulls"),
                        ("k",), ("v_sum",), counts=("len",), files=True),
    "skip": Case("filter on a sorted column: statistics rule out 9 of 10 row groups", ("events_by_time",), slice_of_time,
                 ("k",), ("v_sum",), counts=("len",), files=True),
    "q1": group("sum by id1", ("id1",), lambda pl: pl.col("v1").sum()),
    "q2": group("sum by id1, id2", ("id1", "id2"), lambda pl: pl.col("v1").sum()),
    "q3": group("sum, mean by id3", ("id3",), lambda pl: pl.col("v1").sum(), lambda pl: pl.col("v3").mean(), approx=("v3",)),
    "q4": group("three means by id4", ("id4",), *(lambda pl, c=c: pl.col(c).mean() for c in ("v1", "v2", "v3")), approx=("v1", "v2", "v3")),
    "q5": group("three sums by id6", ("id6",), *(lambda pl, c=c: pl.col(c).sum() for c in ("v1", "v2", "v3")), approx=("v3",)),
    "q6": group("median, sd by id4, id5", ("id4", "id5"), lambda pl: pl.col("v3").median().alias("median"),
                lambda pl: pl.col("v3").std().alias("sd"), approx=("sd",)),
    "q7": group("max - min by id3", ("id3",), lambda pl: (pl.col("v1").max() - pl.col("v2").min()).alias("range")),
    "q8": Case("two largest by id6", ("grouping",), top_two, ("id6", "v3")),
    "q9": Case("r squared by id2, id4", ("grouping",), r_squared, ("id2", "id4"), ("r2",), floor=1.0, polars=r_squared_polars),
    "q10": group("sum, count by six keys", ("id1", "id2", "id3", "id4", "id5", "id6"), lambda pl: pl.col("v3").sum(),
                 lambda pl: pl.len(), approx=("v3",), counts=("len",)),
    "j1": join("inner join, small", "small", "id1"),
    "j2": join("inner join, medium", "medium", "id2"),
    "j3": join("left join, medium", "medium", "id2", "left"),
    "j4": join("inner join, medium, on strings", "medium", "id5"),
    "j5": join("inner join, big", "big", "id3"),
    "sort": Case("sort by a float", ("events",), lambda pl, f: f["events"].select("v", "id").sort("v")),
    "filter": Case("filter and project half the rows", ("events",), lambda pl, f: (
        f["events"].filter(pl.col("v") > 0.5).select("id", (pl.col("v") * 2 + pl.col("q")).alias("z")))),
    "csv": Case("CSV scan, group by 1,000 integers", ("events_csv",), lambda pl, f: (
        pl.scan_csv(f["events_csv"]).group_by("k").agg(pl.col("v").sum(), pl.col("q").sum())), ("k",), ("v",), files=True),
    "scan_mem": Case("Parquet scan of 5x the rows, all columns", ("events_x5",), lambda pl, f: (
        pl.scan_parquet(f["events_x5"]).filter(pl.col("v") > 0.1).group_by("cat")
        .agg(pl.col("v").sum(), pl.col("q").sum(), pl.col("k").max(), pl.col("id").min())), ("cat",), ("v",), files=True),
}
