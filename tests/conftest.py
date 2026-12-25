import faulthandler
import fcntl
import os
from collections import Counter
from pathlib import Path

import pytest

from harness import IN_MEMORY, STREAMING, missing_feature

MISSING = pytest.StashKey[Counter]()
PASSED = pytest.StashKey[set]()

# The tests that platelet has passed, one id per line. A skip in one of them is a failure, so that a
# feature can't quietly go back to "not implemented". The file only grows; remove a line by hand, with a reason.
MUST_PASS_FILE = Path(__file__).parent / "must_pass.txt"
MUST_PASS = frozenset(MUST_PASS_FILE.read_text().splitlines()) if MUST_PASS_FILE.exists() else frozenset()


def pytest_addoption(parser):
    group = parser.getgroup("platelet")
    group.addoption("--strict-platelet", action="store_true", help="a feature platelet lacks is a failure, not a skip")
    group.addoption("--fuzz", type=int, default=150, metavar="N", help="random pipelines to compare (default 150)")
    group.addoption("--fuzz-seed", type=int, default=0, metavar="S", help="seed of the first random pipeline")
    group.addoption("--shard", default="0/1", metavar="I/N", help="run part I of N; tests/run.py runs all parts side by side")
    group.addoption("--add-must-pass", action="store_true", help="add what platelet passes to tests/must_pass.txt")


def pytest_configure(config):
    global CONFIG  # pytest_runtest_logreport isn't given it
    CONFIG = config
    config.addinivalue_line("filterwarnings", "ignore:Comparisons with None")
    config.stash[STDERR] = os.dup(2)  # pytest puts a file there while tests run
    RUNNING.parent.mkdir(exist_ok=True)
    config.stash[MISSING] = Counter()
    config.stash[PASSED] = set()


# A test that takes this many seconds is stuck. Polars 2.2.0 can be: once a streaming window spills to disk, every
# thread of its pool may wait for another.
STUCK = 120
STDERR = pytest.StashKey[int]()
RUNNING = Path(__file__).parent.parent / ".cache" / "running"  # .0, .1 ...: the test that each shard is at, for run.py


@pytest.hookimpl(wrapper=True)
def pytest_runtest_protocol(item):
    """Ends the run with a trace of all threads if a test is stuck, since nothing else can stop native code."""
    RUNNING.with_suffix("." + item.config.option.shard.split("/")[0]).write_text(item.nodeid)
    faulthandler.dump_traceback_later(STUCK, exit=True, file=item.config.stash[STDERR])
    try:
        return (yield)
    finally:
        faulthandler.cancel_dump_traceback_later()


def on_platelet(nodeid):
    """Whether a test judges platelet. Random pipelines change with the generator, so they don't count."""
    return "test_design.py::" in nodeid or "test_pdsh.py::test_pdsh[" in nodeid or "::test_parity[" in nodeid and nodeid.endswith("-platelet]")


@pytest.hookimpl(tryfirst=True)
def pytest_collection_modifyitems(config, items):
    """Check that no must-pass test has vanished, then keep this shard's part."""
    if not any("::" in arg for arg in config.args):
        found = {item.nodeid for item in items}
        files = {nodeid.split("::")[0] for nodeid in found}
        gone = sorted(t for t in MUST_PASS - found if t.split("::")[0] in files)
        if gone:
            raise pytest.UsageError(f"{len(gone)} tests in {MUST_PASS_FILE.name} no longer exist, such as {gone[0]}")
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


def pytest_runtest_logreport(report):
    if report.when == "call" and report.passed and on_platelet(report.nodeid):
        CONFIG.stash[PASSED].add(report.nodeid)


def pytest_sessionfinish(session):
    if not session.config.option.add_must_pass:
        return
    with open(MUST_PASS_FILE, "a+") as f:  # shards take turns
        fcntl.flock(f, fcntl.LOCK_EX)
        f.seek(0)
        known = set(f.read().splitlines())
        f.seek(0)
        f.truncate()
        f.write("".join(f"{line}\n" for line in sorted(known | session.config.stash[PASSED])))


def report_missing(item):
    """Report a feature platelet doesn't have as not implemented: never a pass, and with the flag a failure."""
    try:
        return (yield)
    except Exception as e:
        feature = missing_feature(e)
        if feature is None:
            raise
        item.config.stash[MISSING][feature] += 1
        if item.nodeid in MUST_PASS:
            pytest.fail(f"platelet used to pass this, and now says it lacks: {feature}", pytrace=False)
        if item.config.option.strict_platelet:
            pytest.fail(f"not implemented: {feature}", pytrace=False)
        pytest.skip(f"not implemented: {feature}")


@pytest.hookimpl(wrapper=True)
def pytest_runtest_setup(item):
    return (yield from report_missing(item))


@pytest.hookimpl(wrapper=True)
def pytest_pyfunc_call(pyfuncitem):
    return (yield from report_missing(pyfuncitem))


def pytest_terminal_summary(terminalreporter, config):
    missing = config.stash[MISSING]
    if missing:
        terminalreporter.section("not implemented in platelet")
        terminalreporter.line(f"{missing.total()} checks stopped at a missing feature:")
        for feature, count in missing.most_common():
            terminalreporter.line(f"{count:6}  {feature}")
    if calls := STREAMING.ordered_calls | IN_MEMORY.ordered_calls:
        terminalreporter.line(f"Polars ran with maintain_order for: {', '.join(sorted(calls))}")
