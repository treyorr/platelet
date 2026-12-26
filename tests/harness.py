"""Runs one query function on Polars and on platelet, and judges the pair.

A case is a function `q(pl, f)`. `pl` is either library and `f` holds its input frames, so both run
the same code. Polars runs first, on both of its engines, and must agree with itself.
"""

import contextlib
import functools
import sys
import tempfile
from dataclasses import dataclass, field
from pathlib import Path
from types import ModuleType
from typing import Any, Callable

import polars
import pyarrow as pa

from compare import Mismatch, compare, compare_values, normalise, to_table
from divergences import AMBIGUITIES, DIVERGENCES
from frames import SHAPES, shaped

SOURCE = Path(__file__).parent.parent / "src"


def import_platelet():
    """The installed package if there is one, else the source tree."""
    try:
        import platelet
    except ModuleNotFoundError:
        sys.path.append(str(SOURCE))
        import platelet
    return platelet


def missing_feature(exc: BaseException) -> str | None:
    """Name the platelet feature whose absence caused `exc`; None if it is any other error.

    An AttributeError counts only when it surfaces in the calling code. One from inside platelet is a bug.
    """
    if isinstance(exc, NotImplementedError):
        return str(exc) or "NotImplementedError"
    if isinstance(exc, ImportError) and exc.name == "platelet" and exc.name_from in (None, "_engine"):
        return "platelet._engine (not built)"
    if not isinstance(exc, AttributeError) or exc.name is None:
        return None
    owner = exc.obj if isinstance(exc.obj, (type, ModuleType)) else type(exc.obj)
    tb = exc.__traceback__
    while tb.tb_next:
        tb = tb.tb_next
    if not _in_platelet(getattr(owner, "__module__", owner.__name__)) or _in_platelet(tb.tb_frame.f_globals.get("__name__", "")):
        return None
    return f"{owner.__name__}.{exc.name}"


def _in_platelet(module: str) -> bool:
    return module.split(".")[0] in ("platelet", "_platelet")


# --- Cases ---------------------------------------------------------------------------------------


@dataclass(frozen=True)
class Raises:
    cls: str  # a platelet class, or the builtin ValueError; "PlateletError" accepts any of its subclasses
    says: tuple[str, ...]  # what the message must contain
    at: str = "call"  # or "collect", for errors that depend on the data


@dataclass(frozen=True, eq=False)
class Case:
    name: str
    query: Callable
    tables: Callable[[], dict[str, pa.Table]]
    approx: dict[str, float] | Callable[[pa.Table], dict] = field(default_factory=dict)  # column -> relative tolerance
    diverges: tuple[str, ...] = ()
    expect: Callable[[Any], Any] | None = None  # Polars' result -> platelet's result
    raises: Raises | None = None  # what platelet raises
    polars_raises: tuple[str, ...] = ()  # the class Polars raises, or one per engine if they differ
    ambiguous: str | None = None  # the entry that explains why Polars' engines disagree

    def __post_init__(self):
        unknown = set(self.diverges) - set(DIVERGENCES)
        assert not unknown, f"{self.name}: no such divergence: {unknown}"
        assert self.ambiguous is None or self.ambiguous in AMBIGUITIES, f"{self.name}: no such ambiguity"
        entry = self.diverges or self.ambiguous
        same_error = self.raises and (self.raises.cls,) == self.polars_raises
        assert entry or same_error or not (self.expect or self.raises), f"{self.name}: a difference needs an entry"
        assert self.expect or self.raises or not entry, f"{self.name}: an entry needs a difference"


CASES: list[Case] = []


def case(name, query, *, shapes=("65",), tables=None, **options):
    """Register `query`, once per shape of the standard frames, or once on its own `tables`."""
    if isinstance(options.get("diverges"), str):
        options["diverges"] = (options["diverges"],)
    if tables is not None:
        tables = {k: v if isinstance(v, pa.Table) else pa.table(v) for k, v in tables.items()}
        CASES.append(Case(name, query, lambda: tables, **options))
        return
    for shape in shapes:
        CASES.append(Case(f"{name}[{shape}]", query, functools.partial(shaped, shape), **options))


def error(name, query, cls, *says, at="call", polars=(), polars_at="collect", diverges=(), **options):
    """platelet raises `cls` naming `says`. `polars` is the class Polars raises; empty if it doesn't."""
    polars = (polars,) if isinstance(polars, str) else tuple(polars)
    diverges = (diverges,) if isinstance(diverges, str) else tuple(diverges)
    if polars and at != polars_at:
        diverges += ("errors-at-the-call",)
    if polars and cls not in polars:
        diverges += ("error-classes",)
    case(name, query, raises=Raises(cls, says, at), polars_raises=polars, diverges=diverges, **options)


def retyped(**types):
    """Expect Polars' values with these dtypes, each of which must differ from Polars'."""

    def expect(table):
        for name, type in types.items():
            i = table.schema.get_field_index(name)
            assert table.schema.field(i).type != type, f"Polars already gives {type} for {name!r}"
            table = table.set_column(i, name, table.column(i).cast(type))
        return table

    return expect


def exactly(**columns):
    """Expect this table, whatever Polars gives."""
    return lambda _: normalise(pa.table(columns))


# --- Libraries -----------------------------------------------------------------------------------


@dataclass
class Outcome:
    result: Any = None
    error: Exception | None = None
    raised_at: str | None = None


class Frames:
    """A case's input: its tables, loaded into a library when first used, and `tmp`, a folder to write to."""

    def __init__(self, tables, load):
        self._tables, self._load, self.tmp = tables, load, None

    def __getattr__(self, name):
        frame = self._load(self._tables[name])
        setattr(self, name, frame)
        return frame


class Library:
    """How to load frames into a library and materialise its results."""

    def __init__(self, pl):
        self.pl = pl
        self._last = None

    def load(self, table):
        return self.pl.from_arrow(table)

    def collect(self, out):
        """A frame as an Arrow table; anything else as it is."""
        if not hasattr(out, "collect"):
            return out
        out = out.collect()
        out.__arrow_c_stream__  # if platelet has none yet, this names it as the missing feature
        return to_table(out)

    def session(self):
        return contextlib.nullcontext()

    def frames(self, tables):
        """Loaded once for a run of cases on the same tables."""
        if self._last is None or self._last._tables is not tables:
            self._last = Frames(tables, self.load)
        return self._last

    def run(self, case: Case) -> Outcome:
        with self.session(), tempfile.TemporaryDirectory() as tmp:
            frames = self.frames(case.tables())
            frames.tmp = Path(tmp)
            try:
                out = case.query(self.pl, frames)
            except Exception as e:
                return Outcome(error=e, raised_at="call")
            try:
                return Outcome(normalise(out) if isinstance(out, pa.Table) else self.collect(out))
            except Exception as e:
                return Outcome(error=e, raised_at="collect")


# platelet promises a row order where Polars does so only on request. Queries can't ask for it, since
# platelet has no maintain_order, so the reference asks on their behalf.
ORDERED = {
    "group_by": {"maintain_order": True},
    "unique": {"maintain_order": True, "keep": "first"},
    "join": {"maintain_order": "left_right"},
    "sort": {"maintain_order": True},
}


class Polars(Library):
    """The reference: lazy, on one engine, with row order requested."""

    def __init__(self, engine):
        super().__init__(polars)
        self.engine = engine
        self.ordered_calls = set()

    def load(self, table):
        return polars.from_arrow(table).lazy()

    def collect(self, out):
        if isinstance(out, polars.LazyFrame):
            out = out.collect(engine=self.engine)
        if not isinstance(out, polars.DataFrame):
            return out
        # pyarrow has no 128-bit integers. Only cases where platelet raises get here with one.
        return to_table(out.with_columns(polars.col(polars.Int128).cast(polars.Decimal(38, 0))))

    @contextlib.contextmanager
    def session(self):
        originals = {name: getattr(polars.LazyFrame, name) for name in ORDERED}

        def ordered(name):
            @functools.wraps(originals[name])
            def method(*args, **kwargs):
                self.ordered_calls.add(name)
                order = {"maintain_order": "right_left"} if name == "join" and "right" in (kwargs.get("how"), *args[3:4]) else ORDERED[name]
                return originals[name](*args, **{**order, **kwargs})

            return method

        with polars.Config():
            polars.Config.set_engine_affinity(self.engine)
            for name in ORDERED:
                setattr(polars.LazyFrame, name, ordered(name))
            try:
                yield
            finally:
                for name, original in originals.items():
                    setattr(polars.LazyFrame, name, original)


STREAMING, IN_MEMORY = Polars("streaming"), Polars("in-memory")


# --- Judgement -----------------------------------------------------------------------------------


class AmbiguousReference(AssertionError):
    """Polars disagrees with itself, so it can't be the reference for this case."""


def same(expected, actual, approx):
    if isinstance(expected, pa.Table) and isinstance(actual, pa.Table):
        compare(expected, actual, approx=approx(expected) if callable(approx) else approx)
    else:
        compare_values(expected, actual)


def reference(case: Case) -> Outcome:
    """Polars' answer, checked across its engines and against what the case says about Polars."""
    first, second = STREAMING.run(case), IN_MEMORY.run(case)
    if case.ambiguous:
        return second if first.error else first
    if first.error or second.error:
        if not case.polars_raises:
            raise first.error or second.error
        raised = tuple(dict.fromkeys(type(o.error).__name__ for o in (first, second)))
        if raised != case.polars_raises:
            raise AmbiguousReference(f"case says Polars raises {case.polars_raises}, but streaming, in-memory raise {raised}")
        if "errors-at-the-call" in case.diverges:
            assert "call" not in (first.raised_at, second.raised_at), "Polars raises at the call too"
        return first
    assert not case.polars_raises, f"Polars no longer raises {case.polars_raises}"
    try:
        same(first.result, second.result, case.approx)
    except Mismatch as e:
        raise AmbiguousReference(f"in-memory differs from streaming: {e}") from None
    return first


def check_divergence_is_real(case: Case, ref: Outcome) -> None:
    """Polars must not already give the platelet result that a case lists as a difference."""
    if case.expect is None or case.ambiguous:
        return  # for an error case, reference() has checked the class, or that Polars doesn't raise
    expected = case.expect(ref.result)
    if ref.error:
        return
    try:
        same(expected, ref.result, case.approx)
    except Mismatch:
        return
    raise AssertionError(f"Polars already gives this result: {case.diverges} is out of date")


def judge(case: Case, ref: Outcome, got: Outcome, error_class: Callable[[str], type]) -> None:
    if case.raises is None:
        if got.error:
            raise got.error
        same(case.expect(ref.result) if case.expect else ref.result, got.result, case.approx)
        return
    want = case.raises
    if got.error is None:
        raise Mismatch(f"expected {want.cls}, got a result")
    if missing_feature(got.error):
        raise got.error
    cls = ValueError if want.cls == "ValueError" else error_class(want.cls)
    if not (isinstance(got.error, cls) if want.cls == "PlateletError" else type(got.error) is cls):
        raise Mismatch(f"expected {want.cls}, got {type(got.error).__name__}: {got.error}") from got.error
    if got.raised_at != want.at:
        raise Mismatch(f"{want.cls} must be raised at the {want.at}, not at the {got.raised_at}")
    for words in want.says:
        if words not in str(got.error):
            raise Mismatch(f"the message doesn't mention {words}: {got.error}")
