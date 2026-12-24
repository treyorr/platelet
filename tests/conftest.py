from collections import Counter

import pytest

from harness import IN_MEMORY, STREAMING, missing_feature

MISSING = pytest.StashKey[Counter]()


def pytest_addoption(parser):
    group = parser.getgroup("platelet")
    group.addoption("--strict-platelet", action="store_true", help="a feature platelet lacks is a failure, not a skip")
    group.addoption("--fuzz", type=int, default=150, metavar="N", help="random pipelines to compare (default 150)")
    group.addoption("--fuzz-seed", type=int, default=0, metavar="S", help="seed of the first random pipeline")


def pytest_configure(config):
    config.stash[MISSING] = Counter()


def report_missing(item):
    """Report a feature platelet doesn't have as not implemented: never a pass, and with the flag a failure."""
    try:
        return (yield)
    except Exception as e:
        feature = missing_feature(e)
        if feature is None:
            raise
        item.config.stash[MISSING][feature] += 1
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
