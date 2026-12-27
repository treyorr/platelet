"""Runs a file as the Python prompt does: one statement after the other, and it shows the value of an expression. More statements may follow the file's name."""
import ast
import sys

scope = {}
for statement in ast.parse("\n".join([open(sys.argv[1]).read(), *sys.argv[2:]])).body:
    exec(compile(ast.Interactive([statement]), sys.argv[1], "single"), scope)
