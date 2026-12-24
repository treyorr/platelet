"""Random pipelines, as source text, so that a failure prints as a script that reproduces it.

The generator stays where both libraries promise the same answer: it casts counts to Int64, turns NaN
into null before max, and keeps integers small. The deliberate differences have cases of their own.
"""

import datetime as dt
import random
from dataclasses import dataclass, field, replace

import pyarrow as pa

from harness import Case, missing_feature

# Column kinds. "approx" is a float that may carry rounding: it is kept, but never computed with.
KINDS = {"id": "int", "k": "int", "a": "int", "f": "float", "s": "str", "b": "bool", "d": "date"}
TYPES = {"int": pa.int64(), "float": pa.float64(), "str": pa.string(), "bool": pa.bool_(), "date": pa.date32()}
VALUES = {
    "int": [None, -7, -1, 0, 1, 2, 3, 20],
    "float": [None, float("nan"), -1.5, 0.0, 0.25, 0.5, 3.0],  # sums of these are exact
    "str": [None, "", "a", "b", "ab", "é", "longer than twelve bytes"],
    "bool": [None, True, False],
    "date": [None, dt.date(1969, 12, 31), dt.date(2024, 2, 29), dt.date(2024, 3, 1)],
}


@dataclass(frozen=True)
class Program:
    seed: int
    steps: tuple[str, ...]
    tables: dict = field(hash=False)
    approx: frozenset

    def source(self):
        return "\n".join(("f = t", *self.steps))

    def case(self) -> Case:
        scope_steps = compile(self.source(), f"<seed {self.seed}>", "exec")

        def query(pl, f):
            scope = {"pl": pl, "t": f.t, "r": f.r, "dt": dt, "nan": float("nan")}
            exec(scope_steps, scope)
            return scope["f"]

        def approx(result):  # shrinking may have removed the step that made a column approximate
            return {f.name: 1e-9 for f in result.schema if f.name in self.approx and pa.types.is_floating(f.type)}

        return Case(f"fuzz {self.seed}", query, lambda: self.tables, approx=approx)


def generate(seed) -> Program:
    return _Generator(seed).program()


class _Generator:
    def __init__(self, seed):
        self.seed = seed
        self.rng = random.Random(seed)
        self.fresh = 0

    def program(self):
        rng = self.rng
        self.schema = dict(KINDS)
        steps = [rng.choice(self.STEPS)(self) for _ in range(rng.randint(1, 6))]
        tables = {"t": self.table(rng.choice([0, 1, 3, 20, 65, 300])), "r": self.table(rng.choice([0, 1, 5, 12]))}
        approx = frozenset(c for c, kind in self.schema.items() if kind == "approx")
        return Program(self.seed, tuple(steps), tables, approx)

    def table(self, rows):
        columns = {name: pa.array(self.rng.choices(VALUES[kind], k=rows), TYPES[kind]) for name, kind in KINDS.items()}
        columns["id"] = pa.array(range(rows), pa.int64())
        return pa.table(columns)

    def name(self):
        self.fresh += 1
        return f"c{self.fresh}"

    def columns(self, *kinds):
        return [c for c, kind in self.schema.items() if (kind in kinds if kinds else kind != "approx")]

    def keys(self, most=2):
        usable = self.columns()
        return self.rng.sample(usable, min(len(usable), self.rng.randint(1, most)))

    def literal(self, kind):
        value = self.rng.choice([v for v in VALUES[kind] if v is not None and v == v])
        return f"dt.date({value.year}, {value.month}, {value.day})" if kind == "date" else repr(value)

    # Expressions

    def predicate(self, depth=0):
        rng = self.rng
        if depth < 2 and rng.random() < 0.3:
            return f"({self.predicate(depth + 1)} {rng.choice('&|')} {self.predicate(depth + 1)})"
        if rng.random() < 0.1:
            return f"(~{self.predicate(depth + 1)})"
        name = rng.choice(self.columns() or ["id"])
        kind = self.schema.get(name)
        column = f'pl.col("{name}")'
        if kind is None or rng.random() < 0.15:
            return f"{column}.is_null()" if kind else "pl.lit(True)"
        if kind == "bool":
            return column
        if rng.random() < 0.2:
            return f"{column}.is_in([{self.literal(kind)}, {self.literal(kind)}])"
        same = [c for c in self.columns(kind) if c != name]
        other = f'pl.col("{rng.choice(same)}")' if same and rng.random() < 0.3 else self.literal(kind)
        return f"({column} {rng.choice(['==', '!=', '<', '<=', '>', '>='])} {other})"

    def expression(self):
        """Returns (source, kind)."""
        rng = self.rng
        name = rng.choice(self.columns() or ["id"])
        kind, column = self.schema.get(name), f'pl.col("{name}")'
        if kind is None:
            return "pl.lit(True)", "bool"
        options = [
            (f"{column}.shift({rng.choice([-2, 1, 3])})", kind),
            (f"{column}.fill_null({self.literal(kind)})", kind),
            (f"{column}.is_null()", "bool"),
            (self.predicate(), "bool"),
            (f"pl.when({self.predicate()}).then({column}).otherwise(pl.lit({self.literal(kind)}))", kind),
        ]
        if kind == "int":
            other = f'pl.col("{rng.choice(self.columns("int"))}")'
            options += [
                (f"({column} {rng.choice('+-*')} {other}) % 1000", "int"),
                (f"{column} // {rng.choice([other, '3', '-2'])}", "int"),
                (f"{column} / 4", "approx"),
                (f"{column}.abs()", "int"),
                (f"{column}.cum_sum() % 1000", "int"),
                (f"{column}.cast(pl.String)", "str"),
            ]
        if kind == "float":
            options += [(f"{column}.fill_nan(None)", "float"), (f"{column}.is_nan()", "bool"), (f"({column} + 0.5)", "float")]
        if kind == "str":
            options += [(f"{column}.str.to_uppercase()", "str"), (f"{column}.str.slice(1, 2)", "str"),
                        (f"{column}.str.len_chars().cast(pl.Int64)", "int"), (f'{column}.str.contains("a")', "bool")]
        if kind == "date":
            options += [(f"{column}.dt.year().cast(pl.Int64)", "int"), (f'{column}.dt.truncate("1mo")', "date")]
        source, result = rng.choice(options)
        if rng.random() < 0.15 and self.columns():
            aggregate, result = self.aggregate()
            source = f'({aggregate}).over("{rng.choice(self.columns())}")'
        return source, result

    def aggregate(self):
        rng = self.rng
        name = rng.choice(self.columns() or ["id"])
        kind, column = self.schema.get(name), f'pl.col("{name}")'
        options = [("pl.len().cast(pl.Int64)", "int")]
        if kind:
            clean = f"{column}.fill_nan(None)" if kind == "float" else column
            options += [(f"{column}.count().cast(pl.Int64)", "int"), (f"{column}.n_unique().cast(pl.Int64)", "int"),
                        (f"{clean}.min()", kind), (f"{clean}.max()", kind), (f"{column}.first()", kind), (f"{column}.last()", kind)]
        if kind == "int":
            options += [(f"{column}.sum() % 1000", "int")]
        if kind in ("int", "float"):
            options += [(f"{column}.sum()", "approx") if kind == "float" else (f"{column}.sum() % 1000", "int"),
                        (f"{column}.mean()", "approx"), (f"{column}.median()", "approx")]
        return rng.choice(options)

    # Steps. Each returns a line of source and updates the schema.

    def filter(self):
        return f"f = f.filter({self.predicate()})"

    def with_columns(self):
        source, kind = self.expression()
        name = self.rng.choice([self.name(), self.rng.choice(list(self.schema))])
        self.schema[name] = kind
        return f'f = f.with_columns(({source}).alias("{name}"))'

    def select(self):
        kept = self.rng.sample(list(self.schema), self.rng.randint(1, len(self.schema)))
        self.schema = {c: self.schema[c] for c in kept}
        return f"f = f.select({', '.join(map(repr, kept))})"

    def group_by(self):
        keys = self.keys()
        if not keys:
            return "f = f.head(10)"
        schema, aggregates = {k: self.schema[k] for k in keys}, []
        for _ in range(self.rng.randint(1, 3)):
            source, kind = self.aggregate()
            name = self.name()
            schema[name] = kind
            aggregates.append(f'({source}).alias("{name}")')
        self.schema = schema
        return f"f = f.group_by({', '.join(map(repr, keys))}).agg({', '.join(aggregates)})"

    def sort(self):
        keys = self.keys() or ["id"]
        if keys == ["id"] and "id" not in self.schema:
            return "f = f.head(10)"
        directions = [self.rng.random() < 0.5 for _ in keys]
        return f"f = f.sort({', '.join(map(repr, keys))}, descending={directions}, nulls_last={self.rng.random() < 0.5})"

    def unique(self):
        return f"f = f.unique({self.keys()!r})" if self.columns() else "f = f.head(10)"

    def slice(self):
        return f"f = f.{self.rng.choice(['head(7)', 'tail(7)', 'slice(2, 9)', 'slice(-9, 4)', 'head(0)'])}"

    def join(self):
        candidates = [c for c in self.columns() if self.schema[c] in ("int", "str", "date", "bool")]
        if not candidates:
            return "f = f.head(10)"
        left = self.rng.choice(candidates)
        right = self.rng.choice([c for c, kind in KINDS.items() if kind == self.schema[left]])
        how = self.rng.choice(["inner", "left", "full", "semi", "anti"])
        key, value = self.name(), self.name()
        payload = self.rng.choice(list(KINDS))
        if how == "full":
            self.schema[key] = KINDS[right]
        if how in ("inner", "left", "full"):
            self.schema[value] = KINDS[payload]
        return (f'f = f.join(r.select(pl.col("{right}").alias("{key}"), pl.col("{payload}").alias("{value}")), '
                f'left_on="{left}", right_on="{key}", how="{how}")')

    def concat(self):
        return "f = pl.concat([f, f.head(5)])"

    STEPS = [filter, filter, with_columns, with_columns, with_columns, select, group_by, group_by, sort, unique, slice, join, join, concat]


# --- Shrinking -----------------------------------------------------------------------------------


def explain_failure(program: Program, check) -> None:
    """Run `check`; if it fails, fail with the seed and the smallest program and data that still do."""
    try:
        return check(program.case())
    except Exception as e:
        if missing_feature(e):
            raise
        failure = e
    kind = type(failure)

    def still_fails(candidate):
        try:
            check(candidate.case())
        except kind as e:
            return missing_feature(e) is None
        except Exception:
            return False
        return False

    smallest = shrink(program, still_fails)
    raise AssertionError(f"{kind.__name__}: {failure}\n\nseed {program.seed}, shrunk to:\n\n{script(smallest)}") from None


def shrink(program, still_fails):
    progress = True
    while progress:
        progress = False
        for candidate in _smaller(program):
            if still_fails(candidate):
                program, progress = candidate, True
                break
    return program


def _smaller(program):
    for i in range(len(program.steps)):
        yield replace(program, steps=program.steps[:i] + program.steps[i + 1:])
    for name, table in program.tables.items():
        half = table.num_rows // 2
        for part in ([table.slice(0, half), table.slice(half)] if half else []) + (
            [pa.concat_tables([table.slice(0, i), table.slice(i + 1)]) for i in range(table.num_rows)] if table.num_rows <= 12 else []
        ):
            yield replace(program, tables={**program.tables, name: part})


def script(program) -> str:
    data = "\n".join(
        f"{name} = pl.DataFrame({table.to_pydict()!r}, schema={{{', '.join(f'{c!r}: pl.{_dtype(table[c].type)}' for c in table.column_names)}}})"
        for name, table in program.tables.items()
    )
    return f"import datetime\nimport datetime as dt\nimport polars as pl  # or platelet\n\nnan = float('nan')\n{data}\n{program.source()}\nprint(f.lazy().collect())"


def _dtype(type):
    return {pa.int64(): "Int64", pa.float64(): "Float64", pa.string(): "String", pa.bool_(): "Boolean", pa.date32(): "Date"}[type]
