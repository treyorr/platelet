"""Input files for the cases, written on first use and deleted when Python exits."""

import atexit
import tempfile
from pathlib import Path

import pyarrow as pa
import pyarrow.parquet as pq

FOLDER = tempfile.TemporaryDirectory(prefix="platelet-tests-")
atexit.register(FOLDER.cleanup)
ROOT = Path(FOLDER.name)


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
