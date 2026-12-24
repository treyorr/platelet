"""The examples in README.md and docs/ do what they say."""

import ast
import re
from pathlib import Path

import pytest
from harness import import_platelet

ROOT = Path(__file__).parent.parent
PAGES = {"README.md": 1, "docs/api.md": 2}  # and how many outputs each shows


@pytest.mark.parametrize("page", PAGES)
def test_examples(page, tmp_path, monkeypatch, capsys):
    import_platelet()
    monkeypatch.chdir(tmp_path)
    scope, shown = {}, 0
    for code, output in re.findall(r"```python\n(.*?)```(?:\n\n```\n(.*?)```)?", (ROOT / page).read_text(), re.S):
        *before, last = ast.parse(code).body
        try:
            exec(compile(ast.Module(before, []), page, "exec"), scope)
            value = eval(compile(ast.Expression(last.value), page, "eval"), scope) if isinstance(last, ast.Expr) else None
            got = capsys.readouterr().out + (repr(value) if value is not None else "")
        except scope["pl"].PlateletError as e:
            got = f"platelet.{type(e).__name__}: {e}"
        if output:
            assert got.strip() == output.strip()
            shown += 1
    assert shown == PAGES[page]
