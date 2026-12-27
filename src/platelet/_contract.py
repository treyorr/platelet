"""Data contracts: what a table should be, and what becomes of the rows that aren't."""

from __future__ import annotations

import os
import sys
from struct import unpack

from . import _engine, _plan
from ._args import a_text, is_expr, refuse
from ._errors import ColumnNotFoundError, DuplicateColumnError, PlateletError, TypeMismatchError
from ._types import Boolean, DataType, Nullable, encode_schema

TYPE_CHECKING = False
if TYPE_CHECKING:
    from typing import Mapping, NamedTuple, TypedDict, Union

    from ._expr import Expr
    from ._frame import DataFrame

    class Counts(TypedDict):
        """How many rows there were and where they went, and for each rule how many rows break it."""

        rows: int
        good: int
        rejected: int
        errors: dict[str, int]
        warnings: dict[str, int]

    class Split(NamedTuple):
        """What `DataFrame.split` returns."""

        good: DataFrame
        rejected: DataFrame
        counts: Counts
else:
    # What `namedtuple` would make, but importing that takes a third as long as importing platelet.
    class Split(tuple):
        __slots__ = ()
        _fields = __match_args__ = ("good", "rejected", "counts")

        good = property(lambda self: self[0])
        rejected = property(lambda self: self[1])
        counts = property(lambda self: self[2])

        def __repr__(self) -> str:
            return "Split(" + ", ".join(f"{n}={v!r}" for n, v in zip(self._fields, self)) + ")"

_read_only = type(type.__dict__)

# Functions that answer null only if something that they got is null.
_PLAIN = frozenset("add sub mul eq ne lt le gt ge and or not neg abs is_between is_in is_null is_not_null is_nan alias str.contains str.starts_with str.ends_with str.len_chars".split())


class Contract:
    """What a table should be: its columns with their types, and rules that every row should follow.

    A column holds no nulls unless its type says `.nullable()`. The rules are conditions that good rows meet, as for `filter`, each under its name. One in `errors` rejects
    the rows that break it, and one in `warnings` only marks them. A rule passes where one of its own columns is null. `reasons` names the two columns that `check` adds."""

    __slots__ = ("columns", "errors", "warnings", "reasons", "_rules", "_split")

    columns: Mapping[str, Union[DataType, Nullable]]
    errors: Mapping[str, Expr]
    warnings: Mapping[str, Expr]
    reasons: tuple[str, str]

    def __init__(self, columns: Mapping[str, Union[DataType, Nullable]], *, errors: Mapping[str, Expr] = {},
                 warnings: Mapping[str, Expr] = {}, reasons: tuple[str, str] = ("_errors", "_warnings")) -> None:
        for what, given, like in (("columns", columns, '{"price": pl.Float64}'), ("errors", errors, '{"price must be positive": pl.col("price") > 0}'),
                                  ("warnings", warnings, '{"price must be positive": pl.col("price") > 0}')):
            if not hasattr(given, "items"):
                raise refuse(what, f"a dict such as {like}", given)
        types, rules = {}, {}
        for name, ty in columns.items():
            a_text("columns", name, "names that are text")
            if not isinstance(ty, (DataType, Nullable)):
                raise refuse(f'the column "{name}"', "a type such as pl.Int64", ty)
            types[name] = ty.dtype if isinstance(ty, Nullable) else ty
            if not isinstance(ty, Nullable):
                rules[f"{name} must not be null"] = _plan.call("is_not_null", [_plan.column(name)])
        schema = encode_schema(types)
        for what, given in (("errors", errors), ("warnings", warnings)):
            for name, rule in given.items():
                if not is_expr(rule):
                    raise refuse(f'the rule "{name}"', 'a condition such as pl.col("price") > 0', rule)
                if not a_text(what, name, "names that are text") or "; " in name:
                    raise ValueError(f'a rule can\'t be called "{name}": names are what tells rules apart, and "; " stands between them')
                if name in rules:
                    raise ValueError(f'two rules are called "{name}"')
                rules[name] = _judged(rule._node, types, schema, name)
            if what == "errors":
                self._split = len(rules)
        if not isinstance(reasons, (tuple, list)):
            raise refuse("reasons", 'two names such as ("_errors", "_warnings")', reasons)
        if len(reasons) != 2 or not all(a_text("reasons", r, "two names") for r in reasons) or reasons[0] == reasons[1]:
            raise ValueError(f"reasons takes two names, one for the errors and one for the warnings, not {reasons!r}")
        for name in reasons:
            if name in types:
                raise DuplicateColumnError(f'the contract has a column "{name}", where the reasons would go\n  give them other names with reasons=')
        self.columns, self.errors, self.warnings, self.reasons = *map(_read_only, map(dict, (columns, errors, warnings))), tuple(reasons)
        self._rules = tuple(rules.items())

    def __repr__(self) -> str:
        counts = [f"{len(some)} {what}{'s' * (len(some) != 1)}" for what, some in (("column", self.columns), ("error", self.errors), ("warning", self.warnings))]
        return f"<platelet.Contract: {', '.join(counts)}>"

    def __setattr__(self, name: str, value: object) -> None:
        if hasattr(self, "_rules"):  # the last one that __init__ sets
            raise AttributeError("a contract can't change; make another one from its columns, errors and warnings")
        object.__setattr__(self, name, value)

    def _fits(self, frame):
        have, gone, wrong = frame.schema, [], []
        for name, ty in self.columns.items():
            ty = ty.dtype if isinstance(ty, Nullable) else ty
            if name not in have:
                gone.append(f'column "{name}" ({ty}) is missing')
            elif have[name] != ty:
                wrong.append(f'column "{name}" is {have[name]}, not {ty}')
        if gone or wrong:
            raise (ColumnNotFoundError if gone else TypeMismatchError)("the frame breaks the contract\n  " + "\n  ".join(gone + wrong))
        for name in self.reasons:
            if name in have:
                raise DuplicateColumnError(f'the frame has a column "{name}" already, where the reasons would go\n  drop it, or give the contract other names in reasons=')

    def _mark(self, frame):
        self._fits(frame)
        return frame._then("with_columns", [_reasons(r, c) for r, c in zip((self._rules[: self._split], self._rules[self._split :]), self.reasons)])

    def _divide(self, frame, good, rejected):
        from ._frame import DataFrame, path_of
        from ._io import scan_csv, scan_parquet

        self._fits(frame)
        mark = "_"
        while any(n.startswith(mark) for n in (*frame.columns, *self.reasons)):
            mark += "_"
        made = [(n, _plan.column(f"{mark}{i}")) for i, (n, _) in enumerate(self._rules)]
        ends = [_plan.column(c) for c in self.reasons]
        if good is None and rejected is None:
            step, options, scan = "split", [], None
        elif good is None or rejected is None:
            raise TypeError("split writes both files or none: give it good= and rejected=, or neither")
        else:
            paths = [path_of("split", p) for p in (good, rejected)]
            kinds = [os.path.splitext(p)[1].lower() for p in paths]
            if kinds[0] != kinds[1] or kinds[0] not in (b".parquet", b".csv"):
                raise ValueError(f"split writes two .parquet files or two .csv files, not {os.fsdecode(paths[0])!r} and {os.fsdecode(paths[1])!r}")
            real = [os.path.realpath(p) for p in paths]
            if real[0] == real[1] or sys.platform == "darwin" and os.fsdecode(real[0]).casefold() == os.fsdecode(real[1]).casefold():
                raise ValueError(f"split needs two files, not {os.fsdecode(good)!r} twice")
            step, options, scan = ("write_parquet", [paths[0], "zstd", paths[1]], scan_parquet) if kinds[0] == b".parquet" else ("write_csv", [paths[0], ",", True, paths[1]], scan_csv)
        ruled = frame._then("with_columns", [_plan.call("alias", [node], [f"{mark}{i}"]) for i, (_, node) in enumerate(self._rules)]) if made else frame
        ruled = ruled._then("with_columns", [_reasons(r, c) for r, c in zip((made[: self._split], made[self._split :]), self.reasons)])
        data, told = _engine.collect(_plan.many(ruled._then(step, [*(r[1] for r in made), *ends], [*options, self._split])._steps))
        rows, bad, *each = unpack(f"<{len(told) // 8}Q", told)
        names = [n for n, _ in self._rules]
        counts = {"rows": rows, "good": rows - bad, "rejected": bad, "errors": dict(zip(names[: self._split], each)), "warnings": dict(zip(names[self._split :], each[self._split :]))}
        if scan:
            return Split((scan(good), scan(rejected), counts))
        both = DataFrame._of(data)
        return Split((both.drop(*self.reasons).head(rows - bad).collect(), both.slice(rows - bad).collect(), counts))


def _reasons(rules, column):
    node = _plan.call("broken", [r[1] for r in rules], [r[0] for r in rules]) if rules else _plan.call("cast", [_plan.constant(None)], ["String", True, ""])
    return _plan.call("alias", [node], [column])


def _judged(node, types, schema, rule):
    """The rule as the engine wants it, where null isn't broken. A null that comes from a null in a column of the rule is the column's own affair. Any other one breaks the rule."""
    from ._frame import fields_of
    from ._show import _Reader

    class Names(_Reader):
        def node(self):
            if self.data[self.at] == 1:
                self.at += 1
                used.append(self.text().decode())
                return used[-1]
            if self.data[self.at] == 3:
                at, self.at = self.at, self.at + 1
                calls.add(self.text().decode())
                self.at = at
            return super().node()

        def literal(self):
            if self.data[self.at] == 0:
                calls.add("null")
            return super().literal()

    used, calls = [], set()
    Names(node).node()
    for name in used:
        if name not in types:
            raise ColumnNotFoundError(f'the rule "{rule}" uses column "{name}", which the contract doesn\'t declare')
    # A wrong rule fails here, and not in the job that uses it.
    try:
        ty = fields_of(_engine.check(schema, _plan.call("select", [_plan.call("alias", [node], ["rule"])])))["rule"]
    except PlateletError as e:
        raise type(e)(f'in the rule "{rule}": {e}') from None
    if ty != Boolean:
        raise TypeMismatchError(f'the rule "{rule}" is {ty}, not a condition such as pl.col("price") > 0')
    if calls <= _PLAIN:
        return node  # null here means that a column is null
    excuse = None
    for name in dict.fromkeys(used):
        null = _plan.call("is_null", [_plan.column(name)])
        excuse = _plan.call("or", [excuse, null]) if excuse else null
    return _plan.call("coalesce", [node, excuse or _plan.constant(False)])


Contract.__module__ = "platelet"
