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


def titled(node: bytes) -> tuple[str, bytes]:
    """What an expression is called, and the expression without its alias. That is its name, or else how it is written, without the parentheses around it and cut
    if it is long."""
    read = _Reader(node)
    call = read.number("B", 1) == 3 and read.text().decode()
    if call == "alias":
        read.number()
        start = read.at
        read.node()
        end = read.at
        read.at += 5
        return read.text().decode(), node[start:end]
    text = _Reader(node).node()
    if call in OPERATORS:
        text = text[1:-1]
    return text if len(text) <= 100 else text[:97] + "...", node


def _call(name: str, args: list[str], options: list[str]) -> str:
    if name in OPERATORS:
        return f"({args[0]} {OPERATORS[name]} {args[1]})"
    if name in ("not", "neg"):
        return f"{'~' if name == 'not' else '-'}{args[0]}"
    if name == "when":
        out = "".join(f".when({c}).then({v})" for c, v in zip(args[:-1:2], args[1:-1:2]))
        return f"{out[1:]}.otherwise({args[-1]})"
    if name == "over":
        n = len(args) - int(options[0])
        order = [f"order_by=[{', '.join(args[n:])}]"] * (n < len(args)) + [f"{k}=True" for k, v in zip(("descending", "nulls_last"), options[1:]) if v == "True"]
        return f"{args[0]}.over({', '.join(args[1:n] + order)})"
    if name == "coalesce":
        return f"coalesce({', '.join(args)})"
    given = ", ".join(args[1:] + options)
    return f"{args[0]}.{name}({given})" if args else f"{name}({given})"


def expression(node: bytes) -> str:
    text = _Reader(node).node()
    return text if len(text) <= 2000 else text[:2000] + "..."


def frame(f) -> str:
    """The rows of a collected frame, or what is known without running the query."""
    if f._data is None:
        names, plan = _known(f)
        return "\n".join(["platelet.DataFrame, not collected", *(f"  {_short(n, 40)}: {t}" if t else f"  {n}" for n, t in names), "plan:", *("  " + line for line in plan)])
    size, columns = _table(f)
    if not columns:
        return size
    for c in columns:
        wide = max(map(len, c[1:]))
        c[1:] = [x.rjust(wide) if c[0] else x.ljust(wide) for x in c[1:]]
    lines = ["  ".join(row).rstrip() for row in zip(*(c[1:] for c in columns))]
    lines.insert(2, "  ".join("-" * len(c[1]) for c in columns))
    return "\n".join([size, *lines])


def html(f) -> str:
    """The same for a notebook, as a table without styles of its own, so that it looks like the notebook's others."""
    from html import escape

    if f._data is None:
        names, plan = _known(f)
        rows = "".join(f"<tr><td>{escape(_short(n, 40))}</td><td>{escape(str(t))}</td></tr>" for n, t in names)
        return f"<div><small>platelet.DataFrame, not collected</small><table class='dataframe'><tbody>{rows}</tbody></table><pre>{escape(chr(10).join(plan))}</pre></div>"
    size, columns = _table(f)
    sides = ["" if right else ' style="text-align:left"' for right, *_ in columns]
    head, types, *rows = (
        "<tr>" + "".join(f"<{tag}{side}>{escape(c)}</{tag}>" for side, c in zip(sides, cells)) + "</tr>"
        for tag, cells in zip(["th", *["td"] * (ROWS + 2)], zip(*(c[1:] for c in columns)))
    ) if columns else ("", "")
    return f"<div><small>{size}</small><table class='dataframe'><thead>{head}{types}</thead><tbody>{''.join(rows)}</tbody></table></div>"


def analyzed(raw: str) -> str:
    """The steps of a plan that ran, from what the engine measured: nanoseconds, rows, bytes, whether a step left its work to the next, and its text."""
    table, total = [("ms", "rows", "MiB", "")], 0
    for line in raw.split("\n"):
        ns, rows, peak, lazy, text = line.split(" ", 4)
        total += int(ns)
        idle = lazy == "1" and int(ns) < 100_000
        table.append(("" if idle else f"{int(ns) / 1e6:,.1f}", "" if rows == "-" else f"{int(rows):,}", "" if idle else f"{int(peak) / 2**20:,.1f}", text))
    table.append((f"{total / 1e6:,.1f}", "", "", "in all"))
    a, b, c = (max(len(t[i]) for t in table) for i in range(3))
    return "\n".join(f"{ms:>{a}}  {rows:>{b}}  {peak:>{c}}  {text}".rstrip() for ms, rows, peak, text in table)


def _known(f):
    """The columns and the plan of a frame that isn't collected."""
    names = list(f.schema.items())
    return names[:40] + [(f"and {len(names) - 40} more columns", "")] * (len(names) > 40), f.explain().splitlines()


def _table(f):
    """How large a frame is, and its first and last columns: whether one is set to the right, its name, its type and its first and last values."""
    schema, height = f.schema, len(f)
    size = f"platelet.DataFrame: {height:,} {'row' if height == 1 else 'rows'} x {len(schema)} {'column' if len(schema) == 1 else 'columns'}"
    names = list(schema)
    shown = names if len(names) <= COLUMNS else names[: COLUMNS // 2] + names[-COLUMNS // 2 :]
    if not shown:
        return size, []
    cut = height > ROWS
    parts = [f._values(0, ROWS // 2, shown), f._values(height - ROWS // 2, ROWS // 2, shown)] if cut else [f._values(0, height, shown)]
    columns = []
    for i, name in enumerate(shown):
        cells = [_cell(v) for v in parts[0][i]] + (["..."] + [_cell(v) for v in parts[1][i]] if cut else [])
        columns.append([str(schema[name]).startswith(("Int", "UInt", "Float")), _short(name, WIDTH), _short(str(schema[name]), WIDTH), *cells])
    if len(shown) < len(names):
        columns.insert(COLUMNS // 2, [False, *["..."] * (len(columns[0]) - 1)])
    return size, columns


def _cell(v) -> str:
    if v is None:
        return "null"
    if isinstance(v, float):
        return str(v) if v - v != 0 else f"{v:.6g}" if v != int(v) else f"{v:.1f}" if abs(v) < 1e15 else f"{v:.6e}"
    return _short(repr(v)[1:-1], WIDTH) if isinstance(v, str) else str(v)


def _short(s: str, n: int) -> str:
    return s if len(s) <= n else s[: n - 3] + "..."
