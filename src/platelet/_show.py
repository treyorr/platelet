"""How frames and expressions print. Imported only when something is printed."""

from __future__ import annotations

from datetime import date, datetime, timedelta
from struct import unpack_from

ROWS, COLUMNS, WIDTH = 10, 12, 32
OPERATORS = {"add": "+", "sub": "-", "mul": "*", "truediv": "/", "floordiv": "//", "mod": "%", "eq": "==", "ne": "!=", "lt": "<",
             "le": "<=", "gt": ">", "ge": ">=", "and": "&", "or": "|"}


class _Reader:
    """Reads nodes back from the bytes that _plan makes."""

    def __init__(self, data: bytes) -> None:
        self.data, self.at = data, 0

    def number(self, code: str = "<I", size: int = 4):
        self.at += size
        return unpack_from(code, self.data, self.at - size)[0]

    def text(self) -> bytes:
        n = self.number()
        self.at += n
        return self.data[self.at - n : self.at]

    def node(self) -> str:
        kind = self.number("B", 1)
        if kind == 1:
            return f"col({self.text().decode()!r})"
        if kind == 2:
            return self.literal()
        if kind == 4:
            self.text()
            return f"<frame: {' -> '.join(self.node() for _ in range(self.number()))}>"
        name = self.text().decode()
        args = [self.node() for _ in range(self.number())]
        return _call(name, args, [self.literal() for _ in range(self.number())])

    def literal(self) -> str:
        kind = self.number("B", 1)
        if kind == 0:
            return "None"
        if kind == 1:
            return str(bool(self.number("B", 1)))
        if kind == 3:
            return repr(self.number("<d", 8))
        if kind == 4:
            return repr(self.text().decode())
        if kind in (5, 10):
            return self.text().decode()
        if kind == 9:
            b = self.text()
            return repr(b.decode()) if b.isascii() and b.isprintable() else f"<{len(b)} bytes>"
        n = self.number("<q", 8)
        if kind == 2:
            return str(n)
        if kind == 6:
            return repr(date.fromordinal(n + date(1970, 1, 1).toordinal())) if -719162 <= n <= 2932896 else f"<day {n}>"
        if kind == 7:
            zone = self.text().decode()
            return f"{datetime(1970, 1, 1) + timedelta(microseconds=n)}{' ' * bool(zone)}{zone}"
        return repr(timedelta(microseconds=n))


def _call(name: str, args: list[str], options: list[str]) -> str:
    if name in OPERATORS:
        return f"({args[0]} {OPERATORS[name]} {args[1]})"
    if name in ("not", "neg"):
        return f"{'~' if name == 'not' else '-'}{args[0]}"
    if name == "when":
        out = "".join(f".when({c}).then({v})" for c, v in zip(args[:-1:2], args[1:-1:2]))
        return f"{out[1:]}.otherwise({args[-1]})"
    if name == "coalesce":
        return f"coalesce({', '.join(args)})"
    given = ", ".join(args[1:] + options)
    return f"{args[0]}.{name}({given})" if args else f"{name}({given})"


def expression(node: bytes) -> str:
    text = _Reader(node).node()
    return text if len(text) <= 2000 else text[:2000] + "..."


def frame(f) -> str:
    """The rows of a collected frame, or what is known without running the query."""
    schema = f.schema
    if f._data is None:
        lines = ["platelet.DataFrame, not collected"]
        lines += [f"  {_short(n, 40)}: {t}" for n, t in list(schema.items())[:40]]
        if len(schema) > 40:
            lines.append(f"  and {len(schema) - 40} more columns")
        return "\n".join([*lines, "plan:", *("  " + line for line in f.explain().splitlines())])
    height = len(f)
    text = f"platelet.DataFrame: {height:,} {'row' if height == 1 else 'rows'} x {len(schema)} {'column' if len(schema) == 1 else 'columns'}"
    names = list(schema)
    shown = names if len(names) <= COLUMNS else names[: COLUMNS // 2] + names[-COLUMNS // 2 :]
    if not shown:
        return text
    cut = height > ROWS
    parts = [f._values(0, ROWS // 2, shown), f._values(height - ROWS // 2, ROWS // 2, shown)] if cut else [f._values(0, height, shown)]
    columns = []
    for i, name in enumerate(shown):
        cells = [_cell(v) for v in parts[0][i]] + (["..."] + [_cell(v) for v in parts[1][i]] if cut else [])
        right = str(schema[name]).startswith(("Int", "UInt", "Float"))
        cells = [_short(name, WIDTH), _short(str(schema[name]), WIDTH), *cells]
        wide = max(map(len, cells))
        columns.append([c.rjust(wide) if right else c.ljust(wide) for c in cells])
    if len(shown) < len(names):
        columns.insert(COLUMNS // 2, ["..."] * len(columns[0]))
    lines = ["  ".join(row).rstrip() for row in zip(*columns)]
    lines.insert(2, "  ".join("-" * len(c[0]) for c in columns))
    return "\n".join([text, *lines])


def _cell(v) -> str:
    if v is None:
        return "null"
    if isinstance(v, float):
        return str(v) if v - v != 0 else f"{v:.6g}" if v != int(v) else f"{v:.1f}" if abs(v) < 1e15 else f"{v:.6e}"
    return _short(repr(v)[1:-1], WIDTH) if isinstance(v, str) else str(v)


def _short(s: str, n: int) -> str:
    return s if len(s) <= n else s[: n - 3] + "..."
