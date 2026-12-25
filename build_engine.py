"""Builds src/platelet/_engine.abi3.so. Run it as `python build_engine.py`; hatchling runs it for a wheel."""

import os
import shutil
import subprocess
import sys
import sysconfig
from pathlib import Path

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
    subprocess.run(
        [blood, "build", "platelet.ffi", "--emit", "staticlib", "--emit-header", str(work / "platelet_ffi.h"), "-o", str(work / "libplatelet.a")],
        cwd=ROOT / "engine", env=env, check=True)
    c_sources = [str(ROOT / "csrc" / name) for name in ("_engine.c", "values.c", "shim.c", "memory.c")]
    if sys.platform == "darwin":
        # -x drops local symbols while linking. Running strip afterwards would break the signature.
        cmd = [cc, "-O2", "-Wall", "-Wextra", "-bundle", "-undefined", "dynamic_lookup", "-fvisibility=hidden",
               f"-I{sysconfig.get_path('include')}", f"-I{work}", *c_sources, str(work / "libplatelet.a"),
               "-Wl,-exported_symbol,_PyInit__engine", "-Wl,-dead_strip", "-Wl,-x", "-o", str(OUT)]
    else:
        cmd = [cc, "-O2", "-Wall", "-Wextra", "-shared", "-fPIC", "-fvisibility=hidden",
               f"-I{sysconfig.get_path('include')}", f"-I{work}", *c_sources, str(work / "libplatelet.a"),
               "-Wl,-Bsymbolic-functions", "-Wl,--gc-sections", "-Wl,--exclude-libs,ALL", "-lm", "-lpthread", "-ldl", "-o", str(OUT)]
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
