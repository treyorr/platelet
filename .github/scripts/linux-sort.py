"""Sort 60 million rows under a 1 GB cap: python .github/scripts/linux-sort.py --prepare|--sort|--check DIR

--prepare writes a Parquet file of 60 million rows and four columns, a third of it text.
--sort reads it, sorts by the text, and writes the result. A container of 1 GB has to survive this.
--check confirms the output has every row, in order.
"""

import argparse
import os
import time
from pathlib import Path

ROWS = 60_000_000
LIMIT = 1 << 30


def src(folder: Path) -> Path:
    return folder / "rows.parquet"


def dst(folder: Path) -> Path:
    return folder / "sorted.parquet"


def cgroup_limit() -> int | None:
    for path in (Path("/sys/fs/cgroup/memory.max"), Path("/sys/fs/cgroup/memory/memory.limit_in_bytes")):
        if path.exists():
            text = path.read_text().strip()
            if text not in ("max", ""):
                value = int(text)
                if value < (1 << 60):
                    return value
    return None


def prepare(folder: Path):
    import numpy as np
    import pyarrow as pa
    import pyarrow.compute as pc
    import pyarrow.parquet as pq

    folder.mkdir(parents=True, exist_ok=True)
    rng = np.random.default_rng(60)
    # One Arrow string array of 60 million names is past the 32-bit offset limit.
    perm, chunk, writer = rng.permutation(ROWS), 1_000_000, None
    try:
        for start in range(0, ROWS, chunk):
            stop = min(start + chunk, ROWS)
            names = pc.utf8_replace_slice(
                pc.utf8_lpad(pc.cast(pa.array(perm[start:stop]), pa.string()), 9, "0"), 0, 0, "Customer#"
            )
            table = pa.table({
                "id": np.arange(start, stop, dtype=np.int64),
                "k": rng.integers(0, 2**31, stop - start, dtype=np.int32),
                "x": rng.random(stop - start),
                "name": names,
            })
            if writer is None:
                writer = pq.ParquetWriter(src(folder), table.schema, compression="zstd")
            writer.write_table(table)
    finally:
        if writer is not None:
            writer.close()
    path = src(folder)
    print(f"wrote {path} ({path.stat().st_size / (1 << 20):.0f} MiB)", flush=True)


def sort(folder: Path):
    limit = cgroup_limit()
    print(f"memory.max={limit} MemAvailable={available()}", flush=True)
    if limit is None or limit > LIMIT + (64 << 20):
        raise SystemExit(f"this process may use {limit} bytes, not 1 GB: the container did not take")

    import platelet as pl

    start = time.monotonic()
    pl.scan_parquet(src(folder)).select("id", "k", "x", "name").sort("name").write_parquet(dst(folder))
    elapsed = time.monotonic() - start
    print(f"sorted in {elapsed:.1f} s -> {dst(folder)} ({dst(folder).stat().st_size / (1 << 20):.0f} MiB)", flush=True)
    peak = Path("/sys/fs/cgroup/memory.peak")
    if peak.exists():
        print(f"cgroup peak {int(peak.read_text()) / (1 << 20):.0f} MiB", flush=True)


def available() -> str:
    for line in Path("/proc/meminfo").read_text().splitlines():
        if line.startswith("MemAvailable:"):
            return line.split()[1] + " kB"
    return "?"


def check(folder: Path):
    import pyarrow.compute as pc
    import pyarrow.parquet as pq

    rows = pq.ParquetFile(dst(folder))
    n, last, total = 0, None, 0
    for batch in rows.iter_batches(columns=["id", "name"], batch_size=1_000_000):
        name, ident = batch.column("name"), batch.column("id")
        ordered = pc.sort_indices(name)
        if not pc.all(pc.equal(ordered, pa_range(len(name)))).as_py():
            raise SystemExit("a batch is not sorted")
        low, high = pc.min(name).as_py(), pc.max(name).as_py()
        if last is not None and low < last:
            raise SystemExit("batches overlap in the wrong order")
        last = high
        n += len(name)
        total += pc.sum(ident).as_py()
    expect = ROWS * (ROWS - 1) // 2
    if n != ROWS or total != expect:
        raise SystemExit(f"{n} rows, id sum {total}, expected {ROWS} and {expect}")
    print(f"{n} rows, sorted, ids sum to {total}", flush=True)


def pa_range(n):
    import pyarrow as pa

    return pa.array(range(n))


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("folder", type=Path)
    which = parser.add_mutually_exclusive_group(required=True)
    which.add_argument("--prepare", action="store_true")
    which.add_argument("--sort", action="store_true")
    which.add_argument("--check", action="store_true")
    args = parser.parse_args()
    folder = args.folder.resolve()
    if args.prepare:
        prepare(folder)
    elif args.sort:
        os.environ.setdefault("PYTHONPATH", str(Path(__file__).resolve().parents[2] / "src"))
        sort(folder)
    else:
        check(folder)


if __name__ == "__main__":
    main()
