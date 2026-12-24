"""The examples in README.md do what it says."""

import ast
import re
from pathlib import Path

from harness import import_platelet

README = Path(__file__).parent.parent / "README.md"


def test_examples(tmp_path, monkeypatch, capsys):
    import_platelet()
    monkeypatch.chdir(tmp_path)
    scope, shown = {}, 0
    for code, output in re.findall(r"```python\n(.*?)```(?:\n\n```\n(.*?)```)?", README.read_text(), re.S):
        *before, last = ast.parse(code).body
        try:
            exec(compile(ast.Module(before, []), "README.md", "exec"), scope)
            value = eval(compile(ast.Expression(last.value), "README.md", "eval"), scope) if isinstance(last, ast.Expr) else None
            got = capsys.readouterr().out + (repr(value) if value is not None else "")
        except scope["pl"].PlateletError as e:
            got = f"platelet.{type(e).__name__}: {e}"
        if output:
            assert got.strip() == output.strip()
            shown += 1
    assert shown == 3
