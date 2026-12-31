"""Temporary: how long the joins of tests/test_spill.py take when every block is a file."""

import faulthandler
import sys
import time

sys.path.insert(0, "src")
import numpy as np
import pyarrow as pa

import platelet as pl
from platelet import _engine

r = np.random.default_rng(9)


def side(n, name):
    a = pa.array(r.integers(0, 600, n) * 1_000_003, mask=r.random(n) < 0.002)
    return pl.DataFrame(pa.table({"a": a, "b": [f"some long text {i}" for i in r.integers(0, 600, n)], name: np.arange(n)}))


f, g = side(300_000, "x"), side(90_000, "y")
for budget in (0, 1):
    for how in ("inner", "left", "full", "semi", "anti"):
        faulthandler.dump_traceback_later(100, exit=True)
        _engine.set_budget(budget)
        _engine.spilled()
        start = time.perf_counter()
        height = f.join(g, on=["a", "b"], how=how).collect().height
        print(f"budget {budget} {how}: {height} rows, {time.perf_counter() - start:.2f} s, {_engine.spilled() / 1e6:.0f} MB to files", flush=True)
        if how == "left":
            print(f.join(g, on=["a", "b"], how=how).explain(analyze=True), flush=True)
        _engine.set_budget(0)
