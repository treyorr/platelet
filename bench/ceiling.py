"""How far platelet is from what the machine can do at all.

    lockf -k .cache/bench.lock .venv/bin/python bench/ceiling.py [--sf 10] [--only q1,q6] [--rows 50000000] [--runs 5] [--out DIR]

Other benchmarks compare with other libraries. This one compares with floors that no engine built on the same parts could beat:

- Queries of PDS-H: the time that libzstd needs on all threads for nothing but unpacking the column chunks that the query names, from memory, each thread into a
  buffer it keeps in cache. The query also reads the file, decodes pages, joins, groups and sorts. Below 1 platelet beats that floor, since its own decoder is faster
  or it skipped pages. `memory` is the same for reading the unpacked bytes once at full memory bandwidth, and `cores` is CPU time by elapsed time.
- Operators on a frame in memory: the bytes they read and write by the bandwidth that plain C reaches with as many threads.
- Copies of a Parquet file (with --out, best a RAM disk): unpacking its pages with libzstd, packing them with the C library of the codec, and writing files of the size
  that platelet wrote, one after the other on all threads.

It needs Clang, and libzstd and liblz4 where ctypes finds them or in Homebrew.
"""

import argparse
import concurrent.futures
import ctypes
import ctypes.util
import importlib.util
import os
import re
import resource
import statistics
import subprocess
import tempfile
import time
from pathlib import Path

import numpy as np
import pyarrow.parquet as pq

ROOT = Path(__file__).parent.parent
_spec = importlib.util.spec_from_file_location("bench_pdsh", ROOT / "bench" / "pdsh.py")
pdsh = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(pdsh)  # it puts tests/ on the path
THREADS = os.cpu_count()


# --- The machine -------------------------------------------------------------------------------------


def compiled(tmp):
    library = Path(tmp) / "ceiling.so"
    subprocess.run([os.environ.get("CC", "clang"), "-O3", "-mcpu=native" if os.uname().machine == "arm64" else "-march=native", "-shared", "-fPIC", "-pthread",
                    str(ROOT / "bench" / "ceiling.c"), "-o", str(library)], check=True)
    c = ctypes.CDLL(str(library))
    c.bandwidth.restype = c.codec.restype = ctypes.c_double
    return c


def shared(name):
    brewed = Path(f"/opt/homebrew/lib/lib{name}.dylib")
    found = str(brewed) if brewed.exists() else ctypes.util.find_library(name)
    if not found:
        raise SystemExit(f"lib{name} isn't installed")
    return ctypes.CDLL(found)


def functions(library, *names):
    return (ctypes.c_void_p * len(names))(*(ctypes.cast(getattr(library, name), ctypes.c_void_p).value for name in names))


def address(array):
    return ctypes.c_void_p(array.ctypes.data)


def bandwidth(c, runs):
    """Bytes per second that reading, copying and writing reach, with one thread and with all. A copy counts what it reads and what it writes."""
    n = 1 << 30
    a, b = np.ones(n, np.uint8), np.ones(n, np.uint8)
    out = {}
    for kind, name in enumerate(("read", "copy", "write")):
        for threads in (1, THREADS):
            best = min(c.bandwidth(kind, threads, address(a), address(b), ctypes.c_size_t(n)) for _ in range(runs))
            out[name, threads] = n * (2 if name == "copy" else 1) / best
    return out


# --- Pages of a Parquet file -------------------------------------------------------------------------


def varint(data, at):
    value = shift = 0
    while True:
        byte = data[at]
        value |= (byte & 127) << shift
        at, shift = at + 1, shift + 7
        if byte < 128:
            return value, at


def struct(data, at):
    """The integers and structs of a struct in Thrift's compact protocol, by field, and where it ends. That is all a page header needs."""
    out, field = {}, 0
    while head := data[at]:
        at, kind = at + 1, head & 15
        if head >> 4:
            field += head >> 4
        else:
            field, at = varint(data, at)
            field = field >> 1 ^ -(field & 1)
        if kind in (1, 2):
            out[field] = kind == 1
        elif kind == 3:
            at += 1
        elif kind in (4, 5, 6):
            value, at = varint(data, at)
            out[field] = value >> 1 ^ -(value & 1)
        elif kind == 8:
            size, at = varint(data, at)
            at += size
        elif kind == 12:
            out[field], at = struct(data, at)
        else:
            raise ValueError(f"field {field} has type {kind}")
    return out, at + 1


def pages(path, columns):
    """The packed pages of these columns, end to end, and arrays of where each begins, its size and its size unpacked."""
    meta = pq.read_metadata(path)
    parts, at, packed, unpacked, end = [], [], [], [], 0
    with open(path, "rb") as f:
        for g in range(meta.num_row_groups):
            group = meta.row_group(g)
            for i in range(group.num_columns):
                chunk = group.column(i)
                if columns is not None and chunk.path_in_schema not in columns:
                    continue
                if chunk.compression != "ZSTD":
                    raise SystemExit(f"{path} is packed with {chunk.compression}, not zstd")
                f.seek(chunk.dictionary_page_offset or chunk.data_page_offset)
                data = f.read(chunk.total_compressed_size)
                parts.append(data)
                p = 0
                while p < len(data):
                    header, body = struct(data, p)
                    levels = header.get(8, {})
                    plain = levels.get(5, 0) + levels.get(6, 0)  # version 2 leaves the levels unpacked
                    p = body + header[3]
                    if levels.get(7, True) and header[3] > plain:
                        at.append(end + body + plain)
                        packed.append(header[3] - plain)
                        unpacked.append(header[2] - plain)
                end += len(data)
    return (np.frombuffer(b"".join(parts), np.uint8), *(np.array(x, np.uint64) for x in (at, packed, unpacked)))


def unpacking(c, fns, found, runs, into=None, place=None):
    """Seconds that libzstd needs for these pages, and the bytes that come out."""
    data, at, packed, unpacked = found
    made, times = ctypes.c_uint64(), []
    for _ in range(runs):
        times.append(c.codec(0, THREADS, fns, address(data), address(into) if into is not None else None, address(at), address(packed), address(unpacked),
                             address(place) if place is not None else None, ctypes.c_size_t(len(at)), ctypes.byref(made)))
        if times[-1] < 0:
            raise SystemExit("libzstd refused a page")
    return statistics.median(times), made.value


# --- What platelet needs -----------------------------------------------------------------------------


def timed(call, runs):
    """The median of the warm runs in seconds, and the cores that they kept busy."""
    call()
    times, before, start = [], resource.getrusage(resource.RUSAGE_SELF), time.perf_counter()
    for _ in range(runs):
        t = time.perf_counter()
        call()
        times.append(time.perf_counter() - t)
    after, elapsed = resource.getrusage(resource.RUSAGE_SELF), time.perf_counter() - start
    return statistics.median(times), (after.ru_utime + after.ru_stime - before.ru_utime - before.ru_stime) / elapsed


def queries(c, fns, pl, sf, only, runs, read):
    print(f"\nPDS-H at SF {sf:g}, ms\n\n| | platelet | libzstd alone | platelet / libzstd | memory | platelet / memory | cores |\n|---|--:|--:|--:|--:|--:|--:|")
    known, ratios = {}, []
    for name, query in pdsh.queries(pl, sf).items():
        if only and name not in only:
            continue
        # A table that two scans read with the same columns is unpacked twice only if platelet does that too.
        scans = re.findall(r"scan_parquet (\S+): \d+ of \d+ columns \(([^)]*)\)", query().explain())
        floor = size = 0
        for path, columns in scans:
            key = path, columns
            if key not in known:
                known[key] = unpacking(c, fns, pages(path, set(columns.split(", "))), runs)
            floor, size = floor + known[key][0], size + known[key][1]
        took, cores = timed(lambda: query().collect(), runs)
        ratios.append((took / floor, took / (size / read)))
        print(f"| {name} | {took * 1e3:.1f} | {floor * 1e3:.1f} | {took / floor:.2f} | {size / read * 1e3:.1f} | {took * read / size:.1f} | {cores:.1f} |", flush=True)
    both = [statistics.geometric_mean(r) for r in zip(*ratios)]
    print(f"| **geomean** | | | **{both[0]:.2f}** | | **{both[1]:.1f}** | |")


def operators(pl, rows, runs, speed):
    rng = np.random.default_rng(1)
    f = pl.DataFrame({"a": rng.random(rows), "b": rng.random(rows), "i": rng.integers(0, 1 << 32, rows), "k": rng.integers(0, 1000, rows)}).lazy()
    a, b, i, k = (pl.col(x) for x in "abik")
    # What each reads and writes in bytes per row. A write also counts once: caches of this kind don't read a line that is written whole.
    cases = {
        "max of integers": (f.select(i.max()), 8, 0),
        "sum of integers": (f.select(i.sum()), 8, 0),
        "sum of floats": (f.select(a.sum()), 8, 0),
        "sum of a product": (f.select((a * b).sum()), 16, 0),
        "filter to 1%, sum": (f.filter(a < 0.01).select(b.sum()), 16, 0),
        "filter to half, sum": (f.filter(a < 0.5).select(b.sum()), 16, 0),
        "new column a + b": (f.select(a + b), 16, 8),
        "group by 1000 keys, sum": (f.group_by("k").agg(a.sum()), 16, 0),
    }
    print(f"\n{rows:,} rows in memory\n\n| | ms | GB/s | floor ms | platelet / floor | cores |\n|---|--:|--:|--:|--:|--:|")
    for name, (query, reads, writes) in cases.items():
        took, cores = timed(query.collect, runs)
        floor = rows * ((reads + writes) / speed["copy", THREADS] if writes else reads / speed["read", THREADS])
        print(f"| {name} | {took * 1e3:.1f} | {rows * (reads + writes) / took / 1e9:.1f} | {floor * 1e3:.1f} | {took / floor:.2f} | {cores:.1f} |", flush=True)


def written(folder, size, runs):
    """Seconds to write a new file of this size, by the number of threads that does it fastest."""
    block, path = bytes(1 << 20), Path(folder) / "ceiling.bin"
    best = float("inf")
    for threads in (1, 2, 4, THREADS):
        for _ in range(runs):
            path.unlink(missing_ok=True)
            start = time.perf_counter()
            fd = os.open(path, os.O_RDWR | os.O_CREAT)
            with concurrent.futures.ThreadPoolExecutor(threads) as pool:
                list(pool.map(lambda at: os.pwrite(fd, block, at), range(0, size, len(block))))
            os.close(fd)
            best = min(best, time.perf_counter() - start)
    path.unlink()
    return best


def copies(c, zstd, lz4, pl, folder, runs):
    path = pdsh.tables_of(1) / "lineitem.parquet"
    found = pages(path, None)
    place = np.concatenate(([0], np.cumsum(found[3])[:-1])).astype(np.uint64)
    plain = np.empty(int(found[3].sum()), np.uint8)
    unpack, size = unpacking(c, functions(zstd, "ZSTD_decompressDCtx", "ZSTD_createDCtx"), found, runs)
    unpacking(c, functions(zstd, "ZSTD_decompressDCtx", "ZSTD_createDCtx"), found, 1, plain, place)
    room = found[3] + found[3] // 200 + 1024  # above what either library asks for
    print(f"\nCopies of lineitem at SF 1, ms ({size / 1e6:.0f} MB unpacked)\n\n| | platelet | unpack | pack | write | sum | platelet / sum | cores |\n"
          "|---|--:|--:|--:|--:|--:|--:|--:|")
    for codec, kind, fns in (("zstd", 1, functions(zstd, "ZSTD_compressCCtx", "ZSTD_createCCtx")), ("lz4", 2, functions(lz4, "LZ4_compress_default")),
                             ("uncompressed", None, None)):
        pack = 0
        if fns:
            made, times = ctypes.c_uint64(), []
            for _ in range(runs):
                times.append(c.codec(kind, THREADS, fns, address(plain), None, address(place), address(found[3]), address(room), None, ctypes.c_size_t(len(place)),
                                     ctypes.byref(made)))
            pack = statistics.median(times)
        out = Path(folder) / "copy.parquet"
        took, cores = timed(lambda: pl.scan_parquet(path).sink_parquet(out, compression=codec), runs)
        write = written(folder, out.stat().st_size, runs)
        out.unlink()
        floor = unpack + pack + write
        print(f"| {codec} | {took * 1e3:.0f} | {unpack * 1e3:.0f} | {pack * 1e3:.0f} | {write * 1e3:.0f} | {floor * 1e3:.0f} | {took / floor:.2f} | {cores:.1f} |", flush=True)


def main():
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--sf", type=float, default=10)
    parser.add_argument("--only", default="")
    parser.add_argument("--rows", type=int, default=50_000_000)
    parser.add_argument("--runs", type=int, default=5)
    parser.add_argument("--out")
    args = parser.parse_args()
    pl, zstd = pdsh.library("platelet"), shared("zstd")
    with tempfile.TemporaryDirectory() as tmp:
        c = compiled(tmp)
        speed = bandwidth(c, args.runs)
        print("Memory, GB/s\n\n| | 1 thread | all |\n|---|--:|--:|")
        for name in ("read", "copy", "write"):
            print(f"| {name} | {speed[name, 1] / 1e9:.0f} | {speed[name, THREADS] / 1e9:.0f} |")
        operators(pl, args.rows, args.runs, speed)
        pdsh.ensure(args.sf)
        queries(c, functions(zstd, "ZSTD_decompressDCtx", "ZSTD_createDCtx"), pl, args.sf, set(filter(None, args.only.split(","))), args.runs, speed["read", THREADS])
        if args.out:
            pdsh.ensure(1)
            copies(c, zstd, shared("lz4"), pl, args.out, args.runs)


if __name__ == "__main__":
    main()
