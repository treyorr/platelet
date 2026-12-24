"""Builds src/platelet/_engine.abi3.so. Run it as `python build_engine.py`; hatchling runs it for a wheel."""

import os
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


def build():
    if sys.platform != "darwin" or os.uname().machine != "arm64":
        raise SystemExit("platelet builds on macOS arm64 only for now")
    work = ROOT / "build"
    work.mkdir(exist_ok=True)
    blood = os.environ.get("BLOOD") or str(Path.home() / ".blood/bin/blood")
    env = {**os.environ, "MACOSX_DEPLOYMENT_TARGET": MACOS}
    subprocess.run(
        [blood, "build", "platelet.ffi", "--emit", "staticlib", "--emit-header", str(work / "platelet_ffi.h"), "-o", str(work / "libplatelet.a")],
        cwd=ROOT / "engine", env=env, check=True)
    # -x drops local symbols while linking. Running strip afterwards would break the signature.
    subprocess.run(
        ["clang", "-O2", "-Wall", "-Wextra", "-bundle", "-undefined", "dynamic_lookup", "-fvisibility=hidden",
         f"-I{sysconfig.get_path('include')}", f"-I{work}", *(str(ROOT / "csrc" / name) for name in ("_engine.c", "values.c", "shim.c", "memory.c")), str(work / "libplatelet.a"),
         "-Wl,-exported_symbol,_PyInit__engine", "-Wl,-dead_strip", "-Wl,-x", "-o", str(OUT)],
        env=env, check=True)


class EngineBuildHook(BuildHookInterface):
    PLUGIN_NAME = "custom"

    def initialize(self, version, build_data):
        if self.target_name != "wheel":
            return
        build()
        build_data["pure_python"] = False
        build_data["tag"] = f"cp310-abi3-macosx_{MACOS.replace('.', '_')}_arm64"
        build_data["artifacts"].append("src/platelet/_engine.abi3.so")


if __name__ == "__main__":
    build()
