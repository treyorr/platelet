"""Turning arguments into nodes, and refusing what can't be sent. Whether a call makes sense is for the engine to say."""

from __future__ import annotations

import operator

from . import _plan
from ._errors import UnsupportedError


def kind(value) -> str:
    return type(value).__name__


def value(v) -> bytes:
    """An argument where a string is a value."""
    return getattr(v, "_node", None) or _plan.constant(v)


def selected(v) -> bytes:
    """An argument where a string names a column."""
    return _plan.column(v) if isinstance(v, str) else value(v)


def flat(items) -> list:
    """Arguments given one by one, in lists, or both."""
    out = []
    for i in items:
        if isinstance(i, (str, bytes, dict)) or not hasattr(type(i), "__iter__") or getattr(i, "shape", None) == ():
            out.append(i)
        else:
            out.extend(i)
    return out


def named(more: dict) -> list[bytes]:
    """Keyword arguments, each of which names its expression."""
    return [_plan.call("alias", [selected(v)], [k]) for k, v in more.items()]


def refuse(what: str, takes: str, v, polars: bool = False):
    """The error for a wrong Python type. `polars` says that Polars takes it."""
    return (UnsupportedError if polars else TypeError)(f"{what} takes {takes}{' for now' if polars else ''}, not {f'the class {v.__name__}' if isinstance(v, type) else _a(kind(v))}")


def _a(word: str) -> str:
    return word if word == "None" else f"{'an' if word[0] in 'aeiouAEIOU' else 'a'} {word}"


def is_expr(v) -> bool:
    return hasattr(v, "_node")


def a_text(what: str, v, takes: str = "text") -> str:
    if not isinstance(v, str):
        raise refuse(what, takes, v, polars=is_expr(v))
    return v


def a_separator(v, quote: str = '"') -> str:
    if len(a_text("separator", v).encode()) != 1 or v in quote + "\r\n":
        raise ValueError(f"separator must be one ASCII character other than a quote or a line end, not {v!r}")
    return v


def a_compression(v) -> str:
    if a_text("compression", v) not in (names := ("zstd", "snappy", "gzip", "lz4", "uncompressed", "brotli")):
        raise ValueError(f"compression must be one of {', '.join(names)}, not {v!r}")
    return v


def a_flag(what: str, v) -> bool:
    if not isinstance(v, bool) and kind(v) not in ("bool_", "bool"):
        raise refuse(what, "True or False", v)
    return bool(v)


def an_int(what: str, v) -> int:
    try:
        return operator.index(v)
    except TypeError:
        raise refuse(what, "a whole number", v, polars=is_expr(v)) from None


def a_length(what: str, v) -> int:
    n = an_int(what, v)
    if n < 0:
        raise ValueError(f"{what} can't be negative: {n}")
    return n


def a_number(what: str, v) -> float:
    if isinstance(v, (str, bytes)) or not hasattr(type(v), "__float__"):
        raise refuse(what, "a number", v, polars=is_expr(v))
    return float(v)
