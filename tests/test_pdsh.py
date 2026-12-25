"""The 22 queries of Polars' PDS-H benchmark at scale factor 0.01, platelet against Polars.

bench/pdsh.py has the queries, the data and the comparison, and describes them. Without them, for want of a network or
of tpchgen-cli, these tests are skipped; PLATELET_REQUIRE_PDSH=1 turns the skip into a failure, for CI.
"""

import os
import sys
from pathlib import Path

import pytest

from compare import to_table

sys.path.append(str(Path(__file__).parent.parent / "bench"))
import pdsh  # noqa: E402

SF = 0.01


@pytest.fixture(scope="module")
def data():
    try:
        pdsh.ensure(SF)
    except pdsh.Unavailable as e:
        if os.environ.get("PLATELET_REQUIRE_PDSH") == "1":
            pytest.fail(f"PDS-H is required: {e}", pytrace=False)
        pytest.skip(f"PDS-H isn't available: {e}")


@pytest.mark.parametrize("name", pdsh.QUERIES)
def test_pdsh(data, name):
    polars, platelet = pdsh.library("polars"), pdsh.library("platelet")

    def both():
        theirs, ours = (to_table(pdsh.collect(pl, pdsh.queries(pl, SF)[name]())) for pl in (polars, platelet))
        return pdsh.as_platelet_counts(name, theirs), ours

    def without_rounding():
        with pdsh.unrounded(polars), pdsh.unrounded(platelet):
            return both()

    pdsh.judge(name, *both(), without_rounding)


@pytest.mark.parametrize("cents, value, accepted", [
    ((2.67, 2.68), 2.675, True),  # half a cent: either way
    ((2.67, 2.68), 2.6751, False),  # not half a cent
    ((2.67, 2.69), 2.675, False),  # two cents apart
])
def test_only_half_cents_may_round_either_way(cents, value, accepted):
    import pyarrow as pa

    def table(revenue):
        return pa.table({"c_custkey": pa.array([1]), "revenue": pa.array([revenue])})

    def judge():
        return pdsh.judge("q10", table(cents[0]), table(cents[1]), lambda: (table(value), table(value)))

    if accepted:
        assert judge() == 1
    else:
        with pytest.raises(AssertionError):
            judge()
