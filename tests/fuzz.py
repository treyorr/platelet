"""Random pipelines, as source text, so that a failure prints as a script that reproduces it.

The generator stays where both libraries promise the same answer: it casts counts to Int64, turns NaN
into null before max, and keeps integers small. The deliberate differences have cases of their own.

generate() makes pipelines of every operation on small frames. generate_scan() makes only filters and one
group_by, but on Parquet files of any layout, with hostile values and up to 300,000 rows.
"""

import datetime as dt
import functools
import random
import re
import time
from dataclasses import dataclass, field, replace

import polars
import pyarrow as pa
import pyarrow.parquet as pq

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
    layout: dict | None = field(default=None, hash=False)  # write_table options, or {} for Polars' own writer
    cuts: tuple[float, ...] = ()  # where a file ends and the next begins, as shares of the rows
    held: bool = False  # the files are bytes in memory

    def files(self):
        t = self.tables["t"]
        edges = [0, *(int(c * t.num_rows) for c in self.cuts), t.num_rows]
        return [t.slice(a, b - a) for a, b in zip(edges, edges[1:])]

    def source(self):
        return "\n".join(("f = t", *self.steps))

    @functools.cached_property
    def case(self) -> Case:
        scope_steps = compile(self.source(), f"<seed {self.seed}>", "exec")

        def query(pl, f):
            scope = {"pl": pl, "dt": dt, "nan": float("nan"), "inf": float("inf")}
            if self.layout is None:
                scope |= {"t": f.t, "r": f.r}
            else:
                paths = [f.tmp / f"{i}.parquet" for i in range(len(self.cuts) + 1)]
                for path, part in zip(paths, self.files()):
                    write(part, path, self.layout)
                files = [path.read_bytes() for path in paths] if self.held else paths
                scope["t"] = pl.scan_parquet(files if self.cuts else files[0])
            exec(scope_steps, scope)
            return scope["f"]

        def approx(result):  # shrinking may have removed the step that made a column approximate
            return {f.name: 1e-9 for f in result.schema if f.name in self.approx and pa.types.is_floating(f.type)}

        return Case(f"fuzz {self.seed}", query, lambda: self.tables, approx=approx)


def write(table, path, layout):
    if layout:
        pq.write_table(table, path, **layout)
    else:
        polars.from_arrow(table).write_parquet(path)


@functools.lru_cache(maxsize=1)  # both sides of a test ask for the same one
def generate(seed) -> Program:
    return _Generator(seed).program()


class _Generator:
    def __init__(self, seed):
        self.seed = seed
        self.rng = random.Random(seed)
        self.fresh = 0
        self.past = []
        self.constant = set()  # columns that repeat one value

    def program(self):
        rng = self.rng
        self.schema = dict(KINDS)
        steps = [rng.choice(self.STEPS)(self) for _ in range(rng.randint(1, 8))]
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
        name = rng.choice(self.columns() or [None])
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
        name = rng.choice(self.columns() or [None])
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
        elif rng.random() < 0.08:
            running = [(f"{column}.shift({rng.choice([-1, 2])})", kind), (f'{column}.rank("ordinal").cast(pl.Int64)', "int")] if kind != "float" else [(f"{column}.shift(1)", kind)]
            if kind == "int":
                running.append((f"{column}.cum_sum() % 1000", "int"))
            source, result = rng.choice(running)
            source = f'({source}).over("{rng.choice(self.columns())}")'
        elif kind == "int" and rng.random() < 0.08:
            size = rng.choice([1, 2, 5, 100])
            call = rng.choice(["cum_min()", "cum_max()", "forward_fill()", "backward_fill(2)", f"rolling_{rng.choice(['sum', 'min', 'max'])}({size}, min_samples=1, center={rng.random() < 0.3})"])
            where = rng.choice(["", f'.over("{rng.choice(self.columns())}")'])
            source, result = f"({column}.{call}{where}) % 1000", "int"
        elif rng.random() < 0.08:
            source, result = self.aggregate()
        return source, result

    def aggregate(self):
        rng = self.rng
        name = rng.choice(self.columns() or [None])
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
        numbers = self.columns("int", "float")
        if numbers and self.rng.random() < 0.15:
            name = self.rng.choice(numbers)
            column = f'pl.col("{name}")' + ".fill_nan(None)" * (self.schema[name] == "float")
            return f"f = f.filter({column} {self.rng.choice(['<', '<=', '>=', '!='])} {column}.{self.rng.choice(['mean', 'max', 'first'])}())"
        return f"f = f.filter({self.predicate()})"

    def with_columns(self):
        source, kind = self.expression()
        # Now and then the words of an earlier step, which mean something else by now.
        again = [(s, k) for s, k, names in self.past if all(self.schema.get(c) == of for c, of in names.items())]
        if again and self.rng.random() < 0.5:
            source, kind = self.rng.choice(again)
        self.past.append((source, kind, {c: self.schema.get(c) for c in re.findall(r'"(\w+)"', source)}))
        name = self.rng.choice([self.name(), self.rng.choice(list(self.schema))])
        self.schema[name] = kind
        whole = ".over(" not in source and re.search(r"\.(min|max|first|last|sum|mean|median|count|n_unique)\(\)", source)
        constant = whole or set(re.findall(r'pl\.col\("(\w+)"\)', source)) <= self.constant
        (self.constant.add if constant else self.constant.discard)(name)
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
        self.constant.clear()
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
        # Polars gives the pairs in another order if the key is constant: join-order-with-a-constant-key.
        candidates = [c for c in self.columns() if self.schema[c] in ("int", "str", "date", "bool") and c not in self.constant]
        if not candidates:
            return "f = f.head(10)"
        left = self.rng.choice(candidates)
        right = self.rng.choice([c for c, kind in KINDS.items() if kind == self.schema[left]])
        how = self.rng.choice(["inner", "left", "right", "full", "semi", "anti"])
        key, value = self.name(), self.name()
        payload = self.rng.choice(list(KINDS))
        if how == "right":
            del self.schema[left]
        if how in ("right", "full"):
            self.schema[key] = KINDS[right]
        if how in ("inner", "left", "right", "full"):
            self.schema[value] = KINDS[payload]
        return (f'f = f.join(r.select(pl.col("{right}").alias("{key}"), pl.col("{payload}").alias("{value}")), '
                f'left_on="{left}", right_on="{key}", how="{how}")')

    def rejoin(self):
        """A join with what the same frame comes to, which is run once."""
        keys = [c for c in self.columns() if self.schema[c] in ("int", "str", "date", "bool")]
        numbers = self.columns("int")
        if not keys or not numbers:
            return "f = f.head(10)"
        key, name = self.rng.choice(keys), self.name()
        how = self.rng.choice(["inner", "left", "semi", "anti"])
        some = f".filter({self.predicate()})" if self.rng.random() < 0.4 else ""
        aggregate = f'pl.col("{self.rng.choice(numbers)}").{self.rng.choice(["max", "min"])}().alias("{name}")'
        if how in ("inner", "left"):
            self.schema[name] = "int"
        return f'f = f.join(f{some}.group_by("{key}").agg({aggregate}), on="{key}", how="{how}")'

    def concat(self):
        return "f = pl.concat([f, f.head(5)])"

    STEPS = [filter, filter, with_columns, with_columns, with_columns, select, group_by, group_by, sort, unique, slice, join, join, rejoin, concat]


# --- Scans ---------------------------------------------------------------------------------------

INTS = [0, 1, -1, 7, 2**53, 2**53 + 1, -(2**53) - 1, 2**62, 2**63 - 1, -(2**63)]
FLOATS = [0.0, 1.0, -1.0, 0.5, float("nan"), float("inf"), -float("inf"), 2.0**53, -(2.0**63), 1e300, 5e-324]
TEXTS = ["", "\0", "a", "a\0", "abcd", "abcdefghijkl", "abcdefghijklm", "abcdefghijkln", "abcdefghijklmnopqrstuvwx",
         "abcdefghijklmnopqrstuvwy", "é", "日本", "日本語日本語日", "x" * 200, "x" * 199 + "y"]
SCAN_COLUMNS = {"i": "int", "f": "float", "s": "str", "n": "small", "x": "exact"}


@functools.lru_cache(maxsize=1)
def generate_scan(seed) -> Program:
    return _ScanGenerator(random.Random(seed)).program(seed)


class _ScanGenerator:
    def __init__(self, rng):
        self.rng = rng

    def program(self, seed):
        rng = self.rng
        rows = rng.choices([0, 1, 63, 65, 1000, 5000, 20_000, 300_000], [1, 1, 2, 2, 6, 6, 2, 1])[0]
        self.pools = {}
        table = pa.table({name: self.column(name, kind, rows) for name, kind in {**SCAN_COLUMNS, "k": rng.choice(["int", "str"])}.items()})
        steps = [f"f = f.filter({self.predicate()})" for _ in range(rng.choice([0, 1, 1, 2]))]
        steps.append(f"f = f.group_by('k').agg({', '.join(self.aggregates())})")
        layout = {} if rng.random() < 0.2 else {
            "row_group_size": rng.choice([7, 100, 3000, 10**7] if rows <= 5000 else [3000, 33_333, 10**7]),
            "compression": rng.choice(["none", "snappy", "zstd", "gzip"]),
            "data_page_version": rng.choice(["1.0", "2.0"]),
            "data_page_size": rng.choice([64, 1000, 20_000, 2**20]),
            "write_batch_size": rng.choice([1, 10, 1024]) if rows <= 5000 else 1024,
            "use_dictionary": rng.choice([True, True, False, ["k"], ["i", "f"]]),
            "dictionary_pagesize_limit": rng.choice([1, 200, 5000, 2**20]),
        }
        return Program(seed, tuple(steps), {"t": table}, frozenset({"mean_n", "mean_x"}), layout, tuple(sorted(rng.random() for _ in range(rng.choice([0, 0, 1, 2, 9])))), rng.random() < 0.2)

    def column(self, name, kind, rows):
        rng = self.rng
        distinct = rng.choice([1, 2, 30, 300, max(1, rows // 3), 3 * rows + 1])
        make = {
            "int": lambda: rng.choice(INTS) if rng.random() < 0.3 else rng.randrange(-distinct, distinct),
            "float": lambda: rng.choice(FLOATS) if rng.random() < 0.4 else rng.uniform(-10, 10),
            "str": lambda: rng.choice(TEXTS) if rng.random() < 0.4 else "prefix-long-" * rng.randrange(3) + str(rng.randrange(2 * distinct)),
            "small": lambda: rng.randrange(-1000, 1000),
            "exact": lambda: rng.randrange(-1000, 1000) / 4,  # so that sums are exact in any order
        }[kind]
        self.pools[name] = pool = [make() for _ in range(distinct)]
        shape = rng.choice(["cycle", "runs", "random", "random"])
        if shape == "cycle":
            values = [pool[i % distinct] for i in range(rows)]
        elif shape == "runs":
            values = [v for v in rng.choices(pool, k=rows // 20 + 1) for _ in range(rng.randrange(20, 60))][:rows]
        else:
            values = rng.choices(pool, k=rows)
        nulls = rng.choice([0, 0, 0.05, 0.5, 0.97, 1])
        if nulls and rng.random() < 0.3:  # in one stretch
            start, stop = sorted((rng.randrange(rows + 1), rng.randrange(rows + 1)))
            values[start:stop] = [None] * (stop - start)
        elif nulls:
            values = [None if rng.random() < nulls else v for v in values]
        types = {"int": pa.int64(), "small": pa.int64(), "str": rng.choice([pa.string(), pa.large_string()])}
        return pa.array(values, types.get(kind, pa.float64()))

    def predicate(self, depth=0):
        rng = self.rng
        if depth < 3 and rng.random() < 0.5:
            return f"({self.predicate(depth + 1)} {rng.choice('&|')} {self.predicate(depth + 1)})"
        name = rng.choice([*SCAN_COLUMNS])
        special = {"int": INTS + [2.5, -7.5], "float": FLOATS + [0, 1, -1], "str": TEXTS}.get(SCAN_COLUMNS[name], [0, 2.5, -7])
        value = rng.choice(self.pools[name] if rng.random() < 0.6 else special)
        op = rng.choice(["==", "!=", "<", "<=", ">", ">="])
        return f'(pl.col("{name}") {op} {value!r})' if rng.random() < 0.7 else f'(pl.lit({value!r}) {op} pl.col("{name}"))'

    def aggregates(self):
        """Sums and means of the two columns that can't overflow or round, and the rest of any column."""
        options = []
        for name in ("n", "x"):
            options += [f'pl.col("{name}").{agg}().alias("{agg}_{name}")' for agg in ("sum", "mean", "min", "max")]
        options += ['pl.col("i").min().alias("min_i")', 'pl.col("i").max().alias("max_i")', 'pl.col("f").min().alias("min_f")']
        return self.rng.sample(options, self.rng.randint(1, 6))


# --- Shrinking -----------------------------------------------------------------------------------


def explain_failure(program: Program, check) -> None:
    """Run `check`; if it fails, fail with the seed and the smallest program and data that still do."""
    try:
        return check(program.case)
    except Exception as e:
        if missing_feature(e):
            raise
        failure = e
    kind = type(failure)

    def still_fails(candidate):
        try:
            check(candidate.case)
        except kind as e:
            return missing_feature(e) is None
        except Exception:
            return False
        return False

    smallest = shrink(program, still_fails)
    raise AssertionError(f"{kind.__name__}: {failure}\n\nseed {program.seed}, shrunk to:\n\n{script(smallest)}") from None


def shrink(program, still_fails, seconds=15):
    """The smallest failing program found in the time allowed."""
    stop, progress = time.monotonic() + seconds, True
    while progress:
        progress = False
        for candidate in _smaller(program):
            if time.monotonic() > stop:
                return program
            if still_fails(candidate):
                program, progress = candidate, True
                break
    return program


def _smaller(program):
    for i in range(len(program.cuts)):
        yield replace(program, cuts=program.cuts[:i] + program.cuts[i + 1:])
    for i in range(len(program.steps)):
        yield replace(program, steps=program.steps[:i] + program.steps[i + 1:])
    for name, table in program.tables.items():
        half = table.num_rows // 2
        for part in ([table.slice(0, half), table.slice(half)] if half else []) + (
            [pa.concat_tables([table.slice(0, i), table.slice(i + 1)]) for i in range(table.num_rows)] if table.num_rows <= 12 else []
        ):
            yield replace(program, tables={**program.tables, name: part})


def script(program) -> str:
    if program.layout is not None:
        table = program.tables["t"]
        files = f"  # cut at {program.cuts}, {'in memory' if program.held else 'on disk'}"
        types = ", ".join(f"{c!r}: pa.{table[c].type}()".replace("pa.double", "pa.float64") for c in table.column_names)
        save = f"pq.write_table(t, 't.parquet', **{program.layout!r})" if program.layout else "pl.from_arrow(t).write_parquet('t.parquet')"
        return (f"import polars as pl  # or platelet\nimport pyarrow as pa, pyarrow.parquet as pq\n\nnan, inf = float('nan'), float('inf')\n"
                f"t = pa.table({table.to_pydict()!r}, schema=pa.schema({{{types}}}))\n{save}{files}\nt = pl.scan_parquet('t.parquet')\n"
                f"{program.source()}\nprint(f.collect())")
    data = "\n".join(
        f"{name} = pl.DataFrame({table.to_pydict()!r}, schema={{{', '.join(f'{c!r}: pl.{_dtype(table[c].type)}' for c in table.column_names)}}})"
        for name, table in program.tables.items()
    )
    return f"import datetime\nimport datetime as dt\nimport polars as pl  # or platelet\n\nnan = float('nan')\n{data}\n{program.source()}\nprint(f.lazy().collect())"


def _dtype(type):
    return {pa.int64(): "Int64", pa.float64(): "Float64", pa.string(): "String", pa.bool_(): "Boolean", pa.date32(): "Date"}[type]
