"""Where the benchmarks find modules and builds, and how they import one library or the other."""

import importlib.util
import sys
from pathlib import Path

ROOT = Path(__file__).parent.parent
KEPT = ROOT / ".cache" / "engines"


def module(name):
    spec = importlib.util.spec_from_file_location(f"bench_{name}", ROOT / "bench" / f"{name}.py")
    found = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(found)
    return found


def library(name):
    """Polars, the installed platelet for "platelet", src/platelet for "now", else a build kept by ab.py."""
    if name == "polars":
        import polars

        return polars
    if name == "platelet":
        try:
            import platelet
        except ModuleNotFoundError:
            sys.path.append(str(ROOT / "src"))
            import platelet
        return platelet
    sys.path.insert(0, str(ROOT / "src" if name == "now" else KEPT / name))
    import platelet

    return platelet
