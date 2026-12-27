"""Clang for Blood, which builds functions that don't run for every row for size.

Blood knows one level of optimization for a whole library. The kernels need -O3, but much of the code is the bindings, the parser of regular expressions and the
runtime, which run once per query or less. Blood hands Clang its LLVM IR as text, so those functions get LLVM's own attributes for it on the way. build_engine.py puts
this script into BLOOD_CC. It is given the real Clang and then the arguments that Blood has for it.
"""

import hashlib
import os
import re
import sys
from pathlib import Path

# What the names of those functions begin with in the IR: a package, then a function. The planner isn't here, since most of a query of a few thousand rows is planning.
ONCE = (
    r"platelet\.ffi\.",
    r"base\.(in_order|Lot\.|take_worker|put_worker|fetch|create_all|settle|added|judge|thinned)",
    # What starts workers for a step, and what each of them does before and after the rows of a unit.
    r"exec\.(with_input|run|worker|write_|blame|catalog_of|grouped_by_hash|hides_order|split|targets_of|told|lower_broken|Checks\.|shown_|Joined\.shown)",
    r"scalar\.(spell|date_format)",
    r"rows\.(lookup|finish|fill_apart|number_slots|split_slots|hand_over|merge_more|Catalog\.of|Cuts\.of|borders|pairs|turned|different|picked|ranges)",
    r"parquet\.(write_hints|Bad\.|Write\.(footer|put_group)|put_field|put_name)",
    r"regex\.(pat_|pcre_|pf_|ucd\.|build_|aho_build|extract_|matcher_from|parse|pike_|bytes_search_slow|teddy_(build|lit|mark)|Matcher\.compile|literal_|match_build)",
    r"std\.(tasks\.|sync\.|rt\.(WidthController|prof|lockdep|pool|scope|blocking|unwind)|sys\.|path\.|Vec\.append_move|buf\.reserve)",
    r"std\.(merge_|sort_|insertion_sort|apply_perm|finish_trivial|reindex|find_pair|radix_)",
)
SMALL = re.compile(rf'define [^(]*@"?blood\$([\w.]+?_)?({"|".join(ONCE)})')


def shrink(text):
    """The same IR, with the attributes on what matches."""
    lines = text.splitlines(keepends=True)
    for i, line in enumerate(lines):
        if SMALL.match(line) and "alwaysinline" not in line:
            lines[i] = re.sub(r"( align 64)? (#\d+ \{)$", r" minsize optsize \2", line)
    return "".join(lines)


def mark():
    """Changes with what is built for size."""
    return hashlib.sha256(Path(__file__).read_bytes()).hexdigest()[:16]


def main():
    clang, *args = sys.argv[1:]
    for arg in args:
        if arg.endswith(".ll"):
            path = Path(arg)
            path.write_text(shrink(path.read_text()))
    os.execvp(clang, [clang, *args])


if __name__ == "__main__":
    main()
