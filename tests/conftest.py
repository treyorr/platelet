import faulthandler
import os
from collections import Counter
from pathlib import Path

import pytest

from harness import IN_MEMORY, STREAMING, import_platelet, missing_feature

MISSING = pytest.StashKey[Counter]()

# Tests that platelet doesn't pass yet, one id per line. A missing feature in one of them is a skip, as before.
# Every other test fails when it stops at a missing feature. The file only shrinks: an id that passes or has
# gone is an error, so remove it in the same change that implements or removes the test.
NOT_YET_FILE = Path(__file__).parent / "not_yet.txt"
NOT_YET = frozenset(NOT_YET_FILE.read_text().splitlines()) if NOT_YET_FILE.exists() else frozenset()


def pytest_addoption(parser):
    group = parser.getgroup("platelet")
    group.addoption("--fuzz", type=int, default=150, metavar="N", help="random pipelines to compare (default 150)")
    group.addoption("--fuzz-seed", type=int, default=0, metavar="S", help="seed of the first random pipeline")
    group.addoption("--spill", action="store_true", help="nothing stays in memory once it is finished: all of it goes to the spill file")
    group.addoption("--shard", default="0/1", metavar="I/N", help="run part I of N; tests/run.py runs all parts side by side")


def pytest_configure(config):
    config.addinivalue_line("filterwarnings", "ignore:Comparisons with None")
    config.stash[STDERR] = os.dup(2)  # pytest puts a file there while tests run
    RUNNING.parent.mkdir(exist_ok=True)
    config.stash[MISSING] = Counter()
    if config.option.spill:
        import_platelet()
        from platelet import _engine

        _engine.set_budget(1)


# A test that takes this many seconds is stuck. Polars 2.2.0 can be: once a streaming window spills to disk, every
# thread of its pool may wait for another.
STUCK = 120
STUCK_SPILLING = 400  # each of 40,000 columns goes to a file of its own, and all shards wait for the same disk
STDERR = pytest.StashKey[int]()
RUNNING = Path(__file__).parent.parent / ".cache" / "running"  # .0, .1 ...: the test that each shard is at, for run.py


@pytest.hookimpl(wrapper=True)
def pytest_runtest_protocol(item):
    """Ends the run with a trace of all threads if a test is stuck, since nothing else can stop native code."""
    RUNNING.with_suffix("." + item.config.option.shard.split("/")[0]).write_text(item.nodeid)
    faulthandler.dump_traceback_later(STUCK_SPILLING if item.config.option.spill else STUCK, exit=True, file=item.config.stash[STDERR])
    try:
        return (yield)
    finally:
        faulthandler.cancel_dump_traceback_later()


def _whole_suite(config):
    """Whether this run collected every test, rather than a selection by path or -k."""
    if getattr(config.option, "keyword", ""):
        return False
    tests = Path(__file__).parent.resolve()
    for arg in config.args:
        path, sep, _ = arg.partition("::")
        if sep or Path(path).resolve() != tests:
            return False
    return True


@pytest.hookimpl(tryfirst=True)
def pytest_collection_modifyitems(config, items):
    """Check that no not-yet test has vanished, then keep this shard's part."""
    if _whole_suite(config):
        gone = sorted(NOT_YET - {item.nodeid for item in items})
        if gone:
            raise pytest.UsageError(f"{len(gone)} tests in {NOT_YET_FILE.name} no longer exist, such as {gone[0]}")
    part, parts = map(int, config.option.shard.split("/"))
    # Both sides of a case go to the same shard, which computes the reference once.
    cases = list(dict.fromkeys(_case(item) for item in items))
    mine = set(cases[part::parts])
    dropped = [item for item in items if _case(item) not in mine]
    if dropped:
        items[:] = [item for item in items if _case(item) in mine]
        config.hook.pytest_deselected(items=dropped)


def _case(item):
    return item.nodeid.removesuffix("-platelet]").removesuffix("-polars]")


def report_missing(item):
    """A feature platelet lacks: a skip for random pipelines and tests listed in not_yet.txt, else a failure."""
    try:
        return (yield)
    except Exception as e:
        feature = missing_feature(e)
        if feature is None:
            raise
        item.config.stash[MISSING][feature] += 1
        if item.nodeid in NOT_YET:
            pytest.skip(f"not implemented: {feature}")
        if item.originalname in ("test_fuzz", "test_fuzz_scan"):
            pytest.skip(f"not implemented: {feature}")
        pytest.fail(f"not implemented: {feature}", pytrace=False)


@pytest.hookimpl(wrapper=True)
def pytest_runtest_setup(item):
    return (yield from report_missing(item))


@pytest.hookimpl(wrapper=True)
def pytest_pyfunc_call(pyfuncitem):
    return (yield from report_missing(pyfuncitem))


@pytest.hookimpl(wrapper=True)
def pytest_runtest_call(item):
    result = yield
    if item.nodeid in NOT_YET:
        pytest.fail(f"{item.nodeid} now passes; remove it from {NOT_YET_FILE.name}", pytrace=False)
    return result


def pytest_terminal_summary(terminalreporter, config):
    missing = config.stash[MISSING]
    if missing:
        terminalreporter.section("not implemented in platelet")
        terminalreporter.line(f"{missing.total()} checks stopped at a missing feature:")
        for feature, count in missing.most_common():
            terminalreporter.line(f"{count:6}  {feature}")
    if calls := STREAMING.ordered_calls | IN_MEMORY.ordered_calls:
        terminalreporter.line(f"Polars ran with maintain_order for: {', '.join(sorted(calls))}")
