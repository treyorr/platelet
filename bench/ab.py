"""Compare two builds of platelet with each other, to judge a change to the engine.

    .venv/bin/python bench/ab.py snap before          # keeps the build that is in src/platelet
    .venv/bin/python build_engine.py
    lockf -k .cache/bench.lock .venv/bin/python bench/ab.py run before [now] [--sf 1] [--only q5,q7] [--rounds N] [--runs N]

`now` is src/platelet, and any other name one that was kept in .cache/engines. The queries are those of PDS-H at one scale factor (bench/pdsh.py),
or with --core those of bench/cases.py. In each round each build gets a fresh process, in turns, one at a time. The first run of a process isn't
counted. This compares times only: bench/pdsh.py --check-only and the test suite compare results.
"""

import argparse
import importlib.util
import json
import os
import shutil
import statistics
import subprocess
import sys
import time
from pathlib import Path

ROOT = Path(__file__).parent.parent
KEPT = ROOT / ".cache" / "engines"


def module(name):
    spec = importlib.util.spec_from_file_location(f"bench_{name}", ROOT / "bench" / f"{name}.py")
    found = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(found)
    return found


def serve(build, query, scale, runs):
    sys.path.insert(0, str(ROOT / "src" if build == "now" else KEPT / build))
    pdsh = module("pdsh")
    import platelet

    if scale:
        q = pdsh.queries(platelet, float(scale))[query]
    else:
        from cases import CASES, ensure

        case = CASES[query]
        paths = {name: ensure(name, 10_000_000) for name in case.inputs}
        inputs = paths if case.files else {name: pdsh.run.load(platelet, path, False) for name, path in paths.items()}
        q = lambda: case.query(platelet, inputs)  # noqa: E731
    times = []
    for _ in range(runs + 1):
        start = time.perf_counter()
        result = q().collect()
        times.append(time.perf_counter() - start)
        del result
    print(json.dumps({"times": times[1:], "peak": pdsh.run.peak_rss()}))


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("what", choices=["snap", "run"])
    parser.add_argument("builds", nargs="+")
    parser.add_argument("--sf", default="1")
    parser.add_argument("--core", action="store_true")
    parser.add_argument("--only")
    parser.add_argument("--rounds", type=int, default=3)
    parser.add_argument("--runs", type=int, default=5)
    args = parser.parse_args()
    if args.what == "snap":
        shutil.rmtree(KEPT / args.builds[0], ignore_errors=True)
        shutil.copytree(ROOT / "src" / "platelet", KEPT / args.builds[0] / "platelet", ignore=shutil.ignore_patterns("__pycache__"))
        return
    builds = (args.builds + ["now"])[:2]
    sys.path[:0] = [str(ROOT / "bench"), str(ROOT / "tests")]
    from cases import CASES

    names = args.only.split(",") if args.only else list(CASES) if args.core else [f"q{i}" for i in range(1, 23)]
    print(f"{'':12} {builds[0]:>10} {builds[1]:>10}  ratio  of best    MiB    MiB  ratio")
    ratios, bests, peaks, totals = [], [], [], [0.0, 0.0]
    for name in names:
        done = {build: [] for build in builds}
        for i in range(args.rounds):
            for build in builds[::1 if i % 2 == 0 else -1]:
                out = subprocess.run([sys.executable, __file__, "--worker", build, name, "" if args.core else args.sf, str(args.runs)],
                                     capture_output=True, text=True, env={**os.environ, "PYTHONDONTWRITEBYTECODE": "1"})
                if out.returncode:
                    sys.exit(f"{name} on {build}: {out.stderr[-2000:]}")
                done[build].append(json.loads(out.stdout))
        a, b = ([t for d in done[build] for t in d["times"]] for build in builds)
        x, y = (statistics.median(d["peak"] for d in done[build]) / 2**20 for build in builds)
        ratios.append(statistics.median(b) / statistics.median(a))
        bests.append(min(b) / min(a))
        peaks.append(y / x)
        totals = [totals[0] + statistics.median(a), totals[1] + statistics.median(b)]
        print(f"{name:12} {statistics.median(a) * 1000:7.1f} ms {statistics.median(b) * 1000:7.1f} ms  {ratios[-1]:5.3f}  {bests[-1]:7.3f} {x:6.0f} {y:6.0f}  {peaks[-1]:5.2f}", flush=True)
    print(f"{'all':12} {totals[0] * 1000:7.1f} ms {totals[1] * 1000:7.1f} ms  {statistics.geometric_mean(ratios):5.3f}  {statistics.geometric_mean(bests):7.3f} "
          f"{'':13}  {statistics.geometric_mean(peaks):5.2f}")


if __name__ == "__main__":
    if sys.argv[1:2] == ["--worker"]:
        serve(sys.argv[2], sys.argv[3], sys.argv[4], int(sys.argv[5]))
    else:
        main()
