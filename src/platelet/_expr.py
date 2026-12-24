"""Expressions, as nodes of a plan. engine/exec/decode.blood specifies the bytes; the engine gives them meaning."""

from datetime import date, datetime, timedelta
from struct import pack

from ._errors import TypeMismatchError, UnsupportedError

_EPOCH = date(1970, 1, 1).toordinal()
_US = timedelta(microseconds=1)


class DataType:
    """A column type, such as `platelet.Int64`."""

    __slots__ = ("name",)

    def __init__(self, name):
        self.name = name

    def __eq__(self, other):
        return self.name == other.name if isinstance(other, DataType) else NotImplemented

    def __hash__(self):
        return hash(self.name)

    def __repr__(self):
        return self.name


def _text(s):
    try:
        b = s.encode() if isinstance(s, str) else s
    except UnicodeEncodeError:
        raise ValueError(f"{s!a} is not valid text: it holds half of a surrogate pair") from None
    return pack("<I", len(b)) + b


def literal(value):
    """The bytes of a plain value."""
    if value is None:
        return b"\x00"
    if isinstance(value, bool):
        return b"\x01" + bytes([value])
    if isinstance(value, int):
        return b"\x02" + pack("<q", value) if -(2**63) <= value < 2**63 else b"\x05" + _text(str(value) if value.bit_length() < 4096 else hex(value))
    if isinstance(value, float):
        return b"\x03" + pack("<d", value)
    if isinstance(value, str):
        return b"\x04" + _text(value)
    if isinstance(value, bytes):
        return b"\x09" + _text(value)
    if isinstance(value, datetime) and not value.tzinfo:
        return b"\x07" + pack("<q", (value - datetime(1970, 1, 1)) // _US) + _text("")
    if isinstance(value, date) and not isinstance(value, datetime):
        return b"\x06" + pack("<q", value.toordinal() - _EPOCH)
    if isinstance(value, timedelta):
        return b"\x08" + pack("<q", value // _US)
    return b"\x0a" + _text(type(value).__name__)


def nodes(items):
    return pack("<I", len(items)) + b"".join(items)


def call(name, *args, options=()):
    """The bytes of a call. Arguments are nodes or plain values, options plain values."""
    return b"\x03" + _text(name) + nodes([node(a) for a in args]) + nodes([literal(o) for o in options])


def node(value):
    if isinstance(value, bytes):
        return value
    return value._node if isinstance(value, Expr) else b"\x02" + literal(value)


def named(value):
    """The node of an argument where a plain string means a column."""
    return node(col(value) if isinstance(value, str) else value)


def _method(name):
    return lambda self, *args: Expr(call(name, self, *(_plain(a) for a in args)))


def _swapped(name):
    return lambda self, other: Expr(call(name, _plain(other), self))


def _plain(value):
    # `call` takes bytes for a finished node, so a bytes value is wrapped here.
    return b"\x02" + literal(value) if isinstance(value, bytes) else value


class Expr:
    __slots__ = ("_node",)
    __hash__ = None

    def __init__(self, node):
        self._node = node

    def alias(self, name):
        if not isinstance(name, str):
            raise TypeError(f"alias takes a name, not {type(name).__name__}")
        return Expr(call("alias", self, options=[name]))

    sum, count, mean, min, max = map(_method, ("sum", "count", "mean", "min", "max"))
    __eq__, __ne__, __lt__, __le__, __gt__, __ge__ = map(_method, ("eq", "ne", "lt", "le", "gt", "ge"))
    __and__, __or__, __invert__, __neg__ = map(_method, ("and", "or", "not", "neg"))
    __rand__, __ror__ = map(_swapped, ("and", "or"))
    __add__, __sub__, __mul__, __truediv__, __floordiv__, __mod__ = map(_method, ("add", "sub", "mul", "truediv", "floordiv", "mod"))
    __radd__, __rsub__, __rmul__, __rtruediv__, __rfloordiv__, __rmod__ = map(_swapped, ("add", "sub", "mul", "truediv", "floordiv", "mod"))

    def __bool__(self):
        raise TypeMismatchError("an expression has no truth value; combine conditions with & and |, not with and, or, not")

    def __repr__(self):
        return "<platelet.Expr>"


def col(name):
    """The column called `name`."""
    if isinstance(name, (list, tuple, DataType)):
        raise UnsupportedError(f"col takes one column name for now, not a {type(name).__name__}")
    if not isinstance(name, str):
        raise TypeError(f"col takes a column name, not {type(name).__name__}")
    return Expr(b"\x01" + _text(name))


def lit(value):
    """A value rather than a column."""
    return value if isinstance(value, Expr) else Expr(b"\x02" + literal(value))


def rows():
    """The number of rows."""
    return Expr(call("len"))
