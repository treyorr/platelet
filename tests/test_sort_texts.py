"""Sorts by text, which ranks few different ones and skips what all of them begin with, against Python's own order."""

import random

import pyarrow as pa
import pytest

from harness import import_platelet

pl = import_platelet()

SHAPES = {
    "few": lambda rng: rng.choice(["delivered", "in transit", "in transit now", "lost", "", "returned to sender", "returned to senders"]),
    "short": lambda rng: rng.choice(["ab", "ba", "aa", "bb", "zz"]),
    "one": lambda rng: "always the same text",
    "prefix": lambda rng: f"Customer#{rng.randrange(1 << 30):09}",
    "prefix and lengths": lambda rng: f"a common beginning {rng.randrange(1 << rng.randrange(1, 40))}",
    "nested": lambda rng: "prefix " + "ab" * rng.randrange(30),
    "path": lambda rng: f"https://example.com/shop/{rng.randrange(40)}/item-{rng.randrange(1 << 20)}",
    "zeros": lambda rng: "x" * rng.randrange(3) + "\0" * rng.randrange(14) + "y" * rng.randrange(2),
    "many with zeros": lambda rng: rng.choice("abcdefghijklmnopqrstuvwxyz") + f"{rng.randrange(400):03}" + "\0" * rng.randrange(4),
    "bytes": lambda rng: "".join(rng.choice("aé\0日\U0001f600z") for _ in range(rng.randrange(9))),
    "eight": lambda rng: f"{rng.randrange(1 << 32):08x}",
    "sixteen": lambda rng: f"same--{rng.randrange(1 << 40):010x}",
    "many": lambda rng: f"city {rng.randrange(6000)}",
}


def ordered(values, down, last):
    """The key of each value for a stable sort in Python, given that large ones come first or nulls come last."""
    places = {v: i for i, v in enumerate(sorted({v for v in values if v is not None}, key=lambda v: v.encode() if isinstance(v, str) else v, reverse=down))}
    return [((v is None) == last, places.get(v, 0)) for v in values]


@pytest.mark.parametrize("n", [3, 90, 5000, 150_000])
@pytest.mark.parametrize("shape", SHAPES)
def test_texts_in_order(shape, n):
    rng = random.Random(f"{shape} {n}")
    share = rng.choice([0, 0, 0.1])
    s = [None if rng.random() < share else SHAPES[shape](rng) for _ in range(n)]
    other = [None if rng.random() < share else SHAPES[rng.choice(["few", "short"])](rng) for _ in range(n)]
    x = [rng.randrange(rng.choice([3, 1 << 50])) for _ in range(n)]
    t = {"s": s, "other": other, "x": x, "row": list(range(n))}
    frame = pl.from_arrow(pa.table({"s": pa.array(s, pa.string()), "other": pa.array(other, pa.string()), "x": x, "row": t["row"]}))
    for keys in ["s"], ["s", "x"], ["other", "s"], ["x", "s"], ["s", "other", "x"]:
        down = [rng.random() < 0.5 for _ in keys]
        last = rng.random() < 0.5
        ranks = list(zip(*(ordered(t[k], d, last) for k, d in zip(keys, down))))
        want = sorted(range(n), key=ranks.__getitem__)
        assert frame.sort(*keys, descending=down, nulls_last=last).select("row").collect().to_dict()["row"] == want, (keys, down, last)


def test_one_value_that_nearly_all_rows_have():
    """Equal rows are shared out among the workers and stay in order."""
    n = 1_000_000
    s = ["the most common text"] * n
    for i in range(0, n, 1000):
        s[i] = f"rare {i}"
    got = pl.from_arrow(pa.table({"s": s, "row": pa.array(range(n))})).sort("s").select("row").collect().to_dict()["row"]
    assert got == sorted(range(n), key=s.__getitem__)


@pytest.mark.parametrize("shape", ["few", "prefix", "path", "zeros"])
def test_windows_in_the_order_of_a_text(shape):
    """Rows with equal keys have the same rank, so none of them may be missed where the work was divided."""
    rng = random.Random(shape)
    n = 60_000
    s, g = [SHAPES[shape](rng) for _ in range(n)], [rng.randrange(3) for _ in range(n)]
    got = pl.from_arrow(pa.table({"s": s, "g": g})).select(rank=pl.col("s").rank("dense").over("g")).collect().to_dict()["rank"]
    places = [{v: i + 1 for i, v in enumerate(sorted({v for v, h in zip(s, g) if h == k}, key=str.encode))} for k in range(3)]
    assert got == [places[k][v] for v, k in zip(s, g)]
