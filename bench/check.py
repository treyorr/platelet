"""What data contracts cost: the same work with rules and without, in turns, on lineitem of PDS-H.

    lockf -k .cache/bench.lock .venv/bin/python bench/check.py [--sf 1] [--runs N] [--only split]

The four rules are errors and compare numbers, dates and text. About 4% of the rows break one, or with `few` next to none. "filter" keeps the good rows by the same conditions and forgets
the others, which is what a contract is measured against: it reads the same columns, evaluates the same expressions and writes nearly the same file. Files are
on disk, not synced. Each number is the median of the runs after the first, all in one process.
"""

import argparse
import os
import statistics
import sys
import tempfile
import time

from ab import ROOT, module

sys.path.insert(0, str(ROOT / "src"))


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--sf", type=float, default=1.0)
    parser.add_argument("--runs", type=int, default=5)
    parser.add_argument("--only", default="", help="kinds of work whose names contain this")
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
    with tempfile.TemporaryDirectory(dir=ROOT / ".cache") as d:
        a, b = os.path.join(d, "a"), os.path.join(d, "b")
        for name, r in rules.items():
            values = list(r.values())
            counts = scan().check(r).summary()
            print(f"{name}: {counts['rows']:,} rows, {counts['failed']:,} rejected")
            work = {
                "read": {"collect": lambda: scan().collect(), "filter": lambda: scan().filter(values).collect(), "annotate": lambda: scan().check(r).annotate().collect(),
                         "split": lambda: scan().check(r).split()},
                "count": {"filter": lambda: scan().filter(values).select(pl.len()).collect(), "summary": lambda: scan().check(r).summary()},
                "parquet": {"copy": lambda: scan().sink_parquet(a), "filter": lambda: scan().filter(values).sink_parquet(a), "check": lambda: scan().check(r).sink_parquet(a, b)},
                "csv": {"copy": lambda: some().sink_csv(a), "filter": lambda: some().filter(values).sink_csv(a), "check": lambda: some().check(r).sink_csv(a, b)},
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
