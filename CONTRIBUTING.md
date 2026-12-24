# Contributing to platelet

Thanks for your interest in `platelet`!

## Getting started
1. Fork the repository and create a branch off `main`.
2. Read `DESIGN.md` for the engine architecture and invariants before changing core execution paths.
3. Build the engine and run the tests, which compare every result with Polars. Both must work before you open a pull request.

It takes Clang 16 or later and [Blood](https://github.com/anomalyco/blood) 0.0.22.

```
python build_engine.py     # the engine, into src/platelet
python tests/run.py        # the tests
```

## Pull requests
- Keep PRs focused on one clear change.
- Include tests for bug fixes and new operators or expressions.
- For performance changes, include before/after benchmark numbers and hardware details.
