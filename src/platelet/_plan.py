"""The bytes of plans. engine/exec/decode.blood specifies them, and "Names in plans" in engine/CONTRACT.md lists the calls."""

from __future__ import annotations

from datetime import date, datetime, timedelta, timezone
from struct import pack

_DAY = date(1970, 1, 1).toordinal()
_EPOCH = datetime(1970, 1, 1)
_US = timedelta(microseconds=1)


def text(s: str | bytes) -> bytes:
    try:
        b = s.encode() if isinstance(s, str) else s
    except UnicodeEncodeError:
        raise ValueError(f"{s!a} is not valid text: it holds half of a surrogate pair") from None
    return pack("<I", len(b)) + b


def literal(value) -> bytes:
    """A plain value. One that no column can hold travels as the name of its type, and the engine refuses it."""
    if value is None:
        return b"\x00"
    if isinstance(value, bool):
        return b"\x01" + bytes([value])
    if isinstance(value, int):
        if -(2**63) <= value < 2**63:
            return b"\x02" + pack("<q", value)
        return b"\x05" + text(str(value) if value.bit_length() < 4096 else hex(value))
    if isinstance(value, float):
        return b"\x03" + pack("<d", value)
    if isinstance(value, str):
        return b"\x04" + text(value)
    if isinstance(value, bytes):
        return b"\x09" + text(value)
    if isinstance(value, datetime):
        zone = zone_of(value)
        if zone is not None:
            start = _EPOCH.replace(tzinfo=timezone.utc) if zone else _EPOCH
            return b"\x07" + pack("<q", (value - start) // _US) + text(zone)
    elif isinstance(value, date):
        return b"\x06" + pack("<q", value.toordinal() - _DAY)
    elif isinstance(value, timedelta):
        return b"\x08" + pack("<q", value // _US)
    elif hasattr(value, "dtype") and getattr(value, "shape", None) == ():
        return _from_numpy(value)
    return b"\x0a" + text(type(value).__name__)


def zone_of(value: datetime) -> str | None:
    """The name of a datetime's time zone: empty if it has none, None if it has one without a name."""
    zone = value.tzinfo
    if zone is None:
        return ""
    return "UTC" if zone is timezone.utc else getattr(zone, "key", None)


def _from_numpy(value) -> bytes:
    kind = value.dtype.kind
    if kind in "Mm" and not value.dtype.str.endswith("[D]"):  # numpy gives nanoseconds as a bare integer
        micros = value.astype(f"{kind}8[us]")
        if micros == micros and micros != value:
            raise ValueError(f"{value} is not a whole number of microseconds")
        value = micros
    plain = value.item() if kind in "biufUMm" else value
    return b"\x0a" + text(value.dtype.name) if hasattr(plain, "dtype") else literal(plain)


def many(items) -> bytes:
    """A list of nodes or literals."""
    items = list(items)
    return pack("<I", len(items)) + b"".join(items)


def call(name: str, args=(), options=()) -> bytes:
    """A call. `args` are nodes, `options` plain values."""
    return b"\x03" + text(name) + many(args) + many(map(literal, options))


def is_call(node: bytes, name: str) -> bool:
    return node.startswith(b"\x03" + text(name))


def column(name: str) -> bytes:
    return b"\x01" + text(name)


def constant(value) -> bytes:
    return b"\x02" + literal(value)


def plan(schema: bytes, steps) -> bytes:
    """Another frame, as an argument."""
    return b"\x04" + text(schema) + many(steps)
