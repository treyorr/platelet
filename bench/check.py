"""What data contracts cost: the same work with rules and without, in turns, on lineitem of PDS-H.

    lockf -k .cache/bench.lock .venv/bin/python bench/check.py [--sf 1] [--runs N] [--only csv] [--dir DIR]

The contract declares all 16 columns, none of which may hold nulls, and has four rules that compare numbers, dates and text. About 4% of the rows break one, or with `few` next to none. "filter" keeps
the good rows by the four conditions and forgets the others, which is what a contract is measured against: it reads the same columns, evaluates the same rules and writes nearly the same
file. "audit" counts the rows by their reasons. "nullable" is the same without the declarations about nulls. Files are on disk, not synced. Each number is the median of the runs after the first, all in one process.
"""

import argparse
import os
import statistics
import sys
import tempfile
import time

from common import ROOT, module

sys.path.insert(0, str(ROOT / "src"))


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--sf", type=float, default=1.0)
    parser.add_argument("--runs", type=int, default=5)
    parser.add_argument("--only", default="", help="kinds of work whose names contain this")
    parser.add_argument("--dir", default=ROOT / ".cache", help="where files are written; a RAM disk keeps the disk out of the times")
    args = parser.parse_args()
    import platelet as pl

    path = module("pdsh").ensure(args.sf) / "lineitem.parquet"
    scan = lambda: pl.scan_parquet(path)  # noqa: E731
    some = lambda: scan().select("l_quantity", "l_extendedprice", "l_receiptdate", "l_shipdate", "l_shipmode")  # noqa: E731
    c = pl.col
    rules = {
        "some": {"quantity": c("l_quantity") > 2, "price": c("l_extendedprice") > 0,
                 "dates": c("l_receiptdate") > c("l_shipdate"), "mode": c("l_shipmode").is_in(["AIR", "FOB", "MAIL", "RAIL", "REG AIR", "SHIP", "TRUCK"])},
        "few": {"quantity": c("l_quantity") > 0, "price": c("l_extendedprice") > 901, "dates": c("l_receiptdate") > c("l_shipdate"),
                "mode": c("l_shipmode").is_in(["AIR", "FOB", "MAIL", "RAIL", "REG AIR", "SHIP", "TRUCK"])},
    }
    with tempfile.TemporaryDirectory(dir=args.dir) as d:
        a, b = os.path.join(d, "a"), os.path.join(d, "b")
        for name, r in rules.items():
            values, types = list(r.values()), scan().schema
            full = pl.Contract(types, errors=r)
            free = pl.Contract({n: t.nullable() for n, t in types.items()}, errors=r)
            five = pl.Contract({n: types[n] for n in some().columns}, errors=r)
            audit = lambda c: scan().check(c).group_by("_errors", "_warnings").len().collect()  # noqa: E731
            into = lambda f, c, end: f.split(c, good=a + end, rejected=b + end)  # noqa: E731
            counts = scan().split(full).counts
            print(f"{name}: {counts['rows']:,} rows, {counts['rejected']:,} rejected")
            work = {
                "read": {"collect": lambda: scan().collect(), "filter": lambda: scan().filter(values).collect(), "check": lambda: scan().check(full).collect(),
                         "split": lambda: scan().split(full), "nullable": lambda: scan().split(free)},
                "count": {"filter": lambda: scan().filter(values).select(pl.len()).collect(), "audit": lambda: audit(full), "nullable": lambda: audit(free)},
                "parquet": {"copy": lambda: scan().sink_parquet(a), "filter": lambda: scan().filter(values).sink_parquet(a), "split": lambda: into(scan(), full, ".parquet")},
                "csv": {"copy": lambda: some().sink_csv(a), "filter": lambda: some().filter(values).sink_csv(a), "split": lambda: into(some(), five, ".csv")},
            }
            for kind, cases in work.items():
                if args.only not in kind:
                    continue
                times = {n: [] for n in cases}
                for _ in range(args.runs + 1):
                    for n, run in cases.items():
                        start = time.perf_counter()
                        run()
                        times[n].append(time.perf_counter() - start)
                middle = {n: statistics.median(t[1:]) * 1000 for n, t in times.items()}
                print(f"  {kind:8}" + "".join(f"  {n} {t:.1f} ms" + (f" ({t / middle['filter']:.2f})" if n != "filter" else "") for n, t in middle.items()), flush=True)


if __name__ == "__main__":
    main()
