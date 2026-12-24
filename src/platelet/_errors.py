"""Every error platelet raises. The engine names the class; `_engine` looks it up here."""

import builtins

FileNotFoundError = builtins.FileNotFoundError
PermissionError = builtins.PermissionError
OSError = builtins.OSError


class PlateletError(Exception):
    """Base of all errors that are about data or a query."""


class ColumnNotFoundError(PlateletError):
    """A name that isn't among the columns."""


class DuplicateColumnError(PlateletError):
    """Two columns with one name."""


class TypeMismatchError(PlateletError):
    """An operation on types that don't go together."""


class OverflowError(PlateletError, builtins.OverflowError):
    """An integer result that doesn't fit 64 bits."""


class ParseError(PlateletError):
    """A file that is damaged or isn't what its name says."""


class UnsupportedError(PlateletError, NotImplementedError):
    """Valid, but beyond what this version of platelet can do."""


class EngineError(PlateletError):
    """A bug in platelet."""
