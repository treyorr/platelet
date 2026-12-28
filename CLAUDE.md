# platelet

DataFrame library: Python API in `src/platelet`, engine in Blood under `engine/`, C glue in `csrc/`.
`DESIGN.md` holds the decisions and the reasons. Change it in the same commit as the behaviour.

## Commands

- Blood: `~/.blood/bin/blood` (0.0.24, pinned). Load the `blood` skill before writing `.blood` files.
- Python: `.venv/bin/python`. Build the engine: `.venv/bin/python build_engine.py`
- Tests: `.venv/bin/python tests/run.py` (four processes, any pytest option; `--spill` sends all that rests to disk). Before a milestone also `tests/mutate.py`, which plants known bugs and reports any that the suite misses.
- Benchmark: `lockf -k .cache/bench.lock .venv/bin/python bench/run.py`. The lock stops parallel runs from disturbing each other.

## Invariants

- Only `engine/ffi` and `csrc/` handle raw addresses. No other Blood package declares FFI or uses `std.Unsafe`.
- Bad input fails with a typed error. A trap leaks memory, so a trap that a user or a file can reach is a bug.
- What a worker hands over rests (`base.rest`), or it can never go to disk. Nobody writes to it after that: check with an engine built with `PLATELET_STRICT_REST=1` and `tests/run.py --spill`.
- Operators work on slices. `Shared` appears only in frames that Python can hold.
- `engine/exec/functions.blood` is the one table of function names, roles and arity. Type rules are in `engine/exec/lower.blood`, kernels in `engine/scalar` and `engine/rows`.
- Results don't depend on the thread count, float sums and row order included.
- A result that differs from Polars is either listed in `tests/divergences.py` or a bug.
- Never weaken a test or a benchmark to make platelet look better. Compare with Polars' streaming engine on all threads, and check the output before reporting a time.

## Blood traps we have hit

- A syntax error in any package blocks `blood test` in all of them; a type error doesn't.
- `blood check` accepts code that `blood build` refuses (`UseUninit`). Always build.
- `from` names only what the result really borrows, or callers are refused (`live_view`). A generic struct with many fields counts as borrowing from every argument: split it.
- An owner is freed after its last use, not at the end of its scope. Keep it alive while its address is in use.
- Checked integer `+=` doesn't vectorize. In kernels use `wrapping_*` and detect overflow separately.
- `std.Unsafe` pointer access is slower than a checked slice.
- Running `strip` on the built extension breaks its signature, and macOS kills the process.
