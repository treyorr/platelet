"""The 22 queries of PDS-H on DuckDB and pandas, to stand beside those of bench/pdsh.py.

    lockf -k .cache/bench.lock .venv/bin/python bench/others.py [--sf 1] [--libraries duckdb,pandas] [--rounds 3] [--runs 4] [--json OUT]

The queries are those of the same commit of the benchmark's repository, for either library. DuckDB has its default settings and returns an
Arrow table. pandas reads with pyarrow, and is given only the columns that a query names, which the benchmark itself doesn't do and which makes
it faster. As in bench/pdsh.py, each query gets fresh processes, one at a time, the time includes reading the files, the first run of a process isn't counted,
and at scale factor 1 no time is printed for a query until its result has been compared with the published answer.

A process that needs more than --memory bytes, 8 GB unless given, is stopped, and its query counts as out of memory. The limit is there because pandas holds whole
columns: at scale factor 10 some queries need more than this machine has, and macOS would swap until nothing else runs. What counts is the footprint that
Activity Monitor shows, looked at every 10 ms. The peaks in bench/pdsh-sf10.json, of Polars and Platelet, are far below the limit.

pandas 3 refuses to compare the dates of a Parquet file with a pd.Timestamp, as five of its queries do. They get a datetime.date there.
"""

import argparse
import ctypes
import datetime
import importlib
import json
import re
import resource
import statistics
import subprocess
import sys
import time
from importlib.metadata import version
from pathlib import Path

import pdsh


def footprint(pid):
    """The bytes of memory that macOS or Linux counts for a process, compressed and swapped ones included."""
    if sys.platform == "darwin":
        info = (ctypes.c_uint64 * 64)()  # struct rusage_info_v0: a uuid of two words, and ri_phys_footprint is the eighth number after it
        return info[9] if ctypes.CDLL(None).proc_pid_rusage(pid, 0, info) == 0 else 0
    try:
        status = dict(line.split(":", 1) for line in Path(f"/proc/{pid}/status").read_text().splitlines())
        return sum(int(status[name].split()[0]) * 1024 for name in ("VmRSS", "VmSwap") if name in status)
    except OSError:
        return 0


def watched(command, limit):
    """What the process wrote, or None if it was stopped for its memory."""
    process = subprocess.Popen(command, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
    while process.poll() is None:
        if footprint(process.pid) > limit:
            process.kill()
            process.communicate()
            return None
        time.sleep(0.01)
    out, errors = process.communicate()
    if process.returncode:
        raise SystemExit(f"{' '.join(command[3:5])}: {errors[-1500:]}")
    return json.loads(out)


def check(query, result):
    import polars as pl
    from polars.testing import assert_frame_equal

    expected = pl.read_parquet(pdsh.SOURCE / "data" / "answers" / f"{query}.parquet")
    actual = pl.DataFrame(result) if not hasattr(result, "reset_index") else pl.from_pandas(result.reset_index(drop=True))
    actual = actual.with_columns(pl.selectors.string().str.strip_chars_end())
    expected = expected.with_columns(pl.selectors.string().str.strip_chars_end())
    keys = [key for key in expected.columns if not expected[key].dtype.is_float()]  # rows that are equal in what a query sorts by have no order
    assert_frame_equal(actual.sort(keys), expected.sort(keys), check_dtypes=False, rel_tol=1e-5, abs_tol=0.011)


def worker(library, query, sf, runs):
    import pyarrow  # noqa: F401  the workers of bench/pdsh.py have it loaded too

    tables, found = pdsh.tables_of(sf), []
    source = (pdsh.SOURCE / "queries" / library / f"{query}.py").read_text()
    if library == "duckdb":
        import duckdb

        connection = duckdb.connect()
        utils = {get: (lambda table=table: f"'{tables / table}.parquet'") for get, table in pdsh.UTILS.items()}
        utils["run_query"] = lambda number, text: found.append(lambda: connection.sql(text).to_arrow_table())
    else:
        import pandas as pd
        import pyarrow.parquet as pq

        pd.options.mode.copy_on_write = True

        def read(table):
            path = tables / f"{table}.parquet"
            columns = [name for name in pq.read_schema(path).names if re.search(rf"\b{name}\b", source)]
            return pd.read_parquet(path, dtype_backend="pyarrow", columns=columns)

        # A query calls each of these once on the outside, where the benchmark can load the data before it measures. We don't.
        ready = []
        utils = {get: (lambda table=table: read(table) if ready else None) for get, table in pdsh.UTILS.items()}
        utils["run_query"] = lambda number, function: (ready.append(True), found.append(function))
    package = pdsh.stand_in("queries", __path__=[str(pdsh.SOURCE / "queries")])
    inner = pdsh.stand_in(f"queries.{library}", __path__=[str(pdsh.SOURCE / "queries" / library)], utils=pdsh.stand_in(f"queries.{library}.utils", **utils))
    settings = pdsh.stand_in("settings", Settings=lambda: pdsh.stand_in("Settings", scale_factor=float(sf)))
    sys.dont_write_bytecode = True
    with pdsh.modules(settings=settings, queries=package, **{f"queries_{library}": inner, f"queries_{library}_utils": inner.utils}):
        module = importlib.import_module(f"queries.{library}.{query}")
        if hasattr(module, "pd"):
            module.pd = pdsh.stand_in("pandas", **{**vars(module.pd), "Timestamp": datetime.date.fromisoformat})
        module.q()
    times = []
    for _ in range(runs):
        result = None
        start = time.perf_counter()
        result = found[0]()
        times.append(time.perf_counter() - start)
    peak = resource.getrusage(resource.RUSAGE_SELF).ru_maxrss * (1 if sys.platform == "darwin" else 1024)
    if sf == 1:
        check(query, result)
    print(json.dumps({"times": times, "peak_rss": peak}))


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--sf", type=float, default=1)
    parser.add_argument("--libraries", default="duckdb,pandas")
    parser.add_argument("--only", default=",".join(pdsh.QUERIES))
    parser.add_argument("--rounds", type=int, default=3)
    parser.add_argument("--runs", type=int, default=4)
    parser.add_argument("--memory", type=float, default=8e9, help="bytes that a process may use (default 8e9)")
    parser.add_argument("--json", type=Path, metavar="OUT")
    args = parser.parse_args()
    libraries = args.libraries.split(",")
    pdsh.ensure(args.sf)
    results = {}
    for query in args.only.split(","):
        results[query] = {}
        for library in libraries:
            ran = []
            for _ in range(args.rounds):
                command = [sys.executable, __file__, "--worker", library, query, f"{args.sf:g}", str(args.runs)]
                ran.append(watched(command, args.memory))
                if ran[-1] is None:
                    break
            if ran[-1] is None:
                results[query][library] = {"out_of_memory": args.memory}
                continue
            warm = [t for one in ran for t in one["times"][1:]]
            results[query][library] = {"first": statistics.median(one["times"][0] for one in ran), "median": statistics.median(warm), "min": min(warm),
                                       "max": max(warm), "peak_rss": statistics.median(one["peak_rss"] for one in ran)}
        print(query, *(f"{library} out of memory" if "out_of_memory" in r else f"{library} {r['median'] * 1000:.1f} ms {r['peak_rss'] / 2**20:,.0f} MiB" for library, r in results[query].items()), sep="  ", flush=True)
    for library in libraries:
        ran = [r[library] for r in results.values() if "median" in r[library]]
        total, peak = sum(r["median"] for r in ran), pdsh.geometric_mean([r["peak_rss"] / 2**20 for r in ran])
        print(f"{library} {version(library)}: {len(ran)} of {len(results)} queries, {total * 1000:,.0f} ms in total, {peak:,.0f} MiB in the geometric mean")
    if args.json:
        environment = {"machine": "see bench/pdsh-sf1.json", **{library: version(library) for library in libraries}}
        args.json.write_text(json.dumps({"environment": environment, "sf": args.sf, "rounds": args.rounds, "runs": args.runs, "memory": args.memory, "queries": results}, indent=2) + "\n")


if __name__ == "__main__":
    if sys.argv[1:2] == ["--worker"]:
        worker(sys.argv[2], sys.argv[3], float(sys.argv[4]), int(sys.argv[5]))
    else:
        main()
