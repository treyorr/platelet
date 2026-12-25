"""Every error platelet raises. The engine names the class; `_engine` looks it up here."""

import builtins


class PlateletError(Exception):
    """Base of all errors that are about data or a query."""

    __str__ = Exception.__str__  # a KeyError would show its text quoted


class ColumnNotFoundError(PlateletError, KeyError):
    """A name that isn't among the columns. Also a `KeyError`."""


class DuplicateColumnError(PlateletError, ValueError):
    """Two columns with one name. Also a `ValueError`."""


class TypeMismatchError(PlateletError, TypeError):
    """An operation on types that don't go together. Also a `TypeError`."""


class OverflowError(PlateletError, builtins.OverflowError):
    """An integer result that doesn't fit its type. Also Python's `OverflowError`."""


class CastError(PlateletError, ValueError):
    """A value that the type it is converted to can't hold. Also a `ValueError`."""


class ParseError(PlateletError, ValueError):
    """A file that is damaged or isn't what its name says. Also a `ValueError`."""


class UnsupportedError(PlateletError, NotImplementedError):
    """Valid, but beyond what this version of platelet can do. Also a `NotImplementedError`."""


class MemoryLimitError(PlateletError, MemoryError):
    """A query that stopped because of `set_memory_limit`. Also a `MemoryError`."""


class EngineError(PlateletError):
    """A bug in platelet."""


for _class in list(globals().values()):
    if isinstance(_class, type):
        _class.__module__ = "platelet"  # what a traceback calls it
del _class
