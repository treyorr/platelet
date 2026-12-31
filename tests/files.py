"""Input files for the cases, written on first use and deleted when Python exits."""

import atexit
import hashlib
import inspect
import os
import tempfile
from pathlib import Path

import pyarrow as pa
import pyarrow.parquet as pq

FOLDER = tempfile.TemporaryDirectory(prefix="platelet-tests-")
atexit.register(FOLDER.cleanup)
ROOT = Path(FOLDER.name)


KEPT = Path(__file__).parent.parent / ".cache" / "data" / "tests"


def kept(make, *args) -> str:
    """The path of a file that `make(path, *args)` writes once and every later run and shard reuses.

    The name depends on the source of `make`'s module, so an edited generator writes a new file.
    """
    source = Path(inspect.getfile(make)).read_text()
    key = hashlib.sha256(repr((source, make.__name__, args, pa.__version__)).encode()).hexdigest()[:16]
    path = KEPT / f"{make.__name__}-{key}.parquet"
    if not path.exists():
        KEPT.mkdir(parents=True, exist_ok=True)
        unfinished = path.with_suffix(f".{os.getpid()}")
        make(unfinished, *args)
        try:
            unfinished.replace(path)
        except PermissionError:  # Windows refuses while somebody reads: another shard made it first
            if not path.exists():
                raise
            unfinished.unlink()
    return str(path)


def from_parquet(name, columns) -> str:
    """The path of a Parquet file with these columns, in row groups of 30,000."""
    path = ROOT / f"{name}.parquet"
    if not path.exists():
        pq.write_table(columns if isinstance(columns, pa.Table) else pa.table(columns), path, row_group_size=30_000)
    return str(path)


def text(content) -> str:
    """The path of a file with this content."""
    content = content if isinstance(content, bytes) else content.encode()
    path = ROOT / f"{abs(hash(content))}.csv"
    if not path.exists():
        path.write_bytes(content)
    return str(path)
