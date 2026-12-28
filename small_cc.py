"""Clang for Blood, which builds functions that don't run for every row for size.

Blood knows one level of optimization for a whole library. The kernels need -O3, but much of the code is the bindings, the parser of regular expressions and the
runtime, which run once per query or less. Blood hands Clang its LLVM IR as text, so those functions get LLVM's own attributes for it on the way. build_engine.py puts
this script into BLOOD_CC. It is given the real Clang and then the arguments that Blood has for it.

It also makes the checks smaller. Blood gives each of the 20,000 places where an engine may stop a constant of its own, which names the function, the file and the line.
Here all places in a function share one that names the function. That is 72 KB of a wheel. PLATELET_SYMBOLS=1 keeps the lines.
"""

import hashlib
import os
import re
import sys
from pathlib import Path

NAMED = os.environ.get("PLATELET_SYMBOLS", "")
# What the names of those functions begin with in the IR: a package, then a function. The planner isn't here, since most of a query of a few thousand rows is planning.
ONCE = (
    r"platelet\.ffi\.",
    r"base\.(in_order|Lot\.|take_worker|put_worker|fetch|create_all|settle|added|judge|thinned)",
    # What starts workers for a step, and what each of them does before and after the rows of a unit.
    r"exec\.(with_(input|source)|run|worker|write_|blame|catalog_of|grouped_by_hash|hides_order|split|targets_of|told|lower_broken|Checks\.|shown_|Joined\.shown|attach|looked_up|far_columns|foresee|links_of|link_of|traced|abridge|settle_apart|Store\.release|Used\.)",
    # What chooses files by their folders, and joins that the planner settles once.
    r"exec\.(Flow\.(choose|with_paths|read_paths|passing|guess_files|is_told|tell_files|apart|outgrown)|Told\.of|paths_of|places_of|files_left|add_told|changed)",
    r"platelet\.csv\.(Scan\.(open|infer|declare|agree|copy_texts|broken|project)|declare|agree|copy_texts)",
    r"scalar\.(spell|date_format)",
    r"rows\.(lookup|finish|fill_apart|number_slots|split_slots|hand_over|merge_more|Catalog\.of|Cuts\.of|borders|pairs|turned|different|picked|ranges)",
    r"parquet\.(write_hints|Bad\.|Write\.(footer|put_group)|put_field|put_name)",
    r"regex\.(pat_|pcre_|pf_|ucd\.|build_|aho_build|extract_|matcher_from|parse|pike_|bytes_search_slow|teddy_(build|lit|mark)|Matcher\.compile|literal_|match_build)",
    r"std\.(tasks\.|sync\.|rt\.(WidthController|prof|lockdep|pool|scope|blocking|unwind)|sys\.|path\.|Vec\.append_move|buf\.reserve)",
    r"std\.(merge_|sort_|insertion_sort|apply_perm|finish_trivial|reindex|find_pair|radix_)",
)
SMALL = re.compile(rf'define [^(]*@"?blood\$([\w.]+?_)?({"|".join(ONCE)})')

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


def shrink(text):
    """The same IR, with the attributes on what matches."""
    lines = text.splitlines(keepends=True)
    for i, line in enumerate(lines):
        if SMALL.match(line) and "alwaysinline" not in line:
            lines[i] = re.sub(r"( align 64)? (#\d+ \{)$", r" minsize optsize \2", line)
    return "".join(lines)


def mark():
    """Changes with what this does."""
    return hashlib.sha256(Path(__file__).read_bytes() + NAMED.encode()).hexdigest()[:16]


def main():
    clang, *args = sys.argv[1:]
    for arg in args:
        if arg.endswith(".ll"):
            path = Path(arg)
            text = shrink(path.read_text())
            path.write_text(text if NAMED == "1" else share_places(text))
    os.execvp(clang, [clang, *args])


if __name__ == "__main__":
    main()
