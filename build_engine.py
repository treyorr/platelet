"""Builds src/platelet/_engine.abi3.so. Run it as `python build_engine.py`; hatchling runs it for a wheel.

PLATELET_SANITIZE=1 builds it for tests of memory safety: engine and C files with AddressSanitizer, and the C files also with
UndefinedBehaviorSanitizer (Blood takes one of the two). Python itself isn't built so, and the runtime has to be loaded first:
LD_PRELOAD=$(clang -print-file-name=libclang_rt.asan-x86_64.so).
"""

import os
import re
import shlex
import shutil
import subprocess
import sys
import sysconfig
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import small_cc  # noqa: E402

try:
    from hatchling.builders.hooks.plugin.interface import BuildHookInterface
except ModuleNotFoundError:  # a development build needs only a compiler
    BuildHookInterface = object

ROOT = Path(__file__).resolve().parent
OUT = ROOT / "src/platelet/_engine.abi3.so"
MACOS = "15.0"  # Blood's floor


def _find_clang():
    """Blood needs Clang 16. Linux distributions may call an older one `clang` and have the newer beside it."""
    if cc := os.environ.get("BLOOD_CC"):
        return cc
    if sys.platform == "linux":
        for name in ("clang", *(f"clang-{version}" for version in range(30, 15, -1))):
            if path := shutil.which(name):
                version = subprocess.run([path, "-dumpversion"], capture_output=True, text=True).stdout
                if version.split(".")[0].isdigit() and int(version.split(".")[0]) >= 16:
                    return name
    return "clang"


def _has_lld(cc):
    # Clang answers with a bare name if it doesn't find the program.
    found = subprocess.run([cc, "-print-prog-name=ld.lld"], capture_output=True, text=True).stdout.strip()
    return os.path.isabs(found) or shutil.which(found) is not None


def _drop_hashes(library):
    """Blanks the hashes in the names of functions that Blood prints when a check fails. The names stay, and 80 KB of the wheel go."""
    names = re.compile(rb"(?<=#)[0-9a-f]{64}(?=#)|(?<=#)[0-9a-f]{12}(?=\0)")
    library.write_bytes(names.sub(lambda found: b"0" * len(found[0]), library.read_bytes()))


def _small_cc(work, cc):
    """A program for BLOOD_CC, which can't have arguments."""
    # Blood keeps what it compiled by the text of the compiler, if that is a script.
    script = work / "cc"
    script.write_text(f'#!/bin/sh\n# {small_cc.mark()}\nexec {shlex.quote(sys.executable)} {shlex.quote(str(ROOT / "small_cc.py"))} {shlex.quote(cc)} "$@"\n')
    script.chmod(0o755)
    return script


def build():
    machine = os.uname().machine
    if sys.platform == "darwin" and machine == "arm64":
        pass
    elif sys.platform == "linux" and machine in ("x86_64", "aarch64"):
        pass
    else:
        raise SystemExit(f"platelet does not build on {sys.platform} {machine} yet")
    work = ROOT / "build"
    work.mkdir(exist_ok=True)
    blood = os.environ.get("BLOOD") or str(Path.home() / ".blood/bin/blood")
    cc = _find_clang()
    env = {**os.environ, "BLOOD_CC": cc}
    if sys.platform == "darwin":
        env["MACOSX_DEPLOYMENT_TARGET"] = MACOS
    # The packages that Blood ships outside its std store, as engine/package.lock pins them. A machine that has them does nothing.
    subprocess.run([blood, "pkg", "fetch"], cwd=ROOT / "engine", env=env, check=True)
    sanitize = os.environ.get("PLATELET_SANITIZE") == "1"
    if not sanitize:
        env["BLOOD_CC"] = str(_small_cc(work, cc))
    subprocess.run(
        [blood, "build", "platelet.ffi", *(["--asan"] if sanitize else []), "--emit", "staticlib", "--emit-header", str(work / "platelet_ffi.h"), "-o", str(work / "libplatelet.a")],
        cwd=ROOT / "engine", env=env, check=True)
    _drop_hashes(work / "libplatelet.a")
    c_sources = [str(ROOT / "csrc" / name) for name in ("_engine.c", "values.c", "shim.c", "memory.c")]
    # Glue and the allocator: the kernels are Blood at -O3. -Oz and one section per function let the linker drop what Python never calls.
    c_opt = ["-Oz", "-ffunction-sections", "-fdata-sections"]
    if sys.platform == "darwin":
        # -x drops local symbols while linking. Running strip afterwards would break the signature.
        cmd = [cc, *c_opt, "-Wall", "-Wextra", "-bundle", "-undefined", "dynamic_lookup", "-fvisibility=hidden",
               f"-I{sysconfig.get_path('include')}", f"-I{work}", *c_sources, str(work / "libplatelet.a"),
               "-Wl,-exported_symbol,_PyInit__engine", "-Wl,-dead_strip", "-Wl,-x", "-o", str(OUT)]
    else:
        # The C files are for any processor of the architecture, whatever this compiler's default: the import checks the processor first.
        baseline = "-march=x86-64" if machine == "x86_64" else "-march=armv8-a"
        cmd = [cc, *c_opt, baseline, "-Wall", "-Wextra", "-shared", "-fPIC", "-fvisibility=hidden",
               f"-I{sysconfig.get_path('include')}", f"-I{work}", *c_sources, str(work / "libplatelet.a"),
               "-Wl,-Bsymbolic-functions", "-Wl,--gc-sections", "-Wl,--exclude-libs,ALL", "-Wl,--strip-all", "-lm", "-lpthread", "-ldl", "-o", str(OUT)]
        if _has_lld(cc) and not sanitize:
            # LLD makes the library 7% smaller than GNU ld does, which the size limit in tests/guard.py needs on x86-64.
            cmd += ["-fuse-ld=lld", "-Wl,--icf=safe", "-Wl,-O2"]
    if sanitize:
        # memory.c replaces malloc, and the sanitizer has to see every block.
        cmd += ["-DPLATELET_PLAIN_MALLOC", "-g", "-fno-omit-frame-pointer", "-fsanitize=address,undefined", "-fno-sanitize-recover=all", "-shared-libasan"]
        cmd = [arg for arg in cmd if arg != "-Wl,--strip-all"]
    if os.environ.get("PLATELET_STRICT_REST") == "1":
        # For tests: whoever writes to a buffer that the engine said was finished ends the process.
        cmd.append("-DPLATELET_STRICT_REST")
    if os.environ.get("PLATELET_SYMBOLS") == "1":
        # For profilers, which then name the functions.
        cmd = [arg for arg in cmd if arg not in ("-Wl,-x", "-Wl,--strip-all")]
    subprocess.run(cmd, env=env, check=True)


class EngineBuildHook(BuildHookInterface):
    PLUGIN_NAME = "custom"

    def initialize(self, version, build_data):
        if self.target_name != "wheel":
            return
        build()
        build_data["pure_python"] = False
        # A wheel for PyPI needs a manylinux tag, which auditwheel gives it.
        platform = f"macosx_{MACOS.replace('.', '_')}_arm64" if sys.platform == "darwin" else f"linux_{os.uname().machine}"
        build_data["tag"] = f"cp310-abi3-{platform}"
        build_data["artifacts"].append("src/platelet/_engine.abi3.so")


if __name__ == "__main__":
    build()
