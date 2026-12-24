"""Runs a file as the Python prompt does: one statement after the other, and it shows the value of an expression."""
import ast
import sys

scope = {}
for statement in ast.parse(open(sys.argv[1]).read()).body:
    exec(compile(ast.Interactive([statement]), sys.argv[1], "single"), scope)
