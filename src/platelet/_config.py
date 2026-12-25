"""What applies to the whole process."""

import operator
import os

from . import _engine
from ._errors import UnsupportedError


def set_memory_limit(bytes: int | None) -> None:
    """Stop queries that need more memory than this, with a `MemoryLimitError`. `None` lifts the limit.

    An error can be caught, and the process goes on. Without a limit, a system that is short of memory may kill it.

    The limit is for the process. It counts the data that queries work on and all frames that are alive. It doesn't count small buffers, data
    that a frame shares with NumPy or Arrow, or what Python and other libraries use. Leave room for those: 80% of what the process may use
    is a good start. Queries check the limit between batches, so they can be over it for a moment. When several run at once, one of them
    stops and the others go on. Making a frame from Python data never fails because of the limit.

    The environment variable `PLATELET_MEMORY_LIMIT` sets a limit in bytes when platelet is imported.
    """
    if bytes is not None:
        bytes = operator.index(bytes)
        if bytes <= 0:
            raise ValueError(f"the memory limit must be more than 0 bytes, not {bytes}")
    if not _engine.set_limit(bytes):
        raise UnsupportedError("this build of platelet can't limit memory")


def _from_environment():
    text = os.environ.get("PLATELET_MEMORY_LIMIT")
    if text:
        if not text.isdecimal() or not int(text):
            raise ValueError(f"PLATELET_MEMORY_LIMIT must be a number of bytes, not {text!r}")
        set_memory_limit(int(text))


_from_environment()
