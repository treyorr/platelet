"""Every case runs on Polars first, to prove the reference sound, and then on platelet.

    python tests/run.py               all of it, in four processes; takes pytest's options
    pytest tests --add-must-pass      add what platelet passes now to must_pass.txt, where a skip is a failure
    pytest tests                      a feature platelet lacks is skipped, and listed at the end
    pytest tests --strict-platelet    ... or fails
    python tests/mutate.py            does the suite notice bugs planted in the engine?
    pytest tests -k fuzz --fuzz 5000 --fuzz-seed 1000
"""

import functools

import pytest

import cases_errors, cases_exprs, cases_frames, cases_hive, cases_io, cases_large  # noqa: E401, F401 (they fill CASES)
import fuzz
from divergences import AMBIGUITIES, DIVERGENCES
from harness import CASES, Library, check_divergence_is_real, import_platelet, judge, reference

SIDES = ("polars", "platelet")
# Both sides of a case run back to back, so remembering one answer is enough.
remembered_reference = functools.lru_cache(maxsize=1)(reference)
platelet = functools.lru_cache(lambda: Library(import_platelet()))


def check(case, side):
    ref = remembered_reference(case)
    if side == "polars":
        check_divergence_is_real(case, ref)
        return
    library = platelet()
    judge(case, ref, library.run(case), lambda name: getattr(library.pl, name))


def pytest_generate_tests(metafunc):
    if "seed" in metafunc.fixturenames:
        first, count = metafunc.config.option.fuzz_seed, metafunc.config.option.fuzz
        pairs = [(seed, side) for seed in range(first, first + count) for side in SIDES]
        metafunc.parametrize("seed, side", pairs, ids=[f"{seed}-{side}" for seed, side in pairs])


@pytest.mark.parametrize("case, side", [pytest.param(c, s, id=f"{c.name}-{s}") for c in CASES for s in SIDES])
def test_parity(case, side):
    check(case, side)


def test_fuzz(seed, side):
    program = fuzz.generate(seed)
    fuzz.explain_failure(program, lambda case: check(case, side))


def test_fuzz_scan(seed, side):
    program = fuzz.generate_scan(seed)
    fuzz.explain_failure(program, lambda case: check(case, side))


def test_every_divergence_is_used():
    assert set(DIVERGENCES) == {name for case in CASES for name in case.diverges}


def test_every_ambiguity_is_used():
    assert set(AMBIGUITIES) == {case.ambiguous for case in CASES} - {None}


def test_case_names_are_unique():
    names = [case.name for case in CASES]
    assert len(names) == len(set(names))
