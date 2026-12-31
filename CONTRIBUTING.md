# Contributing to platelet

Thanks for your interest in `platelet`!

## Getting started
1. Fork the repository and create a branch off `main`.
2. Read `DESIGN.md` for the engine architecture and invariants before changing core execution paths.
3. Build the engine and run the tests, which compare every result with Polars. Both must work before you open a pull request.

It takes Clang 16 or later and [Blood](https://github.com/anomalyco/blood) 0.0.24, on macOS 15 (Apple silicon), Linux (x86-64-v3 or ARMv8.2 with
dot product) or Windows (x86-64-v3). On Linux, LLD makes a smaller library if it is installed. On Windows, Blood also needs `lld-link`, the C++ Build Tools of
Visual Studio and the Windows SDK.

```
python build_engine.py     # the engine, into src/platelet
python tests/run.py        # the tests
```

CI runs them on all platforms, with the limits of `tests/guard.py`, a fuzzer (`.github/scripts/fuzz.py`) and a build with sanitizers
(`PLATELET_SANITIZE=1`). A release is a tag `v<version>`, the same version as in `pyproject.toml` and `platelet.__version__`.

A test that stops at a feature platelet doesn't have yet fails, unless its test id is listed in `tests/not_yet.txt`, where it is skipped instead.
The list only shrinks: remove an id in the same change that implements or removes its test. Random pipelines (`tests/fuzz.py`) still count
missing features without failing on them.

## Pull requests
- Keep PRs focused on one clear change.
- Include tests for bug fixes and new operators or expressions.
- For performance changes, include before/after benchmark numbers and hardware details.
