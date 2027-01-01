"""How the columns of files differ, for `union_by_name` and for errors that name files."""

from __future__ import annotations

from os import PathLike, fsdecode
from os.path import isdir
from struct import unpack_from

from . import _engine, _plan
from ._args import a_text
from ._frame import DataFrame, path_of, texts_of
from ._io import _csv_args, _csv_node, _files, _json_node, _paths
from ._types import Int64, String

TYPE_CHECKING = False
if TYPE_CHECKING:
    from typing import Any, Sequence

    from ._io import Source

_CSV = ("separator", "has_header", "null_values", "schema_overrides", "quote_char", "skip_rows", "decimal_comma", "truncate_ragged_lines", "encoding")
_JSON = ("schema_overrides", "infer_schema_length")
# The endings of each format, and the options of its scan.
_FORMATS = {"parquet": ((b"parquet",), ()), "csv": ((b"csv",), _CSV), "ndjson": ((b"ndjson", b"jsonl"), _JSON), "json": ((b"json",), _JSON)}
_ASK = "pass format='parquet', 'csv', 'ndjson' or 'json'"
_COLUMNS = {"column": String, "type": String, "union_type": String, "count": Int64, "files": String}


def schema_diff(source: Source | Sequence[Source], *, format: str | None = None, **options: Any) -> DataFrame:
    """The columns that aren't the same in all files: a row for each such column and each type that it has there.

    `column`, `type` (null in the files that lack the column), `union_type` (what `union_by_name` reads it as, null if no type holds all, so
    that it would refuse), `count` of files, and their names in `files`. Without a difference the frame has no rows. The order of columns
    doesn't count. Columns of folders such as `year=2026` are not looked at.

    `source` is as for `scan_parquet`. `format` is `"parquet"`, `"csv"`, `"ndjson"` or `"json"`, told by the endings `.parquet`, `.csv`, `.ndjson` or
    `.jsonl`, and `.json` if not given; a folder is Parquet. `options` are those of the format's scan: all but `union_by_name` of `scan_csv`, `schema_overrides` and `infer_schema_length` for JSON. CSV and JSON types are those that samples of each file show,
    and `Null` where all values of a sample are empty or null.
    """
    kind = _format(source, format)
    for name in options:
        if name not in _FORMATS[kind][1]:
            raise TypeError(f"schema_diff got {name!r}, which is not an option of scan_{kind}")
    given = _csv_args(**options) if kind == "csv" else {}
    node = _csv_node(given) if kind == "csv" else [] if kind == "parquet" else _json_node(**options)
    files, _, holds, _ = _files(f"scan_{kind}", source, encoding=given.get("encoding"))
    union, *each = _sections(_engine.scan(_plan.call(f"scan_{kind}", files, [*node, None])))
    rows = []
    for column, total in union[1].items():
        types = {}
        for name, fields in each:
            types.setdefault(fields.get(column), []).append(name)
        if len(types) > 1:
            rows += [(column, ty, total or None, len(names), ", ".join(names)) for ty, names in types.items()]
    return DataFrame({name: [row[i] for row in rows] for i, name in enumerate(_COLUMNS)}, schema=_COLUMNS)


def _format(source, given):
    if given is not None:
        if a_text("format", given) not in _FORMATS:
            raise ValueError(f"format must be 'parquet', 'csv', 'ndjson' or 'json', not {given!r}")
        return given
    found = set()
    for one in source if isinstance(source, (list, tuple)) else (source,):
        if not isinstance(one, (str, PathLike)):
            raise ValueError(f"schema_diff can't tell the format of a file in memory; {_ASK}")
        path = path_of("schema_diff", one)
        ends = {"parquet"} if isdir(path) else {_ending(path)}
        if ends == {None}:  # as in `data/*`
            ends = {_ending(p) for p in _paths("schema_diff", path)[0]}
        if None in ends:
            raise ValueError(f"schema_diff can't tell the format of {fsdecode(path)!r}; {_ASK}")
        found |= ends
    if len(found) > 1:
        raise ValueError(f"schema_diff compares files of one format, not {' and '.join(sorted(found))} files")
    # An empty list is for `_files` to refuse.
    return found.pop() if found else "parquet"


def _ending(path: bytes) -> str | None:
    end = path.rpartition(b".")[2].lower()
    return next((kind for kind, (ends, _) in _FORMATS.items() if end in ends), None)


def _sections(answer: bytes):
    """The union of the files, then each file, as `exec.differences` writes them: a name, and the type of each column as shown."""
    at = 0
    while at < len(answer):
        parts = []
        for _ in range(2):
            n = unpack_from("<I", answer, at)[0]
            parts.append(answer[at + 4 : at + 4 + n])
            at += 4 + n
        yield parts[0].decode(errors="replace"), {name: shown for _, (name, shown, _) in texts_of(parts[1])}
