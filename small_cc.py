"""Clang for Blood: share trap sites, and leave codegen at -O3.

Blood knows one level of optimization for a whole library, which is -O3 for the kernels. Speed is preferred over marking once-per-query functions
minsize. Blood hands Clang its LLVM IR as text. build_engine.py puts this script into BLOOD_CC. It is given the real Clang and then the arguments that Blood has for it.

It makes the checks smaller. Blood gives each of the 20,000 places where an engine may stop a constant of its own, which names the function, the file and the line.
Here all places in a function share one that names the function. That is 72 KB of a wheel. PLATELET_SYMBOLS=1 keeps the lines.
"""

import hashlib
import os
import re
import sys
from pathlib import Path

NAMED = os.environ.get("PLATELET_SYMBOLS", "")
# The constant of a place: how far it is to the name of the function, a kind, and how far it is to the name of the file. It is private on macOS and shared on Linux.
PLACE = re.compile(r"^@(\.lsite_\w+) = (private unnamed_addr|linkonce hidden) constant \{ i32, i32, i32 \} "
                   r"\{ i32 trunc \(i64 sub \(i64 ptrtoint \(ptr @\.fn_(\w+) to .*\}(, section [^{}\n]*\n)", re.M)


def share_places(text):
    """The same IR, with one place for each function."""
    shared, made = {}, set()

    def replace(found):
        place, linkage, function, rest = found.groups()
        name = shared[place] = f".fsite_{function}"
        if name in made:
            return ""
        made.add(name)
        away = f"i32 trunc (i64 sub (i64 ptrtoint (ptr @.fn_{function} to i64), i64 ptrtoint (ptr @{name} to i64)) to i32)"
        return f"@{name} = {linkage} constant {{ i32, i32 }} {{ {away}, i32 0 }}{rest}" + (f"${name} = comdat any\n" if "comdat" in rest else "")

    text = PLACE.sub(replace, text)
    text = re.sub(r"^\$\.lsite_\w+ = comdat any\n", lambda found: "" if found[0][1:].split(" ")[0] in shared else found[0], text, flags=re.M)
    return re.sub(r"(?<=@)\.lsite_\w+", lambda found: shared.get(found[0], found[0]), text)


def mark():
    """Changes with what this does."""
    return hashlib.sha256(Path(__file__).read_bytes() + NAMED.encode()).hexdigest()[:16]


def main():
    clang, *args = sys.argv[1:]
    for arg in args:
        if arg.endswith(".ll"):
            path = Path(arg)
            text = path.read_text()
            path.write_text(text if NAMED == "1" else share_places(text))
    os.execvp(clang, [clang, *args])


if __name__ == "__main__":
    main()
