"""Input data, built with pyarrow so that neither library makes its own input."""

import datetime as dt
from functools import lru_cache

import numpy as np
import pyarrow as pa

BIG = 200_000
SIZES = (0, 1, 63, 64, 65, 1023, 1024, 1025, BIG)
SHAPES = (*map(str, SIZES), "all_null", "one_group", "all_distinct")
FEW_SHAPES = ("0", "1", "65", "1025", str(BIG), "all_null", "all_distinct")

# Up to 12 bytes sit inside an Arrow string view, longer ones don't.
WORDS = ["a", "b", "B", "", "é", "日本", "a b", "twelve bytes", "thirteen byte", "longer than a string view", "ab", "ba"]
NAN, INF = float("nan"), float("inf")
FLOATS = [NAN, 0.0, -0.0, 1.5, -2.5, INF, -INF, 0.1]
DATES = [dt.date(1969, 12, 31), dt.date(1970, 1, 1), dt.date(2000, 2, 29), dt.date(2024, 12, 30), dt.date(1900, 3, 1)]


@lru_cache(maxsize=None)
def shaped(shape: str) -> dict[str, pa.Table]:
    """`t`, the table under test; `r`, a small table to join; `big`, one as long as `t` with half its ids."""
    n = {"all_null": 100, "one_group": 100, "all_distinct": 1000}.get(shape) or int(shape)
    rng = np.random.default_rng(n)

    def column(values, type, nulls=0.1):
        mask = rng.random(n) < (1.0 if shape == "all_null" else nulls)
        return pa.array(values, type=type, mask=mask) if n else pa.array([], type)

    def pick(values, type, distinct):
        """A key column: low cardinality, unless the shape says otherwise."""
        if shape == "all_distinct":
            return pa.array(rng.permutation(np.array(distinct)), type)
        index = np.zeros(n, int) if shape == "one_group" else rng.integers(0, len(values), n)
        return column(np.array(values)[index], type, nulls=0.0 if shape == "one_group" else 0.1)

    ids = np.arange(n)
    micros = rng.integers(-(10**15), 2 * 10**15, n)
    t = pa.table({
        "id": pa.array(ids, pa.int64()),
        "k": pick(range(-3, 5), pa.int64(), ids),
        "s": pick(WORDS, pa.string(), [f"row {i:09}" for i in ids]),
        "b": pick([True, False], pa.bool_(), ids % 2 == 0),
        "d": pick(DATES, pa.date32(), [dt.date(1968, 1, 1) + dt.timedelta(int(i)) for i in ids[:1000]]),
        "f": pick(FLOATS, pa.float64(), ids / 4),
        "i": column(rng.integers(-1000, 1000, n), pa.int64()),
        "j": column(rng.integers(-3, 4, n), pa.int64()),
        "x": pa.array(rng.random(n)),
        "y": column(rng.uniform(1, 2, n), pa.float64()),
        "i8": column(rng.integers(-10, 11, n), pa.int8()),
        "i16": column(rng.integers(-10, 11, n), pa.int16()),
        "i32": column(rng.integers(-1000, 1000, n), pa.int32()),
        "u8": column(rng.integers(0, 11, n), pa.uint8()),
        "u16": column(rng.integers(0, 11, n), pa.uint16()),
        "u32": column(rng.integers(0, 1000, n), pa.uint32()),
        "u64": column(rng.integers(0, 1000, n), pa.uint64()),
        "f32": column(rng.uniform(1, 2, n).astype("f4"), pa.float32()),
        "ts": column(micros, pa.timestamp("us")),
        "dur": column(micros // 10**6, pa.duration("us")),
    })
    r = pa.table({
        "k": pa.array([2, 1, 2, None, 4, 77], pa.int64()),
        "s": pa.array(["b", "a", "日本", None, "nowhere", "a"]),
        "i": pa.array([10, 20, 30, 40, None, 60], pa.int64()),
        "w": pa.array(["p", "q", None, "s", "t", "u"]),
    })
    other = rng.permutation(np.arange(n // 2, n // 2 + n))
    big = pa.table({"id": pa.array(other, pa.int64()), "w": pa.array(other * 3, pa.int64())})
    return {"t": t, "r": r, "big": big}
