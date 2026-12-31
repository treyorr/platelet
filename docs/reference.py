"""Writes docs/reference.md from the signatures and docstrings in src/platelet.

It reads the source with `ast` and never imports platelet, which needs a built engine. Run it after changing a public name or docstring:

    python docs/reference.py
"""

import ast
import sys
from pathlib import Path

DOCS = Path(__file__).parent
SOURCE = DOCS.parent / "src" / "platelet"
WIDTH = 72  # a signature that is longer gets a line for each parameter

# Where the functions of a module go.
MODULES = {"_io": "Reading", "_diff": "Reading", "_functions": "Functions", "_config": "Memory"}
# Functions that belong with something else than their module.
MOVED = {"concat": "Frames"}
SYMBOLS = {
    "add": "+", "sub": "-", "mul": "*", "truediv": "/", "floordiv": "//", "mod": "%", "neg": "-x", "eq": "==", "ne": "!=",
    "lt": "<", "le": "<=", "gt": ">", "ge": ">=", "and": "&", "or": "|", "invert": "~",
}
SILENT = {"__init__", "__bool__", "__len__", "__repr__", "__hash__", "__reduce__"}
ARROW = ("__arrow_c_stream__", "__arrow_c_schema__")

missing = []


def parse(module):
    return ast.parse((SOURCE / f"{module}.py").read_text(encoding="utf-8"))


def definitions(tree):
    return {node.name: node for node in tree.body if isinstance(node, (ast.ClassDef, ast.FunctionDef))}


def aliases(tree):
    """`a = b` and `a, b = c, d` at the top of a module, as {a: b}."""
    found = {}
    for node in tree.body:
        if isinstance(node, ast.Assign) and len(node.targets) == 1:
            left, right = (x.elts if isinstance(x, ast.Tuple) else [x] for x in (node.targets[0], node.value))
            found.update({a.id: b.id for a, b in zip(left, right) if isinstance(a, ast.Name) and isinstance(b, ast.Name)})
    return found


def methods(cls):
    return [node for node in cls.body if isinstance(node, ast.FunctionDef)]


def decorators(function):
    return {d.id for d in function.decorator_list if isinstance(d, ast.Name)}


def parameters(arguments, drop_first):
    """The parameters as they are written, without `self`."""
    def one(argument, default=None, star=""):
        text = star + argument.arg
        if argument.annotation:
            text += f": {ast.unparse(argument.annotation)}"
        if default is not None:
            text += f" = {ast.unparse(default)}" if argument.annotation else f"={ast.unparse(default)}"
        return text

    positional = [*arguments.posonlyargs, *arguments.args]
    defaults = [None] * (len(positional) - len(arguments.defaults)) + arguments.defaults
    out = [one(a, d) for a, d in zip(positional, defaults)][drop_first:]
    if arguments.vararg:
        out.append(one(arguments.vararg, star="*"))
    elif arguments.kwonlyargs:
        out.append("*")
    out += [one(a, d) for a, d in zip(arguments.kwonlyargs, arguments.kw_defaults)]
    if arguments.kwarg:
        out.append(one(arguments.kwarg, star="**"))
    return out


def signature(name, function, method=False, returns=True):
    given = parameters(function.args, method)
    end = f" -> {ast.unparse(function.returns)}" if returns and function.returns else ""
    line = f"{name}({', '.join(given)}){end}"
    if len(line) <= WIDTH:
        return line
    return f"{name}(\n" + "".join(f"    {p},\n" for p in given) + f"){end}"


def entry(heading, code, doc, note=""):
    """One name: its heading, how it is written, and what its docstring says."""
    if not doc:
        missing.append(heading)
    lines = [f"### `{heading}`", "", "```python", code, "```"]
    for text in (doc, note):
        if text:
            lines += ["", text]
    return "\n".join(lines) + "\n"


def members(cls, prefix, skip=()):
    """An entry for each public method and property of a class."""
    out = []
    for f in methods(cls):
        if f.name in skip or "overload" in decorators(f) or f.name.startswith("_") and f.name not in ARROW:
            continue
        heading, doc = f"{prefix}.{f.name}", ast.get_docstring(f)
        if "property" in decorators(f):
            out.append(entry(heading, f"{heading} -> {ast.unparse(f.returns)}", doc))
        else:
            also = "".join(f"\n\n`{prefix}.{a}` is the same method." for a, b in aliases(cls).items() if b == f.name)
            out.append(entry(heading, signature(heading, f, method=True), doc + also))
    return out


def operators(expr):
    found = []
    for f in methods(expr):
        if not (f.name.startswith("__") and f.name.endswith("__")) or f.name in SILENT or f.name.startswith("__array"):
            continue
        name = f.name[2:-2]
        if name not in SYMBOLS and name.startswith("r") and name[1:] in SYMBOLS:
            continue  # the same operator with the expression on the right
        if name not in SYMBOLS:
            sys.exit(f"reference.py doesn't know the operator Expr.{f.name}")
        found.append(f"`{SYMBOLS[name]}`")
    return ("### `Expr operators`\n\n"
            f"{' '.join(found)}\n\n"
            "They take an expression or a value on either side, and make an expression. Combine conditions with `&`, `|` and `~`, not with "
            "`and`, `or` and `not`. Put comparisons in parentheses when you combine them.\n")


def public_names(tree):
    """`__all__`, and the module that each name is imported from."""
    exported = next(ast.literal_eval(n.value) for n in tree.body
                    if isinstance(n, ast.Assign) and getattr(n.targets[0], "id", "") == "__all__")
    origin = {alias.asname or alias.name: node.module for node in tree.body if isinstance(node, ast.ImportFrom) for alias in node.names}
    return exported, origin


def build():
    exported, origin = public_names(parse("__init__"))
    trees = {module: parse(module) for module in sorted(set(origin.values()))}
    defined = {module: definitions(tree) for module, tree in trees.items()}
    other_names = {module: aliases(tree) for module, tree in trees.items()}
    sections = {title: [] for title in ("Reading", "Frames", "Group-by", "Data contracts", "Expressions", "Text", "Time", "Functions", "Types", "Memory", "Errors")}

    frame = defined["_frame"]["DataFrame"]
    init = next(f for f in methods(frame) if f.name == "__init__")
    lazy_alias = [a for a, b in other_names["_frame"].items() if b == "DataFrame" and a in exported]
    sections["Frames"].append(entry(
        "DataFrame", signature("pl.DataFrame", init, method=True, returns=False),
        f"{ast.get_docstring(frame)}\n\n{ast.get_docstring(init)}",
        "".join(f"`pl.{a}` is another name for it." for a in lazy_alias)))
    sections["Frames"] += members(frame, "DataFrame")
    sections["Group-by"] += members(defined["_frame"]["GroupBy"], "GroupBy")

    contract = defined["_contract"]["Contract"]
    init = next(f for f in methods(contract) if f.name == "__init__")
    sections["Data contracts"].append(entry(
        "Contract", signature("pl.Contract", init, method=True, returns=False),
        f"{ast.get_docstring(contract)}\n\nUse it with `DataFrame.check` and `DataFrame.split`. [Data contracts](contracts.md) shows how."))

    expr = defined["_expr"]["Expr"]
    sections["Expressions"].append(f"{ast.get_docstring(expr)}\n")
    sections["Expressions"].append(operators(expr))
    sections["Expressions"] += members(expr, "Expr", skip=("str", "dt"))
    for title, cls, space in (("Text", "Text", "str"), ("Time", "Time", "dt")):
        offered = next(f for f in methods(expr) if f.name == space)
        sections[title].append(f"Under `Expr.{space}`. {ast.get_docstring(offered)}\n")
        sections[title] += members(defined["_expr"][cls], f"Expr.{space}")

    types = []
    for name in exported:
        module = origin.get(name)
        if name in other_names.get(module, {}):
            continue  # noted at the name it stands for
        also = "".join(f"`pl.{a}` is the same function." for a, b in other_names.get(module, {}).items() if b == name and a in exported)
        node = defined.get(module, {}).get(name)
        section = MOVED.get(name) or MODULES.get(module)
        if module == "_errors":
            bases = ", ".join(ast.unparse(b) for b in node.bases)
            sections["Errors"].append(entry(name, f"class pl.{name}({bases})", ast.get_docstring(node)))
        elif module == "_types":
            if name != "DataType":
                types.append(name)
        elif name == "col":
            made = defined[module]["Col"]
            call = next(f for f in methods(made) if f.name == "__call__")
            sections["Functions"].append(entry("col", signature("pl.col", call, method=True), ast.get_docstring(made)))
        elif section and isinstance(node, ast.FunctionDef):
            sections[section].append(entry(name, signature(f"pl.{name}", node), ast.get_docstring(node), also))
        elif name not in ("DataFrame", "Expr", "Contract"):
            sys.exit(f"reference.py doesn't know where {name} belongs")

    for cls in ("When", "Then"):
        sections["Functions"] += members(defined["_expr"][cls], cls)

    data_type, time_type = defined["_types"]["DataType"], defined["_types"]["_Time"]
    call = next(f for f in methods(time_type) if f.name == "__call__")
    sections["Types"].append(entry(
        "DataType", "class pl.DataType", ast.get_docstring(data_type),
        "The types are " + ", ".join(f"`pl.{t}`" for t in types) + "."))
    sections["Types"] += members(data_type, "DataType")
    sections["Types"].append(entry(
        "Datetime", signature("pl.Datetime", call, method=True) + "\n" + signature("pl.Duration", call, method=True),
        ast.get_docstring(call)))

    out = [
        "<!-- Generated by docs/reference.py from the docstrings in src/platelet. Do not edit. -->",
        "# API reference",
        "",
        "The examples write `import platelet as pl`. `pl.__version__` is the version. For where Platelet differs from Polars and what it "
        "can't do yet, see [API, differences and limits](api.md).",
        "",
    ]
    for title, entries in sections.items():
        out += [f"## {title}", "", "\n".join(entries)]
    return "\n".join(out).rstrip() + "\n"


if __name__ == "__main__":
    (DOCS / "reference.md").write_text(build(), encoding="utf-8")
    for name in missing:
        print(f"no docstring: {name}", file=sys.stderr)
