"""Everyday operators on a frame in memory, one at a time, on Polars and on platelet.

    lockf -k .cache/bench.lock .venv/bin/python bench/operators.py [--rows 20000000] [--rounds 3] [--runs 5] [--only TEXT] [--json OUT]

bench/run.py measures whole queries, whose time is mostly that of a few operators. This finds the operators that are slow by themselves. Each round starts a process for each
library, in turns, one at a time and with all threads. Before anything is timed, the results of both are compared on fewer rows.
"""

import argparse
import json
import statistics
import subprocess
import sys
import time
from pathlib import Path

import numpy as np

ROOT = Path(__file__).parent.parent
sys.path.insert(0, str(ROOT / "tests"))
CHECKED = 300_000


def frame(pl, n):
    rng = np.random.default_rng(1)
    texts = np.array(["ab", "cde", "fgh", "xyzabc"])
    f = pl.DataFrame({
        "i": rng.integers(-(2**31), 2**31, n), "f": rng.random(n), "few": rng.integers(0, 5, n), "k": rng.integers(0, 1000, n), "many": rng.integers(0, max(n // 20, 1), n),
        "up": np.arange(n), "s": texts[rng.integers(0, 4, n)].tolist(),
    })
    f = f.with_columns(pl.when(pl.col("k") > 100).then(pl.col("i")).alias("n"))
    return (f.rechunk() if pl.__name__ == "polars" else f).lazy()


def cases(pl, t):
    i, f, n, s, c = pl.col("i"), pl.col("f"), pl.col("n"), pl.col("s"), pl.col
    out = {}
    # Aggregates of all rows and of groups. first, last and the order of groups follow the rows.
    for name in "sum", "mean", "min", "max", "std", "first", "last", "median", "n_unique":
        for column in "i", "n", "f":
            out[f"{name} of {'integers' if column == 'i' else 'integers with nulls' if column == 'n' else 'floats'}"] = t.select(getattr(c(column), name)().alias("x"))
    for name in "min", "first", "n_unique":
        out[f"{name} of texts"] = t.select(getattr(s, name)().alias("x"))
    for key, groups in ("few", "5 groups"), ("k", "1,000 groups"), ("many", "n / 20 groups"):
        for name in "sum", "max", "std", "median", "n_unique":
            out[f"{name} of floats, {groups}"] = t.group_by(key, **({"maintain_order": True} if pl.__name__ == "polars" else {})).agg(getattr(f, name)().alias("x"))
    out |= {name: t.select(e.alias("x")) for name, e in {
        "i + 1": i + 1, "i * 2": i * 2, "i // 7": i // 7, "i % 7": i % 7, "i / 3": i / 3, "f * f": f * f, "f > 0.5": f > 0.5, "i == 3": i == 3, "is_null": n.is_null(), "fill_null": n.fill_null(0),
        "abs": i.abs(), "cast to Float64": i.cast(pl.Float64), "round(2)": f.round(2), "when": pl.when(f > 0.5).then(i).otherwise(0), "is_in 3 values": c("k").is_in([1, 5, 900]),
        "is_between": f.is_between(0.2, 0.4), "shift": i.shift(1), "diff": i.diff(), "cum_sum": i.cum_sum(), "rolling_mean(50)": f.rolling_mean(50), "rolling_max(50)": i.rolling_max(50),
        "rank": i.rank("ordinal"), "sum over 1,000 groups": f.sum().over("k"), "to_uppercase": s.str.to_uppercase(), "len_chars": s.str.len_chars(), "s + 'x'": s + "x",
        "starts_with": s.str.starts_with("a"), "contains": s.str.contains("ab", literal=True), "slice": s.str.slice(0, 2),
    }.items()}
    out |= {
        "filter to half": t.filter(f < 0.5).select("i", "f"), "filter to 1%": t.filter(f < 0.01).select("i", "f"),
        "sort integers": t.select("i").sort("i"), "sort floats": t.select("f").sort("f"), # Rows that tie have the same third column, since Polars doesn't keep their order.
        "sort by 2 keys, 3 columns": t.select("few", "i", (i + 1).alias("j")).sort("few", "i"),
        "sort, first 10": t.select("i", "f").sort("i").head(10), "sort, first 1,000": t.select("i", "f").sort("f", descending=True).head(1000),
        "newest 10 of a log": t.select("up", "f").sort("up", descending=True).head(10), "sort by 2 keys, first 10": t.select("few", "i").sort("few", "i").head(10),
        "unique": t.select("many").unique("many", keep="first", **({"maintain_order": True} if pl.__name__ == "polars" else {})),
    }
    return out


def library(name):
    if name == "platelet":
        from harness import import_platelet

        return import_platelet()
    import polars

    return polars


def collect(pl, query):
    return query.collect(engine="streaming") if pl.__name__ == "polars" else query.collect()


def check(only):
    """Names whose results agree. Rounding may differ in the last bits of sums."""
    from compare import Mismatch, compare, to_table

    both = {name: cases(library(name), frame(library(name), CHECKED)) for name in ("polars", "platelet")}
    good = []
    for name in both["polars"]:
        if only not in name:
            continue
        want, got = (to_table(collect(library(lib), both[lib][name])) for lib in ("polars", "platelet"))
        want = want.cast(got.schema) if want.schema.names == got.schema.names else want  # counts have other widths
        try:
            compare(want, got, approx={c.name: 1e-9 for c in got.schema if "double" in str(c.type)})
            good.append(name)
        except Mismatch as e:
            print(f"{name}: WRONG, {e}")
    return good


def serve(name, rows, runs, wanted):
    pl = library(name)
    queries = cases(pl, frame(pl, rows).collect().lazy())
    out = {}
    for case in wanted:
        collect(pl, queries[case])
        out[case] = []
        for _ in range(runs):
            start = time.perf_counter()
            result = collect(pl, queries[case])
            out[case].append(time.perf_counter() - start)
            del result
    print(json.dumps(out))


def main():
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--rows", type=int, default=20_000_000)
    parser.add_argument("--rounds", type=int, default=3)
    parser.add_argument("--runs", type=int, default=5)
    parser.add_argument("--only", default="")
    parser.add_argument("--json", type=Path)
    parser.add_argument("--serve", help=argparse.SUPPRESS)
    parser.add_argument("--wanted", help=argparse.SUPPRESS)
    args = parser.parse_args()
    if args.serve:
        return serve(args.serve, args.rows, args.runs, json.loads(args.wanted))
    names = check(args.only)
    times = {lib: {name: [] for name in names} for lib in ("polars", "platelet")}
    for r in range(args.rounds):
        for lib in ("polars", "platelet") if r % 2 == 0 else ("platelet", "polars"):
            done = subprocess.run([sys.executable, __file__, "--serve", lib, "--rows", str(args.rows), "--runs", str(args.runs), "--wanted", json.dumps(names)], check=True, stdout=subprocess.PIPE, text=True)
            for name, found in json.loads(done.stdout).items():
                times[lib][name] += found
    rows, ratios = {}, []
    print(f"| {args.rows:,} rows, ms | Polars | platelet | platelet / Polars |\n|---|--:|--:|--:|")
    for name in names:
        a, b = (statistics.median(times[lib][name]) * 1e3 for lib in ("polars", "platelet"))
        rows[name] = {"polars": a, "platelet": b}
        ratios.append(b / a)
        print(f"| {name} | {a:.1f} | {b:.1f} | {b / a:.2f} |")
    print(f"| **geomean** | | | **{statistics.geometric_mean(ratios):.2f}** |")
    if args.json:
        import polars

        args.json.write_text(json.dumps({"rows": args.rows, "rounds": args.rounds, "runs": args.runs, "polars": polars.__version__, "cases": rows}, indent=1) + "\n")


if __name__ == "__main__":
    main()
