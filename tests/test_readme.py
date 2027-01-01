"""The examples in README.md and docs/ do what they say."""

import ast
import io
import os
import re
import subprocess
import sys
from pathlib import Path
from types import ModuleType

import pytest
from harness import import_platelet

ROOT = Path(__file__).parent.parent
# and how many outputs each shows
PAGES = {"README.md": 1, "docs/api.md": 2, "docs/start.md": 16, "docs/contracts.md": 9, "docs/lambda.md": 0, "docs/databases.md": 7, "docs/agents.md": 3, "docs/interop.md": 4}
# A block after such a comment needs something that the tests don't have.
NOT_RUN = r"<!-- not run\b[^>]*-->\n```python\n.*?```"


def run(page, capsys):
    """Runs the blocks of a page one after another, and returns the names that they leave."""
    scope, shown = {}, 0
    text = re.sub(NOT_RUN, "", (ROOT / page).read_text(encoding="utf-8"), flags=re.S)
    for code, output in re.findall(r"```python\n(.*?)```(?:\n\n```\n(.*?)```)?", text, re.S):
        *before, last = ast.parse(code).body
        try:
            exec(compile(ast.Module(before, []), page, "exec"), scope)
            if isinstance(last, ast.Expr):
                value = eval(compile(ast.Expression(last.value), page, "eval"), scope)
            else:
                value = exec(compile(ast.Module([last], []), page, "exec"), scope)
            got = capsys.readouterr().out + (repr(value) if value is not None else "")
        except scope["pl"].PlateletError as e:
            got = f"platelet.{type(e).__name__}: {e}"
        if output:
            # A plan names files with the separators of the system, and the pages show those of Unix.
            same = (lambda s: s.strip().replace("\\", "/")) if os.sep == "\\" else str.strip
            assert same(got) == same(output)
            shown += 1
    assert shown == PAGES[page]
    return scope


@pytest.mark.parametrize("page", [p for p in PAGES if p not in ("docs/lambda.md", "docs/databases.md")])
def test_examples(page, tmp_path, monkeypatch, capsys):
    import_platelet()
    monkeypatch.chdir(tmp_path)
    run(page, capsys)


def test_database_examples(tmp_path, monkeypatch, capsys):
    pytest.importorskip("duckdb")
    pytest.importorskip("narwhals")
    import_platelet()
    monkeypatch.chdir(tmp_path)
    run("docs/databases.md", capsys)


class FakeS3:
    """The methods of boto3's S3 client that the Lambda guide uses, over a dict of objects."""

    def __init__(self):
        self.objects = {}

    def get_object(self, *, Bucket, Key):
        return {"Body": io.BytesIO(self.objects[Bucket, Key])}

    def download_file(self, Bucket, Key, Filename):
        Path(Filename).write_bytes(self.objects[Bucket, Key])

    def upload_file(self, Filename, Bucket, Key):
        self.objects[Bucket, Key] = Path(Filename).read_bytes()

    def get_paginator(self, operation):
        assert operation == "list_objects_v2"
        return self

    def paginate(self, *, Bucket, Prefix=""):
        keys = sorted(key for bucket, key in self.objects if bucket == Bucket and key.startswith(Prefix))
        if not keys:
            yield {"KeyCount": 0}  # S3 leaves "Contents" out then
        for key in keys:  # a page for each, so that all pages have to be read
            yield {"KeyCount": 1, "Contents": [{"Key": key}]}


def test_lambda_examples(tmp_path, monkeypatch, capsys):
    pl = import_platelet()
    monkeypatch.chdir(tmp_path)
    s3, boto3 = FakeS3(), ModuleType("boto3")

    def client(service):
        assert service == "s3"
        return s3

    boto3.client = client
    monkeypatch.setitem(sys.modules, "boto3", boto3)
    scope = run("docs/lambda.md", capsys)

    pl.DataFrame({"store": ["a", "b", "a"], "revenue": [1, 5, 2]}).write_parquet("sales.parquet")
    data = Path("sales.parquet").read_bytes()
    s3.objects["shop", "in/day 1.parquet"] = s3.objects["shop", "in/day 2.parquet"] = data

    # S3 sends the key of an event URL-encoded.
    event = {"Records": [{"s3": {"bucket": {"name": "shop"}, "object": {"key": "in/day+1.parquet"}}}]}
    assert scope["handler"](event, None) == {"stores": 2}
    Path("totals.parquet").write_bytes(s3.objects["shop", "totals/in/day 1.parquet"])
    assert pl.scan_parquet("totals.parquet").rows() == [("b", 5), ("a", 3)]

    assert scope["daily"]({"bucket": "shop", "prefix": "in/"}, None) == [
        {"store": "a", "sales": 4, "revenue": 6},
        {"store": "b", "sales": 2, "revenue": 10},
    ]
    with pytest.raises(FileNotFoundError):
        scope["daily"]({"bucket": "shop", "prefix": "none/"}, None)


def test_what_agents_should_write_instead():
    """In the table of docs/agents.md, platelet has nothing that the left side writes, and runs what the right side does."""
    import pyarrow

    pl = import_platelet()
    df = pl.DataFrame({"a": [1, 2, None], "b": [3, 4, 5], "k": [1, 1, 2]})
    scope = {"pl": pl, "df": df, "a": df, "b": df, "n": 1, "expr": pl.col("a"), "f": abs, "rows": [{"a": 1}], "pyarrow": pyarrow}
    table = (ROOT / "docs/agents.md").read_text(encoding="utf-8").partition("| Polars | Platelet |\n|---|---|\n")[2].partition("\n\n")[0]
    tried = 0
    for left, right in (line.strip("| ").split(" | ") for line in table.splitlines()):
        for code in re.findall("`(.+?)`", left):
            with pytest.raises((AttributeError, TypeError, pl.PlateletError)):
                eval(code, scope)
            tried += 1
        for code in re.findall("`(.+?)`", right):
            value = eval(code, scope)
            if isinstance(value, type(pl.col("a"))):
                df.select(value).collect()
            elif isinstance(value, pl.DataFrame):
                value.collect()
    assert tried > 20


def test_reference_is_up_to_date(tmp_path):
    """docs/reference.md is what docs/reference.py writes, and every name in it has a docstring."""
    script = tmp_path / "docs" / "reference.py"
    script.parent.mkdir()
    script.write_bytes((ROOT / "docs" / "reference.py").read_bytes())
    (tmp_path / "src").symlink_to(ROOT / "src")
    done = subprocess.run([sys.executable, str(script)], capture_output=True, text=True, check=True)
    assert done.stderr == ""
    written = (script.parent / "reference.md").read_text(encoding="utf-8")
    assert written == (ROOT / "docs" / "reference.md").read_text(encoding="utf-8"), "run: python docs/reference.py"
