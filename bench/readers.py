"""Time and memory of reading NDJSON, JSON and files whose columns differ, against Polars' streaming engine and DuckDB.

    lockf -k .cache/bench.lock .venv/bin/python bench/readers.py [--rounds N] [--runs N] [--only "ndjson: group by;.."] [--json OUT]

The files are generated once, about 1.3 GB. Each library gets a fresh process per query and round, in turns, and the first run of a process isn't counted, so
the files come from the cache of the system. Memory is the most that the process ever held. Before a query is timed, all results are compared.

Every library gets the spelling that suits it best. Polars and DuckDB are told that the times in the JSON files are text, as platelet reads them, which spares DuckDB the
parsing; DuckDB is given all JSON types, and so has nothing to infer. Polars' `read_json` isn't lazy and reads all columns. Files that differ go through its `concat` with
`how="diagonal_relaxed"`, since a scan of them all takes the columns of the first one.
"""

import argparse
import json
import random
import resource
import statistics
import subprocess
import sys
import time

from common import ROOT, library

DATA = ROOT / ".cache" / "data" / "readers"
ROWS, FILES = 3_000_000, 200
TYPES = {"id": "BIGINT", "user": "BIGINT", "kind": "VARCHAR", "price": "DOUBLE", "quantity": "BIGINT", "paid": "BOOLEAN", "note": "VARCHAR", "at": "VARCHAR"}
EVENTS, ARRAY, NESTED, LOGS = (str(DATA / name) for name in ("events.ndjson", "events.json", "nested.ndjson", "logs/*.ndjson"))
PARQUET, SAME, CSV = (str(DATA / name) for name in ("parts/*.parquet", "same/*.parquet", "csv/*.csv"))


def make():
    if DATA.exists():
        return
    import polars as pl

    unfinished = DATA.with_name("readers.unfinished")
    for folder in ("logs", "parts", "same", "csv"):
        (unfinished / folder).mkdir(parents=True, exist_ok=True)
    rng = random.Random(1)
    texts = ["", "left at the door", 'said "call me"', "zweite Etage, rechts\nbitte klingeln", "東京都千代田区", None] + ["x" * rng.randrange(5, 60) for _ in range(500)]
    i = pl.int_range(ROWS, eager=True).alias("id")
    f = pl.DataFrame({"id": i}).with_columns(
        user=pl.col("id").hash(1) % 100_000, kind=pl.lit(pl.Series(["view", "click", "cart", "order", "refund"])).gather(pl.col("id").hash(2) % 5),
        price=(pl.col("id").hash(3) % 100_000) / 100, quantity=(pl.col("id").hash(4) % 20).cast(pl.Int64), paid=pl.col("id").hash(5) % 3 == 0,
        note=pl.lit(pl.Series(texts)).gather(pl.col("id").hash(6) % len(texts)),
        at=(pl.datetime(2026, 1, 1) + pl.duration(seconds=pl.col("id"))).dt.strftime("%Y-%m-%dT%H:%M:%SZ"),
    ).with_columns(pl.col("user").cast(pl.Int64))
    f.write_ndjson(unfinished / "events.ndjson")
    f.head(ROWS // 3).write_json(unfinished / "events.json")
    f.head(ROWS // 3).with_columns(
        device=pl.struct(os=pl.col("kind"), version=pl.concat_list("quantity", "user")), tags=pl.concat_list("kind", "note")).write_ndjson(unfinished / "nested.ndjson")
    # Three versions of the files: whole, without a column, and with a column of another type.
    size = ROWS // FILES
    for k in range(FILES):
        part = f.slice(k * size, size)
        part.write_parquet(unfinished / "same" / f"{k:03}.parquet")
        part = [part, part.drop("note"), part.with_columns(pl.col("price").cast(pl.Int64))][k % 3]
        part.write_parquet(unfinished / "parts" / f"{k:03}.parquet")
        part.write_ndjson(unfinished / "logs" / f"{k:03}.ndjson")
        part.write_csv(unfinished / "csv" / f"{k:03}.csv")
    unfinished.rename(DATA)


def queries(name):
    """{query: a function that runs it}"""
    if name == "duckdb":
        return duckdb_queries()
    pl = library("now" if name == "platelet" else name)
    end = {} if name == "platelet" else {"engine": "streaming"}
    if name == "platelet":
        ndjson = pl.scan_ndjson
        array = pl.scan_json
        union = lambda scan, path: scan(path, union_by_name=True)  # noqa: E731
        logs = lambda: pl.scan_ndjson(LOGS)  # noqa: E731
    else:
        from glob import glob

        ndjson = pl.scan_ndjson
        array = lambda path: pl.read_json(path).lazy()  # noqa: E731
        union = lambda scan, path: pl.concat([scan(p) for p in sorted(glob(path))], how="diagonal_relaxed")  # noqa: E731
        logs = lambda: union(pl.scan_ndjson, LOGS)  # noqa: E731
    group = lambda f: f.filter(pl.col("quantity") > 2).group_by("kind").agg(pl.col("price").sum(), pl.len().alias("n")).sort("kind")  # noqa: E731
    noted = lambda f: f.group_by("kind").agg(pl.col("price").sum(), pl.col("note").count(), pl.col("id").max()).sort("kind")  # noqa: E731
    plans = {
        "ndjson: group by": lambda: group(ndjson(EVENTS)),
        "ndjson: all columns": lambda: ndjson(EVENTS),
        "ndjson: filter for few rows": lambda: ndjson(EVENTS).filter(pl.col("user") == 77).select("id", "note", "at"),
        "ndjson: group by, nested columns beside": lambda: group(ndjson(NESTED)),
        "json: group by": lambda: group(array(ARRAY)),
        "json: all columns": lambda: array(ARRAY),
        "200 files that differ: ndjson": lambda: noted(logs()),
        "200 files that differ: Parquet": lambda: noted(union(pl.scan_parquet, PARQUET)),
        "200 files that differ: CSV": lambda: noted(union(pl.scan_csv, CSV)),
        "200 alike files: Parquet": lambda: noted(pl.scan_parquet(SAME)),
    }
    return {query: (lambda plan=plan: plan().collect(**end)) for query, plan in plans.items()}


def duckdb_queries():
    import duckdb

    lines = lambda path, form="newline_delimited": f"read_json('{path}', format='{form}', columns={TYPES})"  # noqa: E731
    group = "select kind, sum(price) price, count(*) n from {} where quantity > 2 group by kind order by kind"
    noted = "select kind, sum(price) price, count(note) note, max(id) id from {} group by kind order by kind"
    texts = {
        "ndjson: group by": group.format(lines(EVENTS)),
        "ndjson: all columns": f"from {lines(EVENTS)}",
        "ndjson: filter for few rows": f"select id, note, \"at\" from {lines(EVENTS)} where user = 77",
        "ndjson: group by, nested columns beside": group.format(lines(NESTED)),
        "json: group by": group.format(lines(ARRAY, "array")),
        "json: all columns": f"from {lines(ARRAY, 'array')}",
        "200 files that differ: ndjson": noted.format(lines(LOGS)),
        "200 files that differ: Parquet": noted.format(f"read_parquet('{PARQUET}', union_by_name=true)"),
        "200 files that differ: CSV": noted.format(f"read_csv('{CSV}', union_by_name=true, allow_quoted_nulls=false)"),
        "200 alike files: Parquet": noted.format(f"read_parquet('{SAME}')"),
    }
    return {query: (lambda text=text: duckdb.sql(text).to_arrow_table()) for query, text in texts.items()}


def serve(name, query, runs):
    run, times = queries(name)[query], []
    for _ in range(runs + 1):
        start = time.perf_counter()
        run()
        times.append((time.perf_counter() - start) * 1000)
    peak = resource.getrusage(resource.RUSAGE_SELF).ru_maxrss / (1 << 20 if sys.platform == "darwin" else 1 << 10)
    print(json.dumps([times[1:], peak]))


def check(query):
    """Refuses to time a query whose results differ. Reads whole files, so it runs in a process of its own."""
    sys.path.insert(0, str(ROOT / "tests"))
    from compare import compare, to_table

    want = to_table(queries("polars")[query]())
    # DuckDB promises no order, and sums floats in the order in which its threads meet them.
    how = {"approx": {"price": 1e-9} if "price" in want.column_names else {}, "sort_by": ["kind" if want.num_rows == 5 else "id"]}
    for name in ("platelet", "duckdb"):
        compare(want, to_table(queries(name)[query]()).cast(want.schema), **how)


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--rounds", type=int, default=3)
    parser.add_argument("--runs", type=int, default=3)
    parser.add_argument("--only")
    parser.add_argument("--json")
    parser.add_argument("--serve", nargs=2)
    parser.add_argument("--check")
    args = parser.parse_args()
    if args.serve:
        return serve(*args.serve, args.runs)
    if args.check:
        return check(args.check)
    make()
    names, results = ("platelet", "polars", "duckdb"), {}
    print("| | Polars | DuckDB | Platelet | vs. Polars | vs. DuckDB | Polars, peak | DuckDB, peak | Platelet, peak |\n|---|" + "--:|" * 8)
    for query in args.only.split(";") if args.only else queries("platelet"):
        subprocess.run([sys.executable, __file__, "--check", query], check=True)
        times, peaks = {n: [] for n in names}, {n: 0 for n in names}
        for i in range(args.rounds):
            for name in (*names[i % 3:], *names[:i % 3]):
                command = [sys.executable, __file__, "--serve", name, query, "--runs", str(args.runs)]
                some, peak = json.loads(subprocess.run(command, check=True, capture_output=True, text=True).stdout)
                times[name] += some
                peaks[name] = max(peaks[name], peak)
        a, b, c = (statistics.median(times[n]) for n in names)
        results[query] = {n: {"ms": times[n], "peak": peaks[n]} for n in names}
        print(f"| {query} | {b:.1f} ms | {c:.1f} ms | {a:.1f} ms | {b / a:.2f}x | {c / a:.2f}x | " + " | ".join(f"{peaks[n]:,.0f} MiB" for n in ("polars", "duckdb", "platelet")) + " |", flush=True)
    if args.json:
        with open(args.json, "w") as out:
            json.dump(results, out, indent=1)


if __name__ == "__main__":
    main()
