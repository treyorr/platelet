"""Expressions, encoded as bytes. The engine gives them meaning (engine/core/expr.blood)."""

from struct import pack

from ._errors import TypeMismatchError, UnsupportedError


def text(s):
    b = s.encode()
    return pack("<I", len(b)) + b


def literal(value):
    """Encode a plain value, or an Expr as itself."""
    if isinstance(value, Expr):
        return value._code
    if value is None:
        return b"\x06"
    if isinstance(value, bool):
        return b"\x05" + bytes([value])
    if isinstance(value, int):
        return b"\x02" + pack("<q", value) if -(2**63) <= value < 2**63 else b"\x07" + text(str(value) if value.bit_length() < 4096 else hex(value))
    if isinstance(value, float):
        return b"\x03" + pack("<d", value)
    if isinstance(value, str):
        return b"\x04" + text(value)
    return b"\x08" + text(type(value).__name__)


class Expr:
    __slots__ = ("_code",)
    __hash__ = None

    def __init__(self, code):
        self._code = code

    def alias(self, name):
        return Expr(b"\x30" + text(name) + self._code)

    def sum(self):
        return Expr(b"\x20\x00" + self._code)

    def count(self):
        return Expr(b"\x20\x01" + self._code)

    def mean(self):
        return Expr(b"\x20\x02" + self._code)

    def min(self):
        return Expr(b"\x20\x03" + self._code)

    def max(self):
        return Expr(b"\x20\x04" + self._code)

    def __eq__(self, other):
        return Expr(b"\x10\x00" + self._code + literal(other))

    def __ne__(self, other):
        return Expr(b"\x10\x01" + self._code + literal(other))

    def __lt__(self, other):
        return Expr(b"\x10\x02" + self._code + literal(other))

    def __le__(self, other):
        return Expr(b"\x10\x03" + self._code + literal(other))

    def __gt__(self, other):
        return Expr(b"\x10\x04" + self._code + literal(other))

    def __ge__(self, other):
        return Expr(b"\x10\x05" + self._code + literal(other))

    def __and__(self, other):
        return Expr(b"\x11" + self._code + literal(other))

    def __rand__(self, other):
        return Expr(b"\x11" + literal(other) + self._code)

    def __or__(self, other):
        return Expr(b"\x12" + self._code + literal(other))

    def __ror__(self, other):
        return Expr(b"\x12" + literal(other) + self._code)

    def __bool__(self):
        raise TypeMismatchError("an expression has no truth value; combine conditions with & and |, not with and, or, not")

    def _unsupported(self, *_):
        raise UnsupportedError("arithmetic on expressions, and ~, aren't supported yet")

    __add__ = __radd__ = __sub__ = __rsub__ = __mul__ = __rmul__ = __truediv__ = __rtruediv__ = _unsupported
    __floordiv__ = __rfloordiv__ = __mod__ = __rmod__ = __neg__ = __invert__ = _unsupported

    def __repr__(self):
        return "<platelet.Expr>"


def col(name):
    """The column called `name`."""
    if not isinstance(name, str):
        raise UnsupportedError(f"col takes one column name, not {type(name).__name__}")
    return Expr(b"\x01" + text(name))


def lit(value):
    """A value rather than a column."""
    return Expr(literal(value))


def rows():
    """The number of rows."""
    return Expr(b"\x21")
