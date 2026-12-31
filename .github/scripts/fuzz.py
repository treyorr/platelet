"""Fuzz for a while: python .github/scripts/fuzz.py --seconds 300 [--seed S] [--rounds N]

A round reads random bytes as CSV, reads damaged Parquet files of every layout, and compares random pipelines with Polars.
The generators are those of the suite, which runs them with fixed seeds; here the seed is new every time. It is printed,
and `--seed S --rounds 1` runs a round again. It needs platelet and what the tests need.
"""

import argparse
import random
import subprocess
import sys
import tempfile
import time
from pathlib import Path

TESTS = Path(__file__).resolve().parents[2] / "tests"
sys.path.insert(0, str(TESTS))

import pyarrow.parquet as pq  # noqa: E402
from test_csv import FUZZ  # noqa: E402
from test_json import FUZZ as JSON_FUZZ  # noqa: E402
from test_parquet import DAMAGE, SMALL, TABLE  # noqa: E402


def run(what, command):
    print(f"  {what}", flush=True)
    done = subprocess.run(command, capture_output=True, text=True, timeout=600)
    if done.returncode:
        print(done.stdout[-20000:], done.stderr[-20000:], sep="\n")
        sys.exit(f"{what} failed with exit status {done.returncode}")


def one_round(seed, tmp):
    print(f"seed {seed}  (again: python .github/scripts/fuzz.py --seed {seed} --rounds 1)", flush=True)
    run("CSV from random bytes", [sys.executable, "-c", FUZZ, str(TESTS), str(seed), str(tmp / "f.csv"), "3000"])
    run("CSV in random dialects", [sys.executable, "-m", "pytest", str(TESTS / "test_csv.py"), "-q", "-x", "-k", "test_random_dialects",
                                   "--fuzz-seed", str(seed)])
    run("JSON from random bytes", [sys.executable, "-c", JSON_FUZZ, str(TESTS), str(seed), str(tmp / "f.json"), "3000"])
    damage = DAMAGE.format(tests=str(TESTS))
    for name, (columns, options) in SMALL.items():
        good = tmp / "good.parquet"
        pq.write_table(TABLE.select(columns)[:200], good, **options)
        run(f"damaged Parquet, {name}", [sys.executable, "-c", damage, str(good), str(tmp / "bad.parquet"), str(seed), "600"])
    run("random pipelines", [sys.executable, "-m", "pytest", str(TESTS / "test_parity.py"), "-q", "-x", "-k", "test_fuzz",
                             "--fuzz", "300", "--fuzz-seed", str(seed)])


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--seconds", type=float, default=300, help="start no round after this long (default 300)")
    parser.add_argument("--rounds", type=int, help="stop after this many rounds")
    parser.add_argument("--seed", type=int, help="seed of the first round (default: a new one)")
    args = parser.parse_args()
    seed = args.seed if args.seed is not None else random.SystemRandom().randrange(10**9)
    stop = time.monotonic() + args.seconds
    with tempfile.TemporaryDirectory() as tmp:
        rounds = 0
        while rounds == 0 or time.monotonic() < stop and rounds != args.rounds:
            one_round(seed + rounds * 1000, Path(tmp))
            rounds += 1
    print(f"{rounds} rounds passed, the first with seed {seed}")


if __name__ == "__main__":
    main()
