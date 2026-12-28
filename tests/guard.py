"""Limits that a release must keep: python tests/guard.py WHEEL...

It checks the size of each wheel, and of the platelet that this Python has installed: that it works, what it links,
and how long importing it takes. It needs nothing but the standard library and platelet, so it runs on every Python
that platelet supports.
"""

import argparse
import subprocess
import sys
import tempfile
import time
from pathlib import Path

# Speed is preferred over squeezing the wheel. This is a bloat tripwire, not a target.
WHEEL_BYTES = 8_000_000
# About 2 ms on a laptop. The rest is room for a slow, shared CI runner: GitHub's Linux runners measure 2 to 5 ms, and
# its macOS runners have measured 1 to 16 ms for the same wheel. An import of something heavy still shows.
IMPORT_MS = 25.0 if sys.platform == "darwin" else 10.0
IMPORTS = 40  # processes each, with and without platelet. The best one counts, since noise only adds.
LINUX_LIBRARIES = ("libc.so.6", "libm.so.6", "libpthread.so.0", "libdl.so.2", "ld-linux")  # the last: glibc's loader
MACOS_LIBRARIES = ("/usr/lib/libSystem.B.dylib",)


def smoke():
    """A little of everything: the import, both file formats, the operators that need threads, and an error."""
    import platelet as pl

    with tempfile.TemporaryDirectory() as tmp:
        n = 300_000
        f = pl.DataFrame({"k": [f"key {i % 7}" for i in range(n)], "v": list(range(n))})
        f.write_parquet(f"{tmp}/f.parquet")
        f.write_csv(f"{tmp}/f.csv")
        for scan in (pl.scan_parquet(f"{tmp}/f.parquet"), pl.scan_csv(f"{tmp}/f.csv")):
            out = scan.group_by("k").agg(pl.col("v").sum()).join(f.lazy().group_by("k").agg(pl.len()), on="k").sort("k").collect()
            assert out.height == 7 and sum(out.to_dict()["v"]) == n * (n - 1) // 2, out
        try:
            f.select(pl.col("nothing"))
        except pl.PlateletError:
            pass
        else:
            raise AssertionError("a column that isn't there raised nothing")
    return Path(pl.__file__).parent / "_engine.abi3.so"


def libraries(extension):
    """What the extension needs the loader to find."""
    if sys.platform == "darwin":
        lines = subprocess.run(["otool", "-L", extension], capture_output=True, text=True, check=True).stdout.splitlines()
        return [line.split()[0] for line in lines[1:]]
    out = subprocess.run(["readelf", "-d", extension], capture_output=True, text=True, check=True).stdout
    return [line.split("[")[1].rstrip("]") for line in out.splitlines() if "(NEEDED)" in line]


def import_ms():
    def took(code, cwd):
        start = time.perf_counter()
        subprocess.run([sys.executable, "-c", code], cwd=cwd, check=True)
        return (time.perf_counter() - start) * 1000

    with tempfile.TemporaryDirectory() as empty:  # so that no source tree is found first
        took("import platelet", empty)  # writes the .pyc files, if the installer didn't
        # The two take turns, so that a busy stretch on the machine slows both and not only one of them.
        times = [(took("pass", empty), took("import platelet", empty)) for _ in range(IMPORTS)]
    bare, with_it = min(a for a, _ in times), min(b for _, b in times)
    print(f"      bare Python starts in {bare:.1f} ms, with `import platelet` in {with_it:.1f} ms")
    return with_it - bare


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("wheels", nargs="+", type=Path, metavar="WHEEL")
    args = parser.parse_args()
    failed = []

    def check(ok, text):
        print(("ok    " if ok else "FAIL  ") + text)
        if not ok:
            failed.append(text)

    for wheel in args.wheels:
        size = wheel.stat().st_size
        check(size <= WHEEL_BYTES, f"{wheel.name} is {size:,} bytes (at most {WHEEL_BYTES:,})")
    extension = smoke()
    check(True, f"the smoke test passed on Python {sys.version.split()[0]} with {extension}")
    needed = libraries(extension)
    allowed = MACOS_LIBRARIES if sys.platform == "darwin" else LINUX_LIBRARIES
    extra = [name for name in needed if not name.startswith(allowed)]
    check(needed and not extra, f"it links {', '.join(needed)}" + (f"; not allowed: {', '.join(extra)}" if extra else ""))
    took = import_ms()
    check(took <= IMPORT_MS, f"importing it takes {took:.1f} ms more than starting Python (at most {IMPORT_MS:g})")
    if took > IMPORT_MS:  # where the time goes, for whoever reads the log of CI
        subprocess.run([sys.executable, "-X", "importtime", "-c", "import platelet"], cwd=tempfile.gettempdir(), check=True)
    sys.exit(1 if failed else 0)


if __name__ == "__main__":
    main()
