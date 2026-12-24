"""Compare platelet with Polars: time, memory, import time and size.

    python bench/run.py [--cases spike,q1,...] [--rows N] [--threads N[,N]] [--rounds N] [--runs N] [--json OUT]

Polars gets its strongest setting: lazy queries, collect(engine="streaming"), default optimizations,
scan_* for files and one chunk per column for data in memory. In each round every library gets a fresh
process with the same thread count, one after the other and in turns, so that a slow minute on the machine hits
both. Only one process is alive at a time: two that hold gigabytes push each other's memory out, and then
each time says something about the other library. Input files are read once beforehand: the first run is that
of a new process, not of a cold disk.

The timed region is building the query and collecting it into the library's own memory. No time is printed
until the results have been compared with the comparator of the test suite. If platelet can't run a case,
Polars is checked against its own in-memory engine instead.
"""

import argparse
import datetime
import importlib.metadata
import json
import os
import platform
import re
import resource
import statistics
import subprocess
import sys
import time
import zipfile
from pathlib import Path

ROOT = Path(__file__).parent.parent
sys.path[:0] = [str(ROOT / "tests"), str(ROOT / "bench")]

LIBRARIES = {"polars": ["polars", "polars-runtime-32"], "platelet": ["platelet"]}


# --- Worker: one library, one case, one process ----------------------------------------------------


def peak_rss() -> int:
    peak = resource.getrusage(resource.RUSAGE_SELF).ru_maxrss
    return peak if sys.platform == "darwin" else peak * 1024


def worker(library, case_name, rows):
    """Prints one line when loaded, one per run, and one at the end. The parent decides when a run starts."""
    from harness import missing_feature

    try:
        serve(library, case_name, rows)
    except Exception as e:
        if (feature := missing_feature(e)) is None:
            raise
        reply(missing=feature)


def reply(**message):
    print(json.dumps(message), flush=True)


def serve(library, case_name, rows):
    import pyarrow as pa
    from cases import CASES, ensure
    from compare import to_table
    from harness import import_platelet

    case = CASES[case_name]
    if library == "platelet":
        pl, query = import_platelet(), case.query
        collect = lambda frame: frame.collect()  # noqa: E731
    else:
        import polars as pl

        query = case.polars or case.query
        engine = "in-memory" if library == "polars-in-memory" else "streaming"
        collect = lambda frame: frame.collect(engine=engine)  # noqa: E731
    paths = {name: ensure(name, rows) for name in case.inputs}
    inputs = paths if case.files else {name: load(pl, path) for name, path in paths.items()}
    reply(loaded_rss=peak_rss())

    result = None
    for line in sys.stdin:
        if line.strip() != "run":
            break
        result = None  # free the last result outside the timed region
        start = time.perf_counter()
        result = collect(query(pl, inputs))
        collected = time.perf_counter()
        exported = pa.RecordBatchReader.from_stream(result).read_all()
        reply(seconds=collected - start, to_arrow=time.perf_counter() - start)
        del exported
    rss = peak_rss()
    if line.strip() == "save":
        table = to_table(result)
        with pa.OSFile(str(result_path(library, os.getppid())), "wb") as f:
            with pa.ipc.new_file(f, table.schema, options=pa.ipc.IpcWriteOptions(compression="lz4")) as out:
                out.write_table(table, max_chunksize=1_000_000)
    reply(peak_rss=rss, fallback=polars_fallback(query(pl, inputs)) if library == "polars" else [])


def load(pl, path):
    """An input frame with one chunk per column, which is what Polars' rechunk() would make."""
    import pyarrow.parquet as pq

    frame = pl.from_arrow(pq.read_table(path).combine_chunks())
    return frame.rechunk().lazy() if hasattr(frame, "rechunk") else frame.collect()


def polars_fallback(query):
    """The nodes of the streaming plan that Polars hands to its in-memory engine."""
    plan = query.show_graph(engine="streaming", plan_stage="physical", raw_output=True, show=False)
    return sorted(set(re.findall(r"in-memory-(?:map|join)", plan)))


def result_path(library, parent):
    from cases import DATA

    return DATA / f"result-{parent}-{library}.arrow"


# --- Parent ----------------------------------------------------------------------------------------


class Crash(Exception):
    pass


class Worker:
    def __init__(self, library, case, rows, threads):
        env = {**os.environ, "POLARS_MAX_THREADS": str(threads), "BLOOD_THREADS": str(threads)}
        self.library = library
        self.process = subprocess.Popen([sys.executable, __file__, "--worker", library, case, str(rows)], env=env,
                                        stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True)
        self.runs = []
        self.loaded = self.read()

    def read(self):
        line = self.process.stdout.readline()
        if not line:
            raise Crash(f"{self.library} crashed (exit {self.process.wait()})")
        return json.loads(line)

    def ask(self, what):
        self.process.stdin.write(what + "\n")
        self.process.stdin.flush()
        return self.read()

    def run(self):
        """False if platelet turned out to lack a feature, when loading or in this run."""
        if "missing" not in self.loaded:
            self.loaded |= (run := self.ask("run"))
            self.runs.append(run)
        return "missing" not in self.loaded

    def stop(self, save):
        self.finished = self.ask("save" if save else "stop")
        self.process.wait()


def measure(name, rows, threads, rounds, runs):
    from cases import CASES, ensure

    for table in CASES[name].inputs:
        with open(ensure(table, rows), "rb") as f:  # so that whoever runs first doesn't pay for a cold file cache
            while f.read(1 << 24):
                pass
    out, done = {}, {library: [] for library in LIBRARIES}
    w = None
    try:
        for i in range(rounds):
            for library in list(done)[:: -1 if i % 2 else 1]:
                w = Worker(library, name, rows, threads)
                if all(w.run() for _ in range(runs)):
                    done[library].append(w)
                else:
                    out[library] = {"missing": w.loaded["missing"]}
                    del done[library]
                w.stop(save=i == 0)
            if i == 0:  # nothing is worth timing before the results agree
                if "platelet" not in done:
                    w = Worker("polars-in-memory", name, rows, threads)
                    w.run()
                    w.stop(save=True)
                out["parity"] = parity(name, "platelet" if "platelet" in done else "polars-in-memory")
                if out["parity"]:
                    break
    except Crash as e:
        w.process.kill()
        return {"platelet": {}, "polars": {}, "parity": str(e)}
    return out | {library: summary(workers) for library, workers in done.items()}


def summary(workers):
    """Of all rounds: a first run counts as one, all others as warm."""
    first = [w.runs[0]["seconds"] for w in workers]
    warm = [run for w in workers for run in w.runs[1:] or w.runs]
    seconds = [run["seconds"] for run in warm]
    return {
        "first": statistics.median(first), "median": statistics.median(seconds), "min": min(seconds), "max": max(seconds),
        "to_arrow_median": statistics.median([run["to_arrow"] for run in warm]),
        "peak_rss": statistics.median([w.finished["peak_rss"] for w in workers]), "loaded_rss": statistics.median([w.loaded["loaded_rss"] for w in workers]),
        "fallback": workers[0].finished["fallback"],
    }


def parity(name, other):
    """None if the results agree, else what differs."""
    import pyarrow as pa
    from cases import CASES
    from compare import Mismatch, compare

    case = CASES[name]

    def result(library):
        path = result_path(library, os.getpid())
        with pa.ipc.open_file(path) as f:
            table = f.read_all()
        path.unlink()
        if library != "platelet":
            for column in case.counts:
                i = table.schema.get_field_index(column)
                table = table.set_column(i, column, table.column(i).cast(pa.int64()))
        return table

    try:
        compare(result("polars"), result(other), approx=dict.fromkeys(case.approx, 1e-9), sort_by=case.key, floor=case.floor)
    except Mismatch as e:
        return f"{other} differs from Polars: {e}"
    return None


def import_times(runs=15):
    """Milliseconds from starting Python to its exit, in fresh processes with a warm file cache."""
    source = str(ROOT / "src")
    code = {"python": "pass", "polars": "import polars", "platelet": "import platelet"}
    if not platelet_version():
        del code["platelet"]
    env = {**os.environ, "PYTHONPATH": source} if not installed("platelet") else os.environ
    times = {name: [] for name in code}
    for i in range(runs + 1):
        for name, statement in code.items():
            start = time.perf_counter()
            subprocess.run([sys.executable, "-c", statement], env=env, check=True)
            if i:  # the first round warms the file cache
                times[name].append((time.perf_counter() - start) * 1000)
    return {name: {"median": statistics.median(t), "min": min(t)} for name, t in times.items()}


def installed(distribution):
    try:
        return importlib.metadata.distribution(distribution)
    except importlib.metadata.PackageNotFoundError:
        return None


def sizes(library):
    """Bytes of the wheels this machine downloads, and of the files they install."""
    wheel_total, installed_total, note = 0, 0, ""
    for name in LIBRARIES[library]:
        built = sorted((ROOT / "dist").glob(f"{name}-*.whl"), key=lambda p: p.stat().st_mtime)
        if library == "platelet" and built:
            wheel_total += built[-1].stat().st_size
            contents = zipfile.ZipFile(built[-1]).infolist()
            installed_total += sum(f.file_size for f in contents)
            if not any("_engine" in f.filename for f in contents):
                note = f" (meaningless: {built[-1].name} has no engine in it)"
        elif dist := installed(name):
            files = (dist.locate_file(f) for f in dist.files or [])
            installed_total += sum(f.stat().st_size for f in files if f.exists() and f.suffix != ".pyc")
            size = pypi_wheel_size(name, dist.version)
            wheel_total = wheel_total + size if size and wheel_total is not None else None
    return {"wheel": wheel_total, "installed": installed_total, "note": note}


def megabytes(size):
    return "unknown (PyPI not reachable)" if size is None else f"{size / 1e6:.3f} MB"


def pypi_wheel_size(name, version):
    from packaging.tags import sys_tags
    from packaging.utils import parse_wheel_filename

    # curl, because a Python that has no CA certificates can't open an https URL.
    curl = subprocess.run(["curl", "-fsS", "--max-time", "10", f"https://pypi.org/pypi/{name}/{version}/json"], capture_output=True)
    if curl.returncode:
        return None
    wheels = {u["filename"]: u["size"] for u in json.loads(curl.stdout)["urls"] if u["packagetype"] == "bdist_wheel"}
    for tag in sys_tags():  # best match first, as pip picks
        for filename, size in wheels.items():
            if tag in parse_wheel_filename(filename)[3]:
                return size


def platelet_version():
    """None if platelet's engine isn't built."""
    from harness import import_platelet, missing_feature

    try:
        return import_platelet().__version__
    except ImportError as e:
        if missing_feature(e):
            return None
        raise


def machine():
    import polars
    import psutil
    import pyarrow
    from cases import PARQUET, ROW_GROUP, SEED
    chip = platform.processor()
    if sys.platform == "darwin":
        chip = subprocess.check_output(["sysctl", "-n", "machdep.cpu.brand_string"], text=True).strip()
    return {
        "date": datetime.datetime.now().astimezone().isoformat(timespec="seconds"),
        "machine": f"{chip}, {os.cpu_count()} cores, {psutil.virtual_memory().total / 2**30:.0f} GB",
        "os": platform.platform(), "load": f"{os.getloadavg()[0]:.1f}", "python": platform.python_version(),
        "polars": polars.__version__, "platelet": platelet_version() or "not available", "pyarrow": pyarrow.__version__,
        "input": f"pyarrow {json.dumps(PARQUET)}, row groups of {ROW_GROUP:,}, seed {SEED}",
    }


# --- Output ----------------------------------------------------------------------------------------


def ratio(out):
    """Of the two warm medians, the larger to the smaller, and which way it goes."""
    polars, platelet = out["polars"]["median"], out["platelet"]["median"]
    return f"{polars / platelet:.2f}x faster" if platelet <= polars else f"{platelet / polars:.2f}x SLOWER"


def print_case(name, out):
    from cases import CASES

    cells = []
    for library in LIBRARIES:
        r = out[library]
        if "missing" in r:
            cells.append(f"{library:9} not available ({r['missing']})")
        elif out["parity"]:
            cells.append(f"{library:9} FAIL")
        else:
            ms = {k: v * 1000 for k, v in r.items() if k in ("first", "median", "min", "max", "to_arrow_median")}
            versus = f" {ratio(out):>13}" if library == "platelet" else ""
            grew = "" if r["peak_rss"] > r["loaded_rss"] else " (reached while loading)"
            cells.append(f"{library:9} {ms['first']:8.1f} {ms['median']:8.1f} {ms['min']:8.1f} {ms['max']:8.1f} "
                         f"{ms['to_arrow_median']:8.1f} {r['peak_rss'] / 2**20:8.0f} {r['loaded_rss'] / 2**20:8.0f}{versus}{grew}")
    for i, cell in enumerate(cells):
        print(f"{name if i == 0 else '':12} {cell}")
    notes = [CASES[name].about]
    if out["polars"].get("fallback"):
        notes.append(f"Polars leaves its streaming engine here ({', '.join(out['polars']['fallback'])})")
    if out["parity"]:
        notes.append(f"FAIL: {out['parity']}")
    elif "missing" in out["platelet"]:
        notes.append("checked against Polars' in-memory engine")
    print(f"{'':12} {'; '.join(notes)}", flush=True)


def main():
    from cases import CASES

    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--cases", default=",".join(CASES), help="comma-separated; also: import, size (default: all)")
    parser.add_argument("--rows", type=int, default=10_000_000)
    parser.add_argument("--threads", default=str(os.cpu_count()), help="one table per count, as in 10,1 (default: all cores)")
    parser.add_argument("--rounds", type=int, default=3, help="fresh processes per library and case (default 3)")
    parser.add_argument("--runs", type=int, default=6, help="runs per process; the first is reported apart (default 6)")
    parser.add_argument("--json", type=Path, metavar="OUT")
    parser.add_argument("--prepare", action="store_true", help="only write the input files")
    args = parser.parse_args()

    names = args.cases.split(",") + (["import", "size"] if args.cases == parser.get_default("cases") else [])
    if unknown := set(names) - set(CASES) - {"import", "size"}:
        parser.error(f"no such case: {', '.join(sorted(unknown))}")
    if args.prepare:
        from cases import ensure

        for name in names:
            for table in CASES[name].inputs if name in CASES else ():
                ensure(table, args.rows)
        return

    report = {"environment": machine(), "rows": args.rows, "tables": {}}
    print("\n".join(f"{k:9} {v}" for k, v in report["environment"].items()))
    failed = False
    for threads in map(int, args.threads.split(",")):
        table = report["tables"][threads] = {}
        if not set(names) & set(CASES):
            continue
        print(f"\n{args.rows:,} rows, {threads} thread{'s' * (threads != 1)}. Milliseconds: the first run in each of {args.rounds} processes, then "
              f"median, min and max of the {(args.runs - 1) * args.rounds} warm runs,\nand the warm median including export to pyarrow. Peak RSS in MiB, and its value before the first run.\n"
              "The last column compares platelet's warm median with Polars'.\n")
        print(f"{'case':12} {'library':9} {'first':>8} {'median':>8} {'min':>8} {'max':>8} {'to arrow':>8} {'peak':>8} {'before':>8} {'platelet is':>13}")
        for name in names:
            if name in CASES:
                table[name] = measure(name, args.rows, threads, args.rounds, args.runs)
                print_case(name, table[name])
                failed |= bool(table[name]["parity"])
    if "import" in names:
        report["import_ms"] = times = import_times()
        bare = times["python"]["median"]
        print(f"\nImport, fresh process with a warm file cache, median of 15: bare Python {bare:.1f} ms")
        for library in [name for name in LIBRARIES if name in times]:
            print(f"  {library:9} {times[library]['median']:.1f} ms, {times[library]['median'] - bare:.1f} ms net")
    if "size" in names:
        report["bytes"] = {library: sizes(library) for library in LIBRARIES}
        print("\nSize, all required wheels:")
        for library, size in report["bytes"].items():
            print(f"  {library:9} wheel {megabytes(size['wheel'])}, installed {megabytes(size['installed'])}{size['note']}")
    if args.json:
        args.json.write_text(json.dumps(report, indent=2) + "\n")
    sys.exit(failed)


if __name__ == "__main__":
    if sys.argv[1:2] == ["--worker"]:
        worker(sys.argv[2], sys.argv[3], int(sys.argv[4]))
    else:
        main()
