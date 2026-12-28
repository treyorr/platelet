"""Three tasks from start to end: a join of a large file with a small one, a table as a NumPy array, and a CSV file with values that don't parse.

    lockf -k .cache/bench.lock .venv/bin/python bench/tasks.py [polars now duckdb pandas v040 ...]

`now` is the engine in src/, and any other name that isn't a library's a build that bench/ab.py keeps. DuckDB and pandas do only the join. The join reads the tables that `bench/pdsh.py --sf 10`
has made. Each library gets a process of its own for each task, one at a time, with all threads. The first of six runs isn't counted, and the time is
the median of the others. Peak memory is that of the process, so for the array it includes making the table. No time is printed unless all results agree.
"""

import json
import resource
import statistics
import subprocess
import sys
import tempfile
import time
from pathlib import Path

import numpy as np

ROOT = Path(__file__).parent.parent
TABLES = ROOT / ".cache" / "data" / "pdsh" / "10"
ROWS = 5_000_000


def messy(path):
    """Orders of which about 1% have "N/A" for a price."""
    import pyarrow as pa
    import pyarrow.csv

    r = np.random.default_rng(2)
    price = np.round(r.random(ROWS) * 100 + 0.01, 2).astype(str).astype(object)
    price[r.random(ROWS) < 0.01] = "N/A"
    shop = np.array(["north", "south", "east"])[r.integers(0, 3, ROWS)]
    table = pa.table({"id": np.arange(ROWS), "price": pa.array(price, pa.string()), "qty": r.integers(1, 50, ROWS), "shop": pa.array(shop)})
    pyarrow.csv.write_csv(table, path, pyarrow.csv.WriteOptions(quoting_style="none"))


def join(pl, collect, folder):
    lines, suppliers = (pl.scan_parquet(TABLES / f"{name}.parquet") for name in ("lineitem", "supplier"))
    both = lines.join(suppliers, left_on="l_suppkey", right_on="s_suppkey")
    query = both.group_by("s_nationkey").agg(pl.col("l_quantity").sum()).sort("s_nationkey")
    return lambda: collect(query), lambda frame: [(key, round(float(total))) for key, total in frame.rows()]


def to_numpy(pl, collect, folder):
    r = np.random.default_rng(1)
    frame = collect(pl.DataFrame({name: r.random(10_000_000) for name in "abcd"}).lazy())
    return frame.to_numpy, lambda array: [array.shape, array.sum(axis=0).round(3).tolist(), array[::999_983].tolist()]


def csv(pl, collect, folder):
    path, good, bad, c = folder / "orders.csv", folder / "good.parquet", folder / "bad.parquet", pl.col
    if pl.__name__ == "polars":
        def run():
            raw = pl.scan_csv(path, infer_schema=False).with_columns(
                i=c("id").cast(pl.Int64, strict=False), p=c("price").cast(pl.Float64, strict=False), q=c("qty").cast(pl.Int64, strict=False))
            fine = c("i").is_not_null() & c("p").is_not_null() & c("q").is_not_null() & c("shop").is_not_null() & (c("p") > 0)
            pl.collect_all([
                raw.filter(fine).select(id="i", price="p", qty="q", shop="shop").sink_parquet(good, lazy=True),
                raw.filter(~fine.fill_null(False)).select("id", "price", "qty", "shop").sink_parquet(bad, lazy=True),
            ], engine="streaming")
    else:
        types = {"id": pl.Int64, "price": pl.Float64, "qty": pl.Int64, "shop": pl.String}
        contract = pl.Contract(types, errors={"price must be positive": c("price") > 0})

        def run():
            pl.scan_csv(path).split(contract, good=good, rejected=bad)

    def result(_):
        import pyarrow.compute as pc
        import pyarrow.parquet as pq

        a, b = pq.read_table(good), pq.read_table(bad)
        return [len(a), pc.sum(a["id"]).as_py(), round(pc.sum(a["price"]).as_py(), 2), len(b), pc.sum(b["id"].cast("int64")).as_py(), pc.unique(b["price"]).to_pylist()]

    return run, result


def join_duckdb():
    import duckdb

    lines, suppliers = (f"'{TABLES / name}.parquet'" for name in ("lineitem", "supplier"))
    query = f"select s_nationkey, sum(l_quantity) from {lines} join {suppliers} on l_suppkey = s_suppkey group by s_nationkey order by s_nationkey"
    return lambda: duckdb.sql(query).fetchall(), lambda rows: [(key, round(float(total))) for key, total in rows]


def join_pandas():
    import pandas as pd

    def run():
        lines = pd.read_parquet(TABLES / "lineitem.parquet", columns=["l_suppkey", "l_quantity"])
        suppliers = pd.read_parquet(TABLES / "supplier.parquet", columns=["s_suppkey", "s_nationkey"])
        return lines.merge(suppliers, left_on="l_suppkey", right_on="s_suppkey").groupby("s_nationkey")["l_quantity"].sum()

    return run, lambda sums: [(key, round(float(total))) for key, total in sums.items()]


OTHERS = {"duckdb": join_duckdb, "pandas": join_pandas}
TASKS = {"join": join, "to_numpy": to_numpy, "csv": csv}


def worker(task, build, folder):
    if build == "polars":
        import polars as pl
    elif build not in OTHERS:
        sys.path.insert(0, str(ROOT / "src" if build == "now" else ROOT / ".cache" / "engines" / build))
        import platelet as pl
    run, result = OTHERS[build]() if build in OTHERS else TASKS[task](pl, (lambda q: q.collect(engine="streaming")) if build == "polars" else (lambda q: q.collect()), Path(folder))
    times = []
    for _ in range(6):
        out = None  # so that no two results are held
        start = time.perf_counter()
        out = run()
        times.append(time.perf_counter() - start)
    peak = resource.getrusage(resource.RUSAGE_SELF).ru_maxrss * (1 if sys.platform == "darwin" else 1024)
    print(json.dumps([statistics.median(times[1:]) * 1000, peak / 2**20, result(out)]))


def main(builds):
    with tempfile.TemporaryDirectory() as folder:
        messy(Path(folder) / "orders.csv")
        for task in TASKS:
            found = {}
            for build in builds:
                if build in OTHERS and task != "join":
                    continue
                done = subprocess.run([sys.executable, __file__, "--worker", task, build, folder], capture_output=True, text=True)
                if done.returncode:  # such as an older build that lacks something
                    print(f"{task:9} {build:7} {done.stderr.strip().splitlines()[-1].strip()}")
                else:
                    found[build] = json.loads(done.stdout)
            results = [result for *_, result in found.values()]
            if any(result != results[0] for result in results):
                raise SystemExit(f"{task}: the results differ: {results}")
            for build, (ms, peak, _) in found.items():
                print(f"{task:9} {build:7} {ms:8.1f} ms {peak:6,.0f} MiB", flush=True)


if __name__ == "__main__":
    worker(*sys.argv[2:]) if sys.argv[1:2] == ["--worker"] else main(sys.argv[1:] or ["polars", "now", "duckdb", "pandas"])
