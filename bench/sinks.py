"""Time and memory of queries that write a file, against Polars' streaming sinks or between builds of platelet.

    lockf -k .cache/bench.lock .venv/bin/python bench/sinks.py polars now [--rounds N] [--runs N] [--only parquet]

The inputs are tables of PDS-H at scale factor 1 (bench/pdsh.py makes them). Each engine gets a fresh process per case and round, in turns, and the first run of
a process isn't counted. The file is on disk, not synced, and removed after every run. Before a case is timed, its files are read back and compared.
"""

import argparse
import json
import os
import shutil
import statistics
import subprocess
import sys
import tempfile
import time
from pathlib import Path

from ab import KEPT, ROOT, module


def cases(pl, tables):
    """{name: (query, sink, options)}"""
    scan = lambda name: pl.scan_parquet(tables / f"{name}.parquet")  # noqa: E731
    copy = lambda: scan("lineitem")  # noqa: E731
    numbers = lambda: scan("lineitem").select("l_orderkey", "l_partkey", "l_suppkey", "l_quantity", "l_extendedprice", "l_shipdate")  # noqa: E731
    some = lambda: scan("lineitem").filter(pl.col("l_returnflag") == "R").drop("comments")  # noqa: E731
    joined = lambda: scan("lineitem").join(scan("orders"), left_on="l_orderkey", right_on="o_orderkey").select(  # noqa: E731
        "l_orderkey", "o_custkey", "o_orderdate", "l_shipmode", (pl.col("l_extendedprice") * 2).alias("twice"))
    grouped = lambda: scan("lineitem").group_by("l_orderkey").agg(pl.col("l_extendedprice").sum().alias("sum"), pl.len().alias("n"))  # noqa: E731
    out = {f"parquet_copy_{c}": (copy, "sink_parquet", {"compression": c}) for c in ("zstd", "snappy", "lz4", "uncompressed")}
    out |= {f"parquet_{n}": (q, "sink_parquet", {}) for n, q in (("numbers", numbers), ("filter", some), ("join", joined), ("group", grouped))}
    return out | {f"csv_{n}": (q, "sink_csv", {}) for n, q in (("copy", copy), ("numbers", numbers), ("filter", some))}


def library(name):
    if name == "polars":
        import polars

        return polars
    sys.path.insert(0, str(ROOT / "src" if name == "now" else KEPT / name))
    import platelet

    return platelet


def write(name, pl, case, path):
    query, sink, options = case
    getattr(query(), sink)(path, **options, **({"engine": "streaming"} if name == "polars" else {}))


def serve(name, case, tables, path, runs):
    pl = library(name)
    case = cases(pl, Path(tables))[case]
    times = []
    for i in range(runs + 1):
        start = time.perf_counter()
        write(name, pl, case, path)
        times.append(time.perf_counter() - start)
        size = os.path.getsize(path)
        if runs:
            os.remove(path)
    print(json.dumps({"times": times[1:], "peak": module("run").peak_rss(), "size": size}))


def same(a, b):
    """Whether two files hold the same rows, in any order: a join of Polars promises none."""
    import polars

    read = polars.scan_csv if a.suffix == ".csv" else polars.scan_parquet
    x, y = read(a), read(b)
    names = x.collect_schema().names()
    # Floats of two writers can differ in the last digits, and decimals in their type.
    plain = lambda f: f.with_columns(polars.selectors.numeric().cast(polars.Float64).round(2)).with_columns(polars.selectors.temporal().cast(polars.Date))  # noqa: E731
    sums = lambda f: f.select(polars.len(), polars.struct(names).hash(1).sum().alias("hash")).collect(engine="streaming").row(0)  # noqa: E731
    return y.collect_schema().names() == names and sums(plain(x)) == sums(plain(y))


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("builds", nargs=2, help="polars, now, or a build that bench/ab.py kept")
    parser.add_argument("--only", default="", help="cases whose names contain this")
    parser.add_argument("--rounds", type=int, default=3)
    parser.add_argument("--runs", type=int, default=5)
    parser.add_argument("--dir", default=ROOT / ".cache", help="where to write: a RAM disk leaves out what the disk does")
    args = parser.parse_args()
    tables = module("pdsh").ensure(1.0)
    ratios, peaks = [], []
    print(f"{'':28} {args.builds[0]:>10} {args.builds[1]:>10}  ratio    MiB    MiB  ratio   file MiB")
    with tempfile.TemporaryDirectory(dir=args.dir) as tmp:
        for name in (n for n in cases(library("polars"), Path("/")) if args.only in n):
            files = [Path(tmp) / f"{i}.{name.partition('_')[0]}" for i in range(2)]

            def ask(i, runs):
                out = subprocess.run([sys.executable, __file__, "--worker", args.builds[i], name, str(tables), str(files[i]), str(runs)],  # noqa: B023
                                     capture_output=True, text=True, env={**os.environ, "PYTHONDONTWRITEBYTECODE": "1"})
                if out.returncode:
                    sys.exit(f"{name} on {args.builds[i]}: {out.stderr[-2000:]}")
                return json.loads(out.stdout)

            ask(0, 0), ask(1, 0)
            if not same(*files):
                sys.exit(f"{name}: the files differ")
            for file in files:
                file.unlink()
            done = ([], [])
            for i in range(args.rounds):
                for k in (0, 1)[:: 1 if i % 2 == 0 else -1]:
                    done[k].append(ask(k, args.runs))
            a, b = (statistics.median(t for d in side for t in d["times"]) * 1000 for side in done)
            x, y = (statistics.median(d["peak"] for d in side) / 2**20 for side in done)
            ratios.append(b / a)
            peaks.append(y / x)
            print(f"{name:28} {a:7.1f} ms {b:7.1f} ms  {b / a:5.2f} {x:6.0f} {y:6.0f}  {y / x:5.2f}   {done[0][0]['size'] / 2**20:.1f} {done[1][0]['size'] / 2**20:.1f}", flush=True)
    print(f"{'all':50}  {statistics.geometric_mean(ratios):5.2f} {'':13}  {statistics.geometric_mean(peaks):5.2f}")


if __name__ == "__main__":
    if sys.argv[1:2] == ["--worker"]:
        serve(*sys.argv[2:6], int(sys.argv[6]))
    else:
        main()
