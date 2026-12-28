"""The parts of the build that change the engine's code."""

import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
if not (ROOT / "small_cc.py").exists():
    pytest.skip("only in a checkout", allow_module_level=True)
sys.path.insert(0, str(ROOT))
import small_cc  # noqa: E402

ONCE = 'define internal fastcc void @"blood$regex.parse$1"(ptr %0) align 64 #3 {\n'
ROWS = 'define internal fastcc void @"blood$rows.gather$1"(ptr %0) align 64 #3 {\n'
PLACE = (
    '@.lsite_{name} = private unnamed_addr constant {{ i32, i32, i32 }} '
    '{{ i32 trunc (i64 sub (i64 ptrtoint (ptr @.fn_parse to i64), i64 ptrtoint (ptr @.lsite_{name} to i64)) to i32), i32 0, i32 0 }}, '
    'section "__DATA,__const"\n'
)


def test_functions_are_not_built_for_size():
    """Speed is preferred: once-per-query functions keep -O3, including the regex parser."""
    ir = ONCE + "  ret void\n}\n" + ROWS + "  ret void\n}\n"
    out = small_cc.share_places(ir)
    assert "minsize" not in out and "optsize" not in out
    assert ONCE in out and ROWS in out


def test_checks_of_one_function_share_a_place():
    ir = PLACE.format(name="a") + PLACE.format(name="b") + "store ptr @.lsite_a, ptr %p\nstore ptr @.lsite_b, ptr %q\n"
    out = small_cc.share_places(ir)
    assert "@.fsite_parse =" in out
    assert out.count("store ptr @.fsite_parse") == 2
    assert "@.lsite_a" not in out and "@.lsite_b" not in out
