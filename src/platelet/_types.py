"""Column types."""

from __future__ import annotations

from ._errors import UnsupportedError


class DataType:
    """A column type, such as `pl.Int64`."""

    __slots__ = ("name", "note")

    def __init__(self, name: str, note: str = "") -> None:
        self.name, self.note = name, note

    def __call__(self) -> DataType:
        """The type itself, for code that writes `pl.Int64()`."""
        return self

    def nullable(self) -> Nullable:
        """For a column of a `Contract` that may hold nulls."""
        return Nullable(self)

    @property
    def time_zone(self) -> str | None:
        """The time zone of a `Datetime` that has one."""
        return self.note or None

    def __eq__(self, other: object) -> bool:
        return (self.name, self.note) == (other.name, other.note) if isinstance(other, DataType) else NotImplemented

    def __hash__(self) -> int:
        return hash((self.name, self.note))

    def __repr__(self) -> str:
        return f"{self.name}({self.note})" if self.note else self.name

    def __reduce__(self):
        return DataType, (self.name, self.note)


class Nullable:
    """A type for a column of a `Contract` that may hold nulls."""

    __slots__ = ("dtype",)

    def __init__(self, dtype: DataType) -> None:
        self.dtype = dtype

    def __repr__(self) -> str:
        return f"{self.dtype}.nullable()"


class _Time(DataType):
    """A type that Polars writes with a unit. Here the unit is always a microsecond."""

    __slots__ = ()

    def __call__(self, time_unit: str = "us", time_zone: str | None = None) -> DataType:
        """The type with a time zone. `time_unit` can only be "us"."""
        if time_unit not in ("us", "ms", "ns"):
            raise ValueError(f'time_unit must be "us", not {time_unit!r}')
        if time_unit != "us":
            raise UnsupportedError(f'{self.name} counts microseconds: time_unit can only be "us", not "{time_unit}"')
        if time_zone is None:
            return self
        if self.name == "Duration":
            raise TypeError("a Duration has no time zone")
        if not isinstance(time_zone, str):
            raise TypeError(f"time_zone takes a name such as \"UTC\", not {type(time_zone).__name__}")
        return DataType(self.name, time_zone)


NAMES = "Boolean Int8 Int16 Int32 Int64 UInt8 UInt16 UInt32 UInt64 Float32 Float64 String Date Datetime Duration".split()
(Boolean, Int8, Int16, Int32, Int64, UInt8, UInt16, UInt32, UInt64, Float32, Float64, String, Date, Datetime, Duration) = TYPES = [
    (_Time if name.startswith("D") and name != "Date" else DataType)(name) for name in NAMES]
DataType.__module__ = "platelet"


def type_at(number: int, note: str) -> DataType:
    """A type by the number the engine gives it. One without a number is only a name."""
    if number >= len(TYPES):
        return DataType(note)
    return DataType(TYPES[number].name, note) if note else TYPES[number]


def by_name(ty) -> DataType | None:
    """A type given as such, by its name, or not at all."""
    if ty is None or isinstance(ty, DataType):
        return ty
    if ty not in NAMES:
        raise TypeError(f"a type is one such as pl.Int64, not {ty!r}")
    return TYPES[NAMES.index(ty)]


def encode_schema(schema: dict[str, DataType]) -> bytes:
    """`Schema.encode` in engine/exec/decode.blood."""
    out = [b"\0", len(schema).to_bytes(4, "little")]
    for name, ty in schema.items():
        known = ty.name in NAMES
        out.append(bytes([NAMES.index(ty.name) if known else len(NAMES)]))
        for text in (name, repr(ty), ty.note if known else ty.name):
            try:
                b = text.encode()
            except UnicodeEncodeError:
                raise ValueError(f"{name!a} is not valid text: it holds half of a surrogate pair") from None
            out += (len(b).to_bytes(4, "little"), b)
    return b"".join(out)
