"""Tests of the judge itself: it must reject every kind of wrong answer, and accept a right one."""

import re

import numpy as np
import polars
import pyarrow as pa
import pytest

import cases_errors, cases_exprs, cases_frames, cases_hive, cases_io, cases_large  # noqa: E401, F401 (they fill CASES)
import fuzz
from compare import Mismatch, compare, compare_values, to_table
from harness import CASES, Case, Library, Outcome, Polars, judge, missing_feature, reference

NAN = float("nan")
RIGHT = pa.table({"a": [1, 2, None], "f": [1.0, NAN, 0.0], "s": pa.array(["x", None, ""], pa.large_string())})


def changed(column, values, type=None):
    i = RIGHT.schema.get_field_index(column)
    return RIGHT.set_column(i, column, pa.array(values, type or RIGHT.schema.field(column).type))


def test_accepts_an_equal_table():
    compare(RIGHT, pa.table(RIGHT.to_pydict(), schema=RIGHT.schema))


@pytest.mark.parametrize("wrong, reason", [
    (changed("a", [1, 3, None]), "values of 'a'.*row 1: expected 2, got 3"),
    (changed("s", ["x", None, "y"]), "values of 's'"),
    (changed("f", [1.0, 2.0, 0.0]), "values of 'f'"),
    (changed("f", [np.nextafter(1.0, 2.0), NAN, 0.0]), "values of 'f'"),
    (changed("f", [1.0, NAN, -0.0]), "values of 'f'"),
    (changed("a", [1, None, None]), "null positions of 'a'"),
    (changed("a", [1, 2, 0]), "null positions of 'a'"),
    (changed("f", [1.0, None, 0.0]), "null positions of 'f'"),
    (changed("a", [1, 2, None], pa.int32()), "dtype of 'a'"),
    (changed("a", [1, 2, None], pa.uint64()), "dtype of 'a'"),
    (changed("a", [1, 2, None], pa.float64()), "dtype of 'a'"),
    (changed("s", ["x", None, ""], pa.large_binary()), "dtype of 's'"),
    (RIGHT.take([1, 0, 2]), "differ"),
    (RIGHT.rename_columns(["b", "f", "s"]), "column names"),
    (RIGHT.select(["f", "a", "s"]), "column names"),
    (RIGHT.select(["a", "f"]), "column names"),
    (RIGHT.slice(0, 2), "row count"),
    (pa.concat_tables([RIGHT, RIGHT.slice(0, 1)]), "row count"),
], ids=lambda v: v if isinstance(v, str) else "")
def test_rejects(wrong, reason):
    with pytest.raises(Mismatch, match=reason):
        compare(RIGHT, wrong)


def test_tolerance_is_relative_and_only_where_declared():
    a, b = pa.table({"x": [1e9, 1.0], "y": [1.0, 1.0]}), pa.table({"x": [1e9 + 1e-4, 1.0], "y": [1.0, 1.0]})
    with pytest.raises(Mismatch):
        compare(a, b)
    with pytest.raises(Mismatch):
        compare(a, b, approx={"y": 1e-12})
    compare(a, b, approx={"x": 1e-12})
    with pytest.raises(Mismatch):
        compare(a, b, approx={"x": 1e-14})
    for bad in (NAN, float("inf"), 2.0):
        with pytest.raises(Mismatch):
            compare(a, pa.table({"x": [1e9, bad], "y": [1.0, 1.0]}), approx={"x": 1e-12})
    zero, almost = pa.table({"x": [0.0]}), pa.table({"x": [1e-15]})
    with pytest.raises(Mismatch):
        compare(zero, almost, approx={"x": 1e-12})
    compare(zero, almost, approx={"x": 1e-12}, floor=1.0)
    with pytest.raises(ValueError, match="not a float"):
        compare(RIGHT, RIGHT, approx={"a": 1e-12})


def test_sorting_ignores_order_and_nothing_else():
    a = pa.table({"k": [1, 2, None], "v": [1, 2, 3]})
    compare(a, a.take([2, 0, 1]), sort_by=["k"])
    with pytest.raises(Mismatch):
        compare(a, pa.table({"k": [None, 2, 1], "v": [1, 2, 3]}), sort_by=["k"])


def test_string_layouts_are_one_type():
    tables = [to_table(pa.table({"s": pa.array(["a", None], t)})) for t in (pa.string(), pa.large_string(), pa.string_view())]
    compare(tables[0], tables[1])
    compare(tables[0], tables[2])


@pytest.mark.parametrize("a, b", [(1, 1.0), (1, True), (0.0, -0.0), ([1], (1,)), ([1], [1, 2]), ({"a": 1}, {"b": 1}),
                                  ({"a": 1, "b": 2}, {"b": 2, "a": 1}), (None, NAN), (np.zeros(2), np.zeros((2, 1))),
                                  (np.zeros(1), np.zeros(1, "f4"))])
def test_rejects_values(a, b):
    compare_values(a, a)
    with pytest.raises(Mismatch):
        compare_values(a, b)


# --- The whole path, with Polars posing as platelet ------------------------------------------------


class Impostor(Library):
    """Polars in platelet's place, optionally with a bug in it."""

    def __init__(self, bug=lambda table: table):
        super().__init__(polars)
        self.real, self.bug = Polars("streaming"), bug

    def run(self, case):
        out = self.real.run(case)
        if isinstance(out.result, pa.Table):
            out.result = self.bug(out.result)
        return out


def verdict(case, library):
    judge(case, reference(case), library.run(case), error_class=lambda name: type(name, (Exception,), {}))


SMALL = [c for c in CASES if "200000" not in c.name and not c.name.startswith("large/")]


@pytest.mark.parametrize("case", [c for c in SMALL if c.diverges], ids=lambda c: c.name)
def test_polars_fails_every_divergent_case(case):
    with pytest.raises(Mismatch if not case.polars_raises or case.raises else Exception):
        verdict(case, Impostor())


def test_polars_passes_the_other_cases_unless_it_loses_a_row():
    for case in SMALL:
        if case.diverges or case.ambiguous:
            continue
        ref = reference(case)
        judge(case, ref, Impostor().run(case), error_class=None)
        if isinstance(ref.result, pa.Table) and ref.result.num_rows:
            with pytest.raises(Mismatch, match="row count"):
                judge(case, ref, Outcome(ref.result.slice(1)), error_class=None)


def test_fuzz_failure_prints_a_minimal_program():
    lose_a_row = Impostor(lambda table: table.slice(0, 3))
    seed = next(s for s in range(100) if reference(fuzz.generate(s).case).result.num_rows > 10)
    with pytest.raises(AssertionError) as caught:
        fuzz.explain_failure(fuzz.generate(seed), lambda case: verdict(case, lose_a_row))
    message = str(caught.value)
    assert f"seed {seed}" in message
    script = message.split("shrunk to:\n\n")[1]
    assert script.count("f = f.") <= 1  # losing rows needs no particular step
    exec(script, {})


def test_a_failing_scan_prints_a_minimal_program():
    lose_a_row = Impostor(lambda table: table.slice(0, 3))
    seed = next(s for s in range(100) if reference(fuzz.generate_scan(s).case).result.num_rows > 10)
    with pytest.raises(AssertionError) as caught:
        fuzz.explain_failure(fuzz.generate_scan(seed), lambda case: verdict(case, lose_a_row))
    script = str(caught.value).split("shrunk to:\n\n")[1]
    assert "pq.write_table" in script and len(script) < 3000


def test_an_ambiguous_reference_fails():
    answers = iter([1, 2])
    case = Case("ambiguous", lambda pl, f: next(answers), lambda: {})
    with pytest.raises(AssertionError, match="in-memory differs from streaming"):
        reference(case)


# --- Not implemented, or broken? -------------------------------------------------------------------


def fake_platelet():
    import types

    module = types.ModuleType("platelet")
    exec("class DataFrame:\n    def head(self): return self.rows\n    def tail(self): raise NotImplementedError('tail')", module.__dict__)
    return module


@pytest.mark.parametrize("use, feature", [
    (lambda pl: pl.scan_csv("x"), "platelet.scan_csv"),
    (lambda pl: pl.DataFrame().sort("a"), "DataFrame.sort"),
    (lambda pl: pl.DataFrame().tail(), "tail"),
    (lambda pl: pl.DataFrame().head(), None),  # an AttributeError inside platelet is a bug
    (lambda pl: pl.DataFrame(1), None),
    (lambda pl: "text".sort(), None),
])
def test_missing_features_are_told_from_bugs(use, feature):
    with pytest.raises(Exception) as caught:
        use(fake_platelet())
    assert missing_feature(caught.value) == feature


def test_divergences_need_an_entry():
    with pytest.raises(AssertionError, match=re.escape("no such divergence")):
        Case("x", None, None, diverges=("made-up",), expect=lambda t: t)
    with pytest.raises(AssertionError, match="a difference needs an entry"):
        Case("x", None, None, expect=lambda t: t)
