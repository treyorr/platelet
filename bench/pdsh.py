"""PDS-H, the queries of Polars' own benchmark, on platelet and on Polars.

    lockf -k .cache/bench.lock .venv/bin/python bench/pdsh.py [--sf 1] [--only q5,q7] [--rounds N] [--runs N]
                                                             [--quick] [--check-only] [--json OUT]

The queries are those of github.com/pola-rs/polars-benchmark at the commit below, fetched into .cache/pdsh and imported
unmodified. While they load, `polars` names the library under test and `queries.polars.utils` is a stand-in whose
get_*_ds() return pl.scan_parquet(path). Both libraries get the same stand-ins, and q() is called with its defaults.

Data comes from tpchgen-cli (`uv pip install --python .venv/bin/python tpchgen-cli`), whose .tbl files are byte for
byte those of dbgen at scale factor 0.01. The benchmark's own scripts/prepare_data.py turns them into Parquet, with one
option more for scan_csv, which Polars 2.2.0 needs.

Measurement is that of bench/run.py: in each round both libraries get a fresh process, in turns, one at a time, with all
threads. A process runs the query several times; the first run is reported apart and the others are the warm runs.
Polars collects with engine="streaming". The timed region is q() and collect, so it includes the scans. The page cache is
warm for both. Peak memory is the peak RSS of the process. No time is printed for a query until platelet's result has
been compared with Polars', and at scale factor 1 Polars' with the answers in the benchmark's repository.

To profile platelet, build it with PLATELET_SYMBOLS=1, run one query over and over in one process and attach `sample` to the pid that it prints:

    lockf -k .cache/bench.lock .venv/bin/python bench/pdsh.py --sf 10 --loop q5 --seconds 30
    sample <pid> 10 -file q5.txt
"""

import argparse
import contextlib
import functools
import importlib
import importlib.util
import json
import os
import shutil
import statistics
import subprocess
import sys
import tempfile
import time
from pathlib import Path
from types import ModuleType

from common import ROOT, library

_spec = importlib.util.spec_from_file_location("bench_run", ROOT / "bench" / "run.py")
run = importlib.util.module_from_spec(_spec)  # by path: tests/ has a run.py too
_spec.loader.exec_module(run)  # it puts tests/ and bench/ on the path

REPO = "https://github.com/pola-rs/polars-benchmark.git"
COMMIT = "a252141a8bd4ad1998f20c7421c173223346a13d"
CACHE = ROOT / ".cache" / "pdsh"
SOURCE = CACHE / "polars-benchmark"
DATA = ROOT / ".cache" / "data" / "pdsh"
TABLES = ("region", "nation", "supplier", "customer", "part", "partsupp", "orders", "lineitem")
QUERIES = tuple(f"q{i}" for i in range(1, 23))
UTILS = {f"get_{name}_ds": table for name, table in zip(
    ("region", "nation", "supplier", "customer", "part", "part_supp", "orders", "line_item"), TABLES)}

# `gzip -1` in Python.
GZIP = """import gzip, shutil, sys
with gzip.GzipFile(fileobj=sys.stdout.buffer, mode="wb", compresslevel=1) as out:
    shutil.copyfileobj(sys.stdin.buffer, out, 1 << 20)"""
# The columns each query sorts by. Rows that are equal in them may come in any order. () is one row.
KEYS = {
    "q1": ("l_returnflag", "l_linestatus"), "q2": ("s_acctbal", "n_name", "s_name", "p_partkey"), "q3": ("revenue", "o_orderdate"),
    "q4": ("o_orderpriority",), "q5": ("revenue",), "q6": (), "q7": ("supp_nation", "cust_nation", "l_year"), "q8": ("o_year",),
    "q9": ("nation", "o_year"), "q10": ("revenue",), "q11": ("value",), "q12": ("l_shipmode",), "q13": ("custdist", "c_count"),
    "q14": (), "q15": ("s_suppkey",), "q16": ("supplier_cnt", "p_brand", "p_type", "p_size"), "q17": (),
    "q18": ("o_totalprice", "o_orderdat"), "q19": (), "q20": ("s_name",), "q21": ("numwait", "s_name"), "q22": ("cntrycode",),
}
# Counts, which are UInt32 in Polars and Int64 in platelet: "counts-are-int64" and "bool-sum-is-int64" in tests/divergences.py.
COUNTS = {
    "q1": ("count_order",), "q4": ("order_count",), "q12": ("high_line_count", "low_line_count"), "q13": ("c_count", "custdist"),
    "q16": ("supplier_cnt",), "q21": ("numwait",), "q22": ("numcust",),
}


class Unavailable(Exception):
    """The queries or the data can't be had here."""


# --- The queries and their data ----------------------------------------------------------------------


@contextlib.contextmanager
def locked():
    """One process at a time fetches and generates: the suite runs in several."""
    CACHE.mkdir(parents=True, exist_ok=True)
    with open(CACHE / "lock", "w") as f:
        if os.name == "nt":
            import msvcrt

            while True:  # one try gives up after 10 s
                with contextlib.suppress(OSError):
                    msvcrt.locking(f.fileno(), msvcrt.LK_LOCK, 1)
                    break
            try:
                yield
            finally:  # closing the file unlocks it too, but not at once
                msvcrt.locking(f.fileno(), msvcrt.LK_UNLCK, 1)
        else:
            import fcntl

            fcntl.flock(f, fcntl.LOCK_EX)
            yield


def command(*args, **options):
    try:
        return subprocess.run(list(map(str, args)), check=True, capture_output=True, text=True, **options).stdout
    except FileNotFoundError:
        raise Unavailable(f"{args[0]} isn't installed") from None
    except subprocess.CalledProcessError as e:
        raise Unavailable(f"{' '.join(map(str, args))} failed: {e.stderr.strip()[-500:]}") from None


def fetch():
    """The benchmark's repository at the pinned commit."""
    with locked():
        if not SOURCE.exists():
            part = CACHE / "fetching"
            shutil.rmtree(part, ignore_errors=True)
            command("git", "init", "-q", part)
            command("git", "-C", part, "fetch", "-q", "--depth", "1", REPO, COMMIT)
            command("git", "-C", part, "checkout", "-q", "FETCH_HEAD")
            part.rename(SOURCE)
    head, changes = command("git", "-C", SOURCE, "rev-parse", "HEAD").strip(), command("git", "-C", SOURCE, "status", "--porcelain")
    if head != COMMIT or changes:
        raise RuntimeError(f"{SOURCE} isn't commit {COMMIT} as it was fetched; remove it")


def tables_of(sf):
    return DATA / f"{sf:g}"


def generator():
    # `which` knows the endings that Windows wants.
    if found := shutil.which("tpchgen-cli", path=str(Path(sys.executable).parent)) or shutil.which("tpchgen-cli"):
        return found
    raise Unavailable("tpchgen-cli isn't installed: uv pip install --python .venv/bin/python tpchgen-cli")


def ensure(sf):
    """The Parquet files of one scale factor, made if they aren't there."""
    fetch()
    out = tables_of(sf)
    with locked():
        if out.exists():
            return out
        tool, part = generator(), DATA / f"{sf:g}.part"
        shutil.rmtree(part, ignore_errors=True)
        part.mkdir(parents=True)
        settings = stand_in("settings", Settings=lambda: None)
        with modules(settings=settings):
            spec = importlib.util.spec_from_file_location("pdsh_prepare_data", SOURCE / "scripts" / "prepare_data.py")
            prepare = importlib.util.module_from_spec(spec)
            spec.loader.exec_module(prepare)
        import polars

        # Every line ends in "|". Polars 2.2.0 refuses the empty column behind it unless told to ignore it.
        prepare.pl = stand_in("polars", scan_csv=functools.partial(polars.scan_csv, extra_columns="ignore"))
        columns = dict(prepare.table_columns)
        for table in TABLES:  # one at a time, and compressed, which scan_csv reads too: the text of SF 10 is 11 GB
            print(f"SF {sf:g}: {table}", file=sys.stderr, flush=True)
            text = part / f"{table}.tbl.gz"
            with open(text, "wb") as f:
                make = subprocess.Popen([tool, "-s", f"{sf:g}", "-T", table, "--stdout", "-q"], stdout=subprocess.PIPE)
                gzip = ["gzip", "-1"] if os.name != "nt" else [sys.executable, "-c", GZIP]  # Windows has none
                pack = subprocess.run(gzip, stdin=make.stdout, stdout=f)
                if make.wait() or pack.returncode:
                    raise Unavailable(f"generating {table} at scale factor {sf:g} failed")
            prepare.table_columns = {table: columns[table]}
            prepare.gen_parquet(part, partitioned=False)
            text.unlink()
        part.rename(out)
    return out


def stand_in(name, **contents):
    module = ModuleType(name)
    module.__dict__.update(contents)
    return module


@contextlib.contextmanager
def modules(**replaced):
    """These modules under these names, and no module of the benchmark left behind. `_` in a name stands for a dot."""
    names = {name.replace("_", "."): module for name, module in replaced.items()}

    def ours():
        return [n for n in sys.modules if n in names or n == "queries" or n.startswith("queries.")]

    before = {n: sys.modules.pop(n) for n in ours()}
    sys.modules.update(names)
    try:
        yield
    finally:
        for n in ours():
            del sys.modules[n]
        sys.modules.update(before)


def queries(pl, sf):
    """{"q1": q, ...}: the query functions, bound to `pl` and to the data of one scale factor."""
    tables = tables_of(sf)
    utils = stand_in("queries.polars.utils", **{
        get: (lambda table=table: pl.scan_parquet(tables / f"{table}.parquet")) for get, table in UTILS.items()})
    package = stand_in("queries", __path__=[str(SOURCE / "queries")])
    polars_package = stand_in("queries.polars", __path__=[str(SOURCE / "queries" / "polars")], utils=utils)
    package.polars = polars_package
    settings = stand_in("settings", Settings=lambda: stand_in("Settings", scale_factor=float(sf)))
    write_bytecode, sys.dont_write_bytecode = sys.dont_write_bytecode, True  # the checkout stays as it was fetched
    try:
        with modules(polars=pl, settings=settings, queries=package, queries_polars=polars_package, queries_polars_utils=utils):
            return {name: importlib.import_module(f"queries.polars.{name}").q for name in QUERIES}
    finally:
        sys.dont_write_bytecode = write_bytecode


def collect(pl, frame):
    return frame.collect(engine="streaming") if pl.__name__ == "polars" else frame.collect()


# --- Correctness -------------------------------------------------------------------------------------


def as_platelet_counts(query, table):
    """Polars' result with its counts as Int64."""
    import pyarrow as pa

    for name in COUNTS.get(query, ()):
        i = table.schema.get_field_index(name)
        if table.schema.field(i).type != pa.uint32():
            raise AssertionError(f"{query}: {name} is {table.schema.field(i).type} in Polars, not a UInt32 count")
        table = table.set_column(i, name, table.column(i).cast(pa.int64()))
    return table


def agree(query, expected, actual, rtol=1e-9):
    """Raise Mismatch unless the two have the same schema and rows, in the same order as far as the query sorts."""
    import pyarrow as pa
    from compare import compare

    floats = [f.name for f in expected.schema if pa.types.is_floating(f.type)]
    compare(expected.slice(0, 0), actual.slice(0, 0))  # names and types
    keys = list(KEYS[query])
    if not keys:
        compare(expected, actual, approx=dict.fromkeys(floats, rtol))
        return
    # Row by row, the sort keys are equal. Then, the rows with equal keys are the same rows.
    compare(expected.select(keys), actual.select(keys), approx={name: rtol for name in floats if name in keys})
    every = [n for n in expected.column_names if n not in floats] + floats
    compare(expected, actual, approx=dict.fromkeys(floats, rtol), sort_by=every)


@contextlib.contextmanager
def unrounded(pl):
    """While this holds, round() in a query does nothing."""
    round_, pl.Expr.round = pl.Expr.round, lambda self, decimals=0: self
    try:
        yield
    finally:
        pl.Expr.round = round_


def judge(query, expected, actual, raw):
    """As `agree`, but a sum that lies halfway between two cents may be rounded either way. Returns how many were.

    Sums of floats differ in their last bits, between runs of Polars too, so round(2) of exactly half a cent is no
    one's to say. `raw()` gives both results with round() left out. They must agree as `agree` has it, and a value that
    differs after rounding must differ by one cent and lie on the half before it.
    """
    import numpy as np
    import pyarrow as pa
    from compare import Mismatch

    try:
        agree(query, expected, actual)
        return 0
    except Mismatch as e:
        difference = e
    raw_expected, raw_actual = raw()
    agree(query, raw_expected, raw_actual)
    exact = [(f.name, "ascending") for f in expected.schema if not pa.types.is_floating(f.type)]
    if not exact or expected.num_rows != actual.num_rows:
        raise difference
    expected, actual, raw_expected = (t.sort_by(exact) for t in (expected, actual, raw_expected))
    ties = 0
    for name in expected.column_names:
        if not pa.types.is_floating(expected.schema.field(name).type):
            if expected[name] != actual[name]:
                raise difference
            continue
        a, b, v = (t[name].to_numpy() for t in (expected, actual, raw_expected))
        off = np.abs(a - b) > 1e-9 * np.abs(a)
        half = np.abs(v * 100 % 1 - 0.5) <= 1e-9 * np.abs(v * 100)
        if not np.all(half[off] & (np.abs(np.abs(a - b)[off] - 0.01) < 1e-6)):
            raise difference
        ties += int(off.sum())
    return ties


def answer(query, like):
    """The official result at scale factor 1, in the types of `like`."""
    import pyarrow.parquet as pq

    table = pq.read_table(SOURCE / "data" / "answers" / f"{query}.parquet")
    return table.cast(like.schema) if table.column_names == like.column_names else table


# --- Measurement -------------------------------------------------------------------------------------


def serve(name, query, sf, result_file):
    """One library, one query, one process, spoken to as in bench/run.py."""
    import pyarrow as pa
    from compare import to_table
    from harness import missing_feature

    try:
        pl = library(name)
        q = queries(pl, sf)[query]
        run.reply(loaded_rss=run.peak_rss())
        result = None
        for line in sys.stdin:
            if line.strip() != "run":
                break
            result = None
            start = time.perf_counter()
            result = collect(pl, q())
            collected = time.perf_counter()
            exported = pa.RecordBatchReader.from_stream(result).read_all()
            run.reply(seconds=collected - start, to_arrow=time.perf_counter() - start)
            del exported
        rss = run.peak_rss()
        if line.strip() == "save":
            with unrounded(pl):
                raw = collect(pl, q())
            for path, frame in ((result_file, result), (result_file + ".raw", raw)):
                table = to_table(frame)
                with pa.OSFile(path, "wb") as f, pa.ipc.new_file(f, table.schema) as out:
                    out.write_table(table)
        run.reply(peak_rss=rss, fallback=run.polars_fallback(q()) if name == "polars" else [])
    except Exception as e:
        if name != "platelet":
            raise
        feature = missing_feature(e)
        run.reply(**{"missing" if feature else "failed": feature or f"{type(e).__name__}: {e}"})


class Worker(run.Worker):
    def __init__(self, name, query, sf, result_file):
        threads = str(os.cpu_count())
        env = {**os.environ, "POLARS_MAX_THREADS": threads, "BLOOD_THREADS": threads}
        self.library = name
        self.process = subprocess.Popen([sys.executable, __file__, "--worker", name, query, f"{sf:g}", str(result_file)], env=env,
                                        stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True)
        self.runs = []
        self.loaded = self.read()

    def run(self):
        """False if the query didn't run, when loading or in this run."""
        if not {"missing", "failed"} & set(self.loaded):
            self.loaded |= (done := self.ask("run"))
            self.runs.append(done)
        return not {"missing", "failed"} & set(self.loaded)


def read_result(path):
    import pyarrow as pa

    with pa.ipc.open_file(path) as f:
        return f.read_all()


def measure(query, sf, rounds, runs, tmp):
    """{"polars": summary, "platelet": summary}, or with "missing" or "wrong" instead of platelet's."""
    from compare import Mismatch

    done, workers, out, w = {"polars": [], "platelet": []}, ["polars", "platelet"], {}, None
    try:
        for i in range(rounds):
            for name in workers[i % len(workers):] + workers[: i % len(workers)]:
                run.warm_file_cache(tables_of(sf).glob("*.parquet"))
                w = Worker(name, query, sf, tmp / name)
                if all(w.run() for _ in range(runs)):
                    done[name].append(w)
                    w.stop(save=i == 0)
                else:
                    reason = "missing" if "missing" in w.loaded else "failed"
                    out[reason] = w.loaded[reason]
                    w.process.communicate()
                    workers.remove(name)
                    del done[name]
            if i == 0:  # nothing is worth timing before the results agree
                if "platelet" not in done:
                    break
                polars = read_result(tmp / "polars")
                try:
                    if sf == 1:
                        # The answers carry rounding of their own, as the benchmark's check allows for.
                        agree(query, answer(query, polars), polars, rtol=1e-5)
                    out["ties"] = judge(query, as_platelet_counts(query, polars), read_result(tmp / "platelet"), lambda: (
                        as_platelet_counts(query, read_result(tmp / "polars.raw")), read_result(tmp / "platelet.raw")))
                except (Mismatch, AssertionError, ValueError) as e:
                    return {"wrong": str(e)}
    except run.Crash as e:
        w.process.kill()
        return {"failed": str(e)}
    for name, ws in done.items():
        out[name] = run.summary(ws)
    return out


# --- Output ------------------------------------------------------------------------------------------


def geometric_mean(values):
    return statistics.geometric_mean(values) if values else float("nan")


def report(results, check_only):
    """The table, the means, and the queries without a number."""
    compared = {q: r for q, r in results.items() if "platelet" in r}
    if check_only:
        print(f"\n{len(compared)} of {len(results)} queries agree with Polars: {', '.join(compared) or '-'}")
    else:
        print(f"\nWarm median in ms; peak RSS in MiB. A ratio is platelet / Polars: above 1, platelet is slower or larger.\n"
              f"{'query':6} {'Polars':>9} {'platelet':>9} {'ratio':>6} {'Polars MiB':>11} {'platelet MiB':>13} {'ratio':>6}")
        time_ratios, memory_ratios = {}, {}
        for q, r in compared.items():
            polars, platelet = r["polars"], r["platelet"]
            time_ratios[q] = platelet["median"] / polars["median"]
            memory_ratios[q] = platelet["peak_rss"] / polars["peak_rss"]
            fallback = f"  (Polars: {', '.join(polars['fallback'])})" if polars["fallback"] else ""
            print(f"{q:6} {polars['median'] * 1000:9.1f} {platelet['median'] * 1000:9.1f} {time_ratios[q]:6.2f} "
                  f"{polars['peak_rss'] / 2**20:11.0f} {platelet['peak_rss'] / 2**20:13.0f} {memory_ratios[q]:6.2f}{fallback}")
        if compared:
            wins = [q for q, x in time_ratios.items() if x < 1]
            losses = [q for q, x in time_ratios.items() if x >= 1]
            totals = [sum(r[name]["median"] for r in compared.values()) * 1000 for name in ("polars", "platelet")]
            print(f"\nOver {len(compared)} queries: geometric mean of time {geometric_mean(list(time_ratios.values())):.2f}, "
                  f"of peak memory {geometric_mean(list(memory_ratios.values())):.2f}; total time {totals[0]:.0f} ms Polars, "
                  f"{totals[1]:.0f} ms platelet.\nplatelet is faster on {len(wins)} ({', '.join(wins) or '-'}) "
                  f"and slower on {len(losses)} ({', '.join(losses) or '-'}).")
    if ties := {q: r["ties"] for q, r in results.items() if r.get("ties")}:
        print(f"\nSums exactly between two cents, which platelet and Polars rounded differently (see judge()): "
              f"{', '.join(f'{n} in {q}' for q, n in ties.items())}.")
    for key, what in (("missing", "Not available in platelet, and counted nowhere"), ("wrong", "WRONG RESULTS"), ("failed", "FAILED")):
        if found := {q: r[key] for q, r in results.items() if key in r}:
            print(f"\n{what}:")
            for q, why in found.items():
                print(f"  {q:6} {why}")


def loop(query, sf, seconds):
    pl = library("platelet")
    q = queries(pl, sf)[query]
    print(f"pid {os.getpid()}: {query} at SF {sf:g} for {seconds:g} s", flush=True)
    times, end = [], time.perf_counter() + seconds
    while time.perf_counter() < end or not times:
        start = time.perf_counter()
        collect(pl, q())
        times.append(time.perf_counter() - start)
    print(f"{len(times)} runs, median {statistics.median(times) * 1000:.1f} ms")


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--sf", type=float, default=1, help="scale factor (default 1)")
    parser.add_argument("--only", default=",".join(QUERIES), help="comma-separated, as in q5,q7 (default: all)")
    parser.add_argument("--rounds", type=int, help="fresh processes per library and query (default 5)")
    parser.add_argument("--runs", type=int, help="runs per process; the first is reported apart (default 6)")
    parser.add_argument("--quick", action="store_true", help="1 round of 3 runs")
    parser.add_argument("--check-only", action="store_true", help="only compare the results")
    parser.add_argument("--json", type=Path, metavar="OUT")
    parser.add_argument("--loop", metavar="QUERY", help="run one platelet query repeatedly, for a profiler")
    parser.add_argument("--seconds", type=float, default=10, help="how long --loop runs (default 10)")
    args = parser.parse_args()
    names = args.only.split(",")
    if unknown := set(names + ([args.loop] if args.loop else [])) - set(QUERIES):
        parser.error(f"no such query: {', '.join(sorted(unknown))}")
    rounds, runs = (1, 3) if args.quick else (5, 6)
    rounds, runs = (1, 1) if args.check_only else (args.rounds or rounds, args.runs or runs)

    ensure(args.sf)
    if args.loop:
        loop(args.loop, args.sf, args.seconds)
        return
    environment = {k: v for k, v in run.machine().items() if k not in ("input", "pandas")}
    environment["data"] = f"SF {args.sf:g}, {sum(f.stat().st_size for f in tables_of(args.sf).iterdir()) / 1e9:.3f} GB of Parquet"
    print("\n".join(f"{k:9} {v}" for k, v in environment.items()))
    if not args.check_only:
        print(f"{'method':9} {rounds} round(s) of {runs} runs")
    results = {}
    with tempfile.TemporaryDirectory() as tmp:
        for q in names:
            r = results[q] = measure(q, args.sf, rounds, runs, Path(tmp))
            state = next((f"{k}: {r[k]}" for k in ("missing", "wrong", "failed") if k in r), "ok")
            print(f"  {q}: {state.splitlines()[0]}", file=sys.stderr, flush=True)
    report(results, args.check_only)
    if args.json:
        args.json.write_text(json.dumps({"environment": environment, "sf": args.sf, "rounds": rounds, "runs": runs,
                                         "queries": results}, indent=2) + "\n")
    sys.exit(any({"wrong", "failed"} & set(r) for r in results.values()))


if __name__ == "__main__":
    if sys.argv[1:2] == ["--worker"]:
        serve(sys.argv[2], sys.argv[3], float(sys.argv[4]), sys.argv[5])
    else:
        try:
            main()
        except Unavailable as e:
            sys.exit(str(e))
