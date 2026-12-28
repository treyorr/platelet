"""What applies to the whole process."""

import errno
import operator
import os
from os import PathLike

from . import _engine
from ._errors import UnsupportedError


def set_memory_limit(bytes: int | None, *, spill: bool | str | PathLike[str] = True) -> None:
    """Keep queries and frames within this much memory. What doesn't fit goes to a file on disk, and the results are the same.

    You rarely need this. `None`, the default, is no limit: queries use the memory that the machine or its container has free, and write to disk
    only when that runs out. With a limit they begin at three quarters of it. `spill` is the folder for the file, `True` for where temporary files are, or `False` to never write any. The file has no name, and
    is gone when the process ends in any way. It isn't encrypted.

    A query that still needs more than the limit stops with a `MemoryLimitError`: if the disk is full, if it may not write there, or if what it is
    working on right now is too large. The error can be caught, and the process goes on. Without a limit, a system that is short of memory may kill it.

    The limit is for the process. It counts the data that queries work on and all frames that are alive. It doesn't count small buffers, data
    that a frame shares with NumPy or Arrow, or what Python and other libraries use. Leave room for those: 80% of what the process may use
    is a good start. Queries check the limit between batches, so they can be over it for a moment. When several run at once, one of them
    stops and the others go on. Making a frame from Python data never fails because of the limit.

    When Platelet is imported, the environment variable `PLATELET_MEMORY_LIMIT` sets a limit in bytes, and `PLATELET_SPILL` the folder, or `off`.
    """
    if bytes is not None:
        bytes = operator.index(bytes)
        if bytes <= 0:
            raise ValueError(f"the memory limit must be more than 0 bytes, not {bytes}")
    if isinstance(spill, bool):
        folder = None if spill else b""
    else:
        folder = os.fsencode(spill)
        if not os.path.isdir(folder) or not os.access(folder, os.W_OK):
            raise NotADirectoryError(errno.ENOTDIR, "platelet can't spill to a folder that isn't there or can't be written to", os.fsdecode(folder))
    _engine.set_folder(folder)
    if not _engine.set_limit(bytes):
        raise UnsupportedError("this build of platelet can't limit memory")


def _from_environment():
    text, folder = os.environ.get("PLATELET_MEMORY_LIMIT"), os.environ.get("PLATELET_SPILL")
    if text and (not text.isdecimal() or not int(text)):
        raise ValueError(f"PLATELET_MEMORY_LIMIT must be a number of bytes, not {text!r}")
    if text or folder:
        set_memory_limit(int(text) if text else None, spill=folder != "off" and (folder or True))


_from_environment()
