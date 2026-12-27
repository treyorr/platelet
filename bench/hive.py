"""Time of queries over folders such as `year=1995/month=3`, against Polars' streaming engine.

    lockf -k .cache/bench.lock .venv/bin/python bench/hive.py [--rounds N] [--runs N] [--only month]

The rows are lineitem of PDS-H at scale factor 1, in a file for each month (84) or for each day (2,526) in which they were shipped. A time includes finding the
files. `dates` is the same question as `month`, asked with a column that the files have, so all of them are opened. Each engine gets a fresh process per
query and round, in turns, and the first run of a process isn't counted. Before a query is timed, its results are compared.
"""

import argparse
import json
import statistics
import subprocess
import sys
import time
from datetime import date

from ab import ROOT, module

DATA = ROOT / ".cache" / "data" / "hive"


def queries(pl):
    """{name: a function that makes the query}"""
    months = lambda **options: pl.scan_parquet(DATA / "months", **options)  # noqa: E731
    days = lambda: pl.scan_parquet(DATA / "days")  # noqa: E731
    total = lambda f: f.group_by("l_returnflag").agg(pl.col("l_extendedprice").sum(), pl.col("l_quantity").max()).sort("l_returnflag")  # noqa: E731
    at, year, month = pl.col("l_shipdate"), pl.col("year"), pl.col("month")
    return {
        "all": lambda: total(months()),
        "all, by month": lambda: months().group_by("year", "month").agg(pl.col("l_quantity").sum()).sort("year", "month"),
        "all, no partitions": lambda: total(months(hive_partitioning=False)),
        "year": lambda: total(months().filter(year == 1995)),
        "month": lambda: total(months().filter(year == 1995, month == 3)),
        "dates": lambda: total(months(hive_partitioning=False).filter(at >= date(1995, 3, 1), at < date(1995, 4, 1))),
        "mixed": lambda: total(months().filter(((year == 1995) & (pl.col("l_quantity") > 40)) | ((year == 1997) & (month == 1) & (pl.col("l_quantity") < 5)))),
        "none": lambda: total(months().filter(year == 2020)),
        "one of 2526 files": lambda: total(days().filter(pl.col("day") == date(1995, 3, 15))),
        "all of 2526 files": lambda: total(days()),
    }


def make(paths):
    import polars

    f = polars.scan_parquet(paths / "lineitem.parquet").collect()
    at = polars.col("l_shipdate")
    for name, keys in {"months": {"year": at.dt.year(), "month": at.dt.month()}, "days": {"day": at.cast(polars.Date)}}.items():
        if (DATA / name).exists():
            continue
        unfinished = DATA / f"{name}.unfinished"
        for key, part in f.with_columns(**keys).partition_by(list(keys), as_dict=True, include_key=False).items():
            folder = unfinished.joinpath(*(f"{k}={v}" for k, v in zip(keys, key)))
            folder.mkdir(parents=True, exist_ok=True)
            part.write_parquet(folder / "part.parquet")
        unfinished.rename(DATA / name)


def library(name):
    if name == "polars":
        import polars

        return polars
    sys.path.insert(0, str(ROOT / "src"))
    import platelet

    return platelet


def serve(name, query, runs):
    q, times = queries(library(name))[query], []
    for _ in range(runs + 1):
        start = time.perf_counter()
        q().collect(**({"engine": "streaming"} if name == "polars" else {}))
        times.append((time.perf_counter() - start) * 1000)
    print(json.dumps(times[1:]))


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--rounds", type=int, default=3)
    parser.add_argument("--runs", type=int, default=5)
    parser.add_argument("--only")
    parser.add_argument("--serve", nargs=2)
    args = parser.parse_args()
    if args.serve:
        return serve(*args.serve, args.runs)
    make(module("pdsh").ensure(1.0))
    sys.path.insert(0, str(ROOT / "tests"))
    from compare import compare, to_table

    ours, theirs = queries(library("platelet")), queries(library("polars"))
    print("| | files read | platelet ms | Polars ms | ratio |\n|---|--:|--:|--:|--:|")
    for query in args.only.split(";") if args.only else ours:
        want = to_table(theirs[query]().collect(engine="streaming"))
        compare(want, to_table(ours[query]().collect()), approx={f.name: 1e-9 for f in want.schema if f.name.startswith("l_") and str(f.type) == "double"})
        read = [word for word in ours[query]().explain().splitlines()[0].split(", ") if word.endswith(" files")]
        times = {"platelet": [], "polars": []}
        for i in range(args.rounds):
            for name in sorted(times, reverse=i % 2 == 1):
                command = [sys.executable, __file__, "--serve", name, query, "--runs", str(args.runs)]
                times[name] += json.loads(subprocess.run(command, check=True, capture_output=True, text=True).stdout)
        a, b = (statistics.median(times[n]) for n in ("platelet", "polars"))
        print(f"| {query} | {read[0].removesuffix(' files') if read else 'all'} | {a:.1f} | {b:.1f} | {a / b:.2f} |", flush=True)


if __name__ == "__main__":
    main()
