"""Data contracts: rules that rows should follow, and what becomes of the rows that don't. Imported only when a frame is checked."""

from __future__ import annotations

import os
import sys
from struct import unpack

from . import _engine, _plan
from ._args import a_compression, a_flag, a_separator, a_text, flat, is_expr, refuse
from ._errors import ColumnNotFoundError, DuplicateColumnError, TypeMismatchError
from ._types import DataType

TYPE_CHECKING = False
if TYPE_CHECKING:
    from ._frame import DataFrame


def check(frame, errors, warnings, schema, errors_column, warnings_column) -> Checked:
    if errors is None and warnings is None and schema is None:
        raise TypeError('check needs something to check, such as frame.check([pl.col("price") > 0])')
    if schema is not None:
        _match(frame.schema, schema)
    errors, warnings = _rules("errors", errors), _rules("warnings", warnings)
    seen = set()
    for name, _ in errors + warnings:
        if name in seen:
            raise ValueError(f'two rules have the name "{name}"; give one another name with .alias()')
        seen.add(name)
    columns = a_text("errors_column", errors_column), a_text("warnings_column", warnings_column)
    if columns[0] == columns[1]:
        raise ValueError(f'errors_column and warnings_column are both "{errors_column}"')
    for kind, name in zip(("errors", "warnings"), columns):
        if name in frame.schema:
            raise DuplicateColumnError(f'the frame has a column "{name}" already, where the reasons would go\n  drop it, or give {kind}_column another name')
    return Checked(frame, errors, warnings, columns)


def _match(have, want):
    if not hasattr(want, "items"):
        raise refuse("schema", 'a dict such as {"name": pl.Int64}', want)
    gone, wrong = [], []
    for name, ty in want.items():
        if not isinstance(ty, DataType):
            raise refuse(f'the schema for column "{name}"', "a type such as pl.Int64", ty)
        if name not in have:
            gone.append(f'column "{name}" ({ty}) is missing')
        elif have[name] != ty:
            wrong.append(f'column "{name}" is {have[name]}, not {ty}')
    if gone or wrong:
        raise (ColumnNotFoundError if gone else TypeMismatchError)("the frame doesn't have the schema that it should have\n  " + "\n  ".join(gone + wrong))


def _rules(what, given):
    """Pairs of a name and a node."""
    if given is None:
        return []
    from ._show import titled

    out = []
    for name, rule in given.items() if hasattr(given, "items") else ((None, r) for r in flat([given])):
        if not is_expr(rule):
            raise refuse(what, 'conditions such as pl.col("price") > 0', rule)
        own, node = titled(rule._node)
        if name is None:
            name = own
        if not a_text(what, name, "names that are text"):
            raise ValueError("a rule can't have an empty name")
        out.append((name, node))
    return out


def _reasons(rules, column):
    """The names of the rules that a row breaks, as an expression."""
    names, nodes = [r[0] for r in rules], [r[1] for r in rules]
    node = _plan.call("broken", nodes, names) if rules else _plan.call("cast", [_plan.constant(None)], ["String", True, ""])
    return _plan.call("alias", [node], [column])


class Checked:
    """What `check` returns: a frame and its rules. Each method runs the query once, except `annotate`, which is lazy."""

    __slots__ = ("_frame", "_errors", "_warnings", "_columns", "_annotated")

    def __init__(self, frame: DataFrame, errors: list, warnings: list, columns: tuple[str, str]) -> None:
        self._frame, self._errors, self._warnings, self._columns = frame, errors, warnings, columns
        self._annotated = frame._then("with_columns", [_reasons(errors, columns[0]), _reasons(warnings, columns[1])])  # reports a wrong rule here

    def annotate(self) -> DataFrame:
        """All rows, with two more columns: the names of the errors that a row has, and of its warnings, as text with "; " in between, or null."""
        return self._annotated

    def split(self) -> tuple[DataFrame, DataFrame, dict]:
        """Run the query and return the good rows, the rejected ones, and the summary. A row is rejected if it has an error, and comes with the two
        columns that `annotate` adds. Good rows are as they were; their warnings are only counted."""
        from ._frame import DataFrame

        data, summary = self._run("split")
        both = DataFrame._of(data)
        good = summary["passed"] + summary["warned"]
        return both.drop(*self._columns).head(good).collect(), both.slice(good).collect(), summary

    def sink_parquet(self, good: str | os.PathLike[str], rejected: str | os.PathLike[str], *, compression: str = "zstd") -> dict:
        """Run the query and write the good rows to one Parquet file and the rejected ones to another, as `split` divides them, without holding them in
        memory. Returns the summary. Both files are always written, and neither if the query fails."""
        return self._sink("sink_parquet", "write_parquet", good, rejected, [a_compression(compression)])

    def sink_csv(self, good: str | os.PathLike[str], rejected: str | os.PathLike[str], *, separator: str = ",", include_header: bool = True) -> dict:
        """The same with CSV files."""
        return self._sink("sink_csv", "write_csv", good, rejected, [a_separator(separator), a_flag("include_header", include_header)])

    def summary(self) -> dict:
        """Run the query and count: "rows", "passed", "warned" (warnings, but no errors), "failed" (errors), and in "errors" and "warnings" how many
        rows break each rule. Keeps no rows."""
        frame, rules = self._ruled()
        count = [_plan.call("len")]
        count += [_plan.call("count", [_reasons(some, "x")]) for some in (rules, rules[: len(self._errors)])]
        count += [_plan.call("sum", [_plan.call("not", [node])]) for _, node in rules]
        rows, broken, failed, *each = frame._then("select", [_plan.call("alias", [c], [str(i)]) for i, c in enumerate(count)]).rows()[0]
        return self._told([rows, broken - failed, failed, *each])

    def _ruled(self):
        """The frame with a column for each rule, and the rules as those columns."""
        rules, mark = self._errors + self._warnings, "_"
        while any(n.startswith(mark) for n in (*self._frame.columns, *self._columns)):
            mark += "_"
        made = [f"{mark}{i}" for i in range(len(rules))]
        frame = self._frame._then("with_columns", [_plan.call("alias", [r[1]], [n]) for r, n in zip(rules, made)]) if rules else self._frame
        return frame, [(r[0], _plan.column(n)) for r, n in zip(rules, made)]

    def _run(self, step, options=()):
        """Ends the plan with a step that divides the rows. Answers what the engine did."""
        frame, rules = self._ruled()
        n = len(self._errors)
        frame = frame._then("with_columns", [_reasons(some, c) for some, c in zip((rules[:n], rules[n:]), self._columns)])
        frame, counts = _engine.collect(_plan.many(frame._then(step, [*(r[1] for r in rules), *map(_plan.column, self._columns)], [*options, n])._steps))
        return frame, self._told(unpack(f"<{len(counts) // 8}Q", counts))

    def _sink(self, what, step, good, rejected, options):
        from ._frame import path_of

        good, rejected = path_of(what, good), path_of(what, rejected)
        real = [os.path.realpath(p) for p in (good, rejected)]
        if real[0] == real[1] or sys.platform == "darwin" and os.fsdecode(real[0]).casefold() == os.fsdecode(real[1]).casefold():
            raise ValueError(f"{what} needs two files, one for good rows and one for rejected ones, not {os.fsdecode(good)!r} twice")
        return self._run(step, [good, *options, rejected])[1]

    def _told(self, counts):
        rows, warned, failed, *each = counts
        n = len(self._errors)
        errors, warnings = ({r[0]: c for r, c in zip(rules, some)} for rules, some in ((self._errors, each[:n]), (self._warnings, each[n:])))
        return {"rows": rows, "passed": rows - warned - failed, "warned": warned, "failed": failed, "errors": errors, "warnings": warnings}

    def __repr__(self) -> str:
        n, m = len(self._errors), len(self._warnings)
        return f"<platelet.Checked: {n} rule{'s' * (n != 1)} for errors and {m} for warnings; call .annotate(), .split(), .sink_parquet(...), .sink_csv(...) or .summary()>"


Checked.__module__ = "platelet"
